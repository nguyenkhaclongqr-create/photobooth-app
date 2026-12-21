#!/usr/bin/env python3
"""
Photobooth Windows DSLR Tether Watcher (Canon EOS Utility / Nikon NX Tether)
---------------------------------------------------------------------------
Theo dõi thư mục C:\\Photobooth_HotFolder trên laptop Windows:
  1. Liên tục kiểm tra trạng thái `camera_tether_mode` và `active_session_id` từ server Render.
  2. Khi Tether Mode đang BẬT:
     - Mọi file JPG/JPEG mới từ máy ảnh sẽ được backup cục bộ vào thư mục backup/<session_id>/
     - Tự động upload thẳng lên server vào đúng `active_session_id`.
  3. Khi đủ số ảnh của lượt chụp (mặc định 6 ảnh):
     - Tự động gọi FFmpeg tạo video MP4 lặp 3 vòng (mỗi ảnh 0.4s, H.264 yuv420p, không âm thanh)
     - Upload file MP4 lên server gắn vào đúng lượt chụp đó để sinh viên quét QR tải về!

Cài thư viện tối thiểu trên laptop Windows (nếu chưa có):
    pip install watchdog httpx

Cách chạy nhanh:
    python watcher.py --server https://<ten-app>.onrender.com --token <TETHER_TOKEN>
"""

import argparse
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

import httpx
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

# ---------- Cấu hình mặc định (có thể ghi đè qua biến môi trường hoặc tham số CLI) ----------
DEFAULT_SERVER_URL = os.environ.get("PHOTOBOOTH_SERVER_URL", "http://localhost:8000").strip().rstrip("/")
DEFAULT_TETHER_TOKEN = (
    os.environ.get("WATCHER_API_KEY", "").strip()
    or os.environ.get("TETHER_API_KEY", "").strip()
)
DEFAULT_HOT_FOLDER = os.environ.get("PHOTOBOOTH_HOT_FOLDER", r"C:\Photobooth_HotFolder")
DEFAULT_BACKUP_FOLDER = os.environ.get("PHOTOBOOTH_BACKUP_FOLDER", r"C:\Photobooth_Backup")
DEFAULT_POLL_INTERVAL = float(os.environ.get("TETHER_POLL_INTERVAL", "2.0"))
DEFAULT_FFMPEG_BIN = os.environ.get("FFMPEG_PATH", "ffmpeg")

JPG_EXTS = {".jpg", ".jpeg"}


def log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def wait_until_file_ready(path: Path, timeout: float = 12.0) -> bool:
    """Chờ Canon EOS Utility / Nikon NX Tether ghi xong hoàn toàn file JPEG lớn."""
    deadline = time.monotonic() + timeout
    prev_size = -1
    stable_ticks = 0

    while time.monotonic() < deadline:
        if not path.exists():
            return False
        try:
            size = path.stat().st_size
        except OSError:
            time.sleep(0.2)
            continue

        if size > 1024 and size == prev_size:
            stable_ticks += 1
            if stable_ticks >= 2:
                # Try opening exclusively/readably to confirm OS unlocked the file
                try:
                    with path.open("rb") as f:
                        head = f.read(4)
                    if head.startswith(b"\xff\xd8"):
                        return True
                except OSError:
                    pass
        else:
            stable_ticks = 0
            prev_size = size
        time.sleep(0.25)
    return False


def build_3loop_mp4_with_ffmpeg(
    photo_paths: List[Path],
    output_mp4: Path,
    ffmpeg_bin: str = "ffmpeg",
    seconds_per_photo: float = 0.4,
    loops: int = 3,
) -> bool:
    """
    Tạo video MP4 lặp 3 vòng từ danh sách ảnh (mỗi ảnh 0.4s, H.264 yuv420p, không âm thanh).
    """
    if not photo_paths:
        return False

    ffmpeg_exe = shutil.which(ffmpeg_bin) or (ffmpeg_bin if Path(ffmpeg_bin).exists() else None)
    if not ffmpeg_exe:
        log("❌ KHÔNG TÌM THẤY FFmpeg! Hãy cài FFmpeg trên Windows (winget install Gyan.FFmpeg) rồi thử lại.")
        return False

    sequence: List[Path] = []
    for _ in range(max(1, loops)):
        sequence.extend(photo_paths)

    with tempfile.TemporaryDirectory(prefix="pb_ffmpeg_") as tmpdir:
        concat_file = Path(tmpdir) / "frames.txt"
        lines: List[str] = []
        for p in sequence:
            escaped = p.resolve().as_posix().replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
            lines.append(f"duration {seconds_per_photo:.3f}")
        # Per FFmpeg concat demuxer spec, repeat last file line so its duration is honored
        last_escaped = sequence[-1].resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{last_escaped}'")
        concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            ffmpeg_exe,
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-vf", "scale=1080:1440:force_original_aspect_ratio=decrease,pad=1080:1440:(ow-iw)/2:(oh-ih)/2:color=black,fps=25",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-an",
            str(output_mp4),
        ]

        log(f"🎞️ Đang chạy FFmpeg tạo video MP4 ({len(photo_paths)} ảnh × {loops} vòng, {seconds_per_photo}s/ảnh)...")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            log(f"❌ FFmpeg lỗi (code {proc.returncode}): {proc.stderr[-300:]}")
            return False

    return output_mp4.exists() and output_mp4.stat().st_size > 1024


class TetherState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.enabled: bool = False
        self.active_session_id: str = ""
        self.photo_limit: int = 6
        self.server_reachable: bool = False
        self.session_backups: Dict[str, List[Path]] = {}
        self.video_uploaded_sessions: Set[str] = set()

    def update_from_server(self, enabled: bool, active_sid: str, photo_limit: int, has_video: bool) -> None:
        with self.lock:
            prev_enabled = self.enabled
            prev_sid = self.active_session_id
            self.enabled = enabled
            self.active_session_id = active_sid
            self.photo_limit = max(2, int(photo_limit or 6))
            self.server_reachable = True
            if has_video and active_sid:
                self.video_uploaded_sessions.add(active_sid)

            if prev_enabled != enabled:
                log(f"🔄 Trạng thái Tether Mode trên server đổi thành: {'🟢 BẬT' if enabled else '⚪ TẮT'}")
            if active_sid and prev_sid != active_sid:
                log(f"📸 Chuyển sang lượt chụp mới: {active_sid} (mục tiêu {self.photo_limit} ảnh)")

    def snapshot(self):
        with self.lock:
            return self.enabled, self.active_session_id, self.photo_limit

    def record_backup_photo(self, session_id: str, backup_path: Path) -> int:
        with self.lock:
            arr = self.session_backups.setdefault(session_id, [])
            if backup_path not in arr:
                arr.append(backup_path)
            return len(arr)

    def get_photos_if_ready_for_video(self, session_id: str) -> Optional[List[Path]]:
        with self.lock:
            if session_id in self.video_uploaded_sessions:
                return None
            arr = self.session_backups.get(session_id, [])
            if len(arr) >= self.photo_limit:
                return list(arr[: self.photo_limit])
            return None

    def mark_video_uploaded(self, session_id: str) -> None:
        with self.lock:
            self.video_uploaded_sessions.add(session_id)


class HotFolderEventHandler(FileSystemEventHandler):
    def __init__(self, hot_folder: Path, backup_dir: Path, work_queue: queue.Queue):
        super().__init__()
        self._hot_folder = hot_folder.resolve()
        self._backup_dir = backup_dir.resolve()
        self._queue = work_queue
        self._seen: Set[str] = set()
        self._seen_lock = threading.Lock()

    def _enqueue(self, raw_path: str) -> None:
        if not raw_path:
            return
        p = Path(raw_path).resolve()
        if p.suffix.lower() not in JPG_EXTS:
            return
        if p.name.startswith("."):
            return
        # Ignore anything inside backup/ subfolder
        try:
            p.relative_to(self._backup_dir)
            return
        except ValueError:
            pass

        key = str(p).lower()
        with self._seen_lock:
            if key in self._seen:
                return
            self._seen.add(key)
        self._queue.put(p)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._enqueue(event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory and hasattr(event, "dest_path"):
            self._enqueue(event.dest_path)


def poll_server_loop(
    server_url: str,
    token: str,
    state: TetherState,
    stop_event: threading.Event,
    interval: float,
) -> None:
    headers = {"X-Watcher-Key": token, "X-Tether-Token": token}
    url = f"{server_url}/api/tether/status"
    warned_error = False

    with httpx.Client(timeout=10.0) as client:
        while not stop_event.is_set():
            try:
                resp = client.get(url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    state.update_from_server(
                        enabled=bool(data.get("camera_tether_mode")),
                        active_sid=str(data.get("active_session_id") or ""),
                        photo_limit=int(data.get("photo_limit") or 6),
                        has_video=bool(data.get("has_video")),
                    )
                    if warned_error:
                        log("✅ Đã kết nối lại được với server!")
                        warned_error = False
                elif resp.status_code in (401, 403):
                    if not warned_error:
                        log("❌ Sai TETHER_TOKEN! Hãy copy đúng Token trong mục 'Máy Ảnh (Tether Mode)' trên /admin.")
                        warned_error = True
                else:
                    if not warned_error:
                        log(f"⚠️ Server trả về HTTP {resp.status_code} khi kiểm tra trạng thái Tether.")
                        warned_error = True
            except Exception as exc:
                if not warned_error:
                    log(f"⚠️ Chưa kết nối được tới {server_url}: {exc}")
                    warned_error = True

            stop_event.wait(interval)


def upload_worker_loop(
    server_url: str,
    token: str,
    backup_dir: Path,
    ffmpeg_bin: str,
    state: TetherState,
    work_queue: queue.Queue,
    stop_event: threading.Event,
) -> None:
    headers = {"X-Watcher-Key": token, "X-Tether-Token": token}
    photo_url = f"{server_url}/api/tether/upload-photo"
    video_url = f"{server_url}/api/tether/upload-video"

    with httpx.Client(timeout=60.0) as client:
        while not stop_event.is_set():
            try:
                src_path: Path = work_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                enabled, active_sid, photo_limit = state.snapshot()
                if not enabled or not active_sid:
                    log(f"⏭️ Bỏ qua {src_path.name} (Tether Mode đang TẮT hoặc chưa có lượt chụp active trên /admin)")
                    continue

                if not wait_until_file_ready(src_path):
                    log(f"⚠️ Không đọc được file {src_path.name} (file bị xóa hoặc chưa phải JPEG hợp lệ)")
                    continue

                # 1. Lưu bản sao dự phòng cục bộ trên laptop theo ngày và session_id:
                #    C:\Photobooth_Backup\YYYY-MM-DD\{session_id}\
                date_str = time.strftime("%Y-%m-%d")
                session_backup_dir = backup_dir / date_str / active_sid
                session_backup_dir.mkdir(parents=True, exist_ok=True)
                backup_path = session_backup_dir / src_path.name
                if backup_path.exists():
                    backup_path = session_backup_dir / f"{src_path.stem}_{int(time.time())}{src_path.suffix}"
                shutil.copy2(src_path, backup_path)
                log(f"💾 Đã backup cục bộ: {backup_path}")

                # 2. Upload ảnh thẳng lên server vào đúng active_session_id (retry 3 lần)
                uploaded_ok = False
                for attempt in range(1, 4):
                    try:
                        with backup_path.open("rb") as f:
                            resp = client.post(
                                photo_url,
                                headers=headers,
                                data={"session_id": active_sid},
                                files={"file": (backup_path.name, f, "image/jpeg")},
                            )
                        if resp.status_code == 200:
                            j = resp.json()
                            cnt = j.get("current_photo_count", "?")
                            lim = j.get("photo_limit", photo_limit)
                            log(f"☁️ Đã upload ảnh {backup_path.name} -> {active_sid} ({cnt}/{lim} ảnh)")
                            uploaded_ok = True
                            break
                        else:
                            log(f"⚠️ Upload ảnh thất bại (lần {attempt}, HTTP {resp.status_code}): {resp.text[:160]}")
                    except Exception as exc:
                        log(f"⚠️ Lỗi mạng khi upload ảnh (lần {attempt}): {exc}")
                    time.sleep(1.2)

                if not uploaded_ok:
                    log(f"❌ Không thể upload {backup_path.name} sau 3 lần thử (đã giữ bản backup trên laptop).")
                    continue

                # 3. Nếu đủ số ảnh (mặc định 6 ảnh) -> tự động chạy FFmpeg tạo MP4 lặp 3 vòng & upload!
                state.record_backup_photo(active_sid, backup_path)
                ready_photos = state.get_photos_if_ready_for_video(active_sid)
                if ready_photos:
                    mp4_path = session_backup_dir / f"{active_sid}_3loops.mp4"
                    ok_vid = build_3loop_mp4_with_ffmpeg(
                        photo_paths=ready_photos,
                        output_mp4=mp4_path,
                        ffmpeg_bin=ffmpeg_bin,
                        seconds_per_photo=0.4,
                        loops=3,
                    )
                    if ok_vid:
                        for attempt in range(1, 4):
                            try:
                                with mp4_path.open("rb") as vf:
                                    vresp = client.post(
                                        video_url,
                                        headers=headers,
                                        data={"session_id": active_sid},
                                        files={"file": (mp4_path.name, vf, "video/mp4")},
                                    )
                                if vresp.status_code == 200:
                                    state.mark_video_uploaded(active_sid)
                                    log(f"🎉 Đã upload Video MP4 3 vòng lên server cho lượt {active_sid}!")
                                    break
                                else:
                                    log(f"⚠️ Upload video thất bại (lần {attempt}, HTTP {vresp.status_code}): {vresp.text[:160]}")
                            except Exception as exc:
                                log(f"⚠️ Lỗi mạng khi upload video (lần {attempt}): {exc}")
                            time.sleep(1.5)
            finally:
                work_queue.task_done()


def main() -> None:
    parser = argparse.ArgumentParser(description="Photobooth Windows DSLR Tether Watcher")
    parser.add_argument("--server", default=DEFAULT_SERVER_URL, help="URL server Photobooth (VD: https://xxx.onrender.com)")
    parser.add_argument("--token", default=DEFAULT_TETHER_TOKEN, help="WATCHER_API_KEY / Tether Token lấy từ /admin")
    parser.add_argument("--folder", default=DEFAULT_HOT_FOLDER, help=r"Thư mục hot-folder (mặc định C:\Photobooth_HotFolder)")
    parser.add_argument("--backup", default=DEFAULT_BACKUP_FOLDER, help=r"Thư mục backup theo ngày (mặc định C:\Photobooth_Backup)")
    parser.add_argument("--ffmpeg", default=DEFAULT_FFMPEG_BIN, help="Đường dẫn tới ffmpeg.exe (mặc định: ffmpeg trong PATH)")
    parser.add_argument("--poll", type=float, default=DEFAULT_POLL_INTERVAL, help="Chu kỳ kiểm tra trạng thái server (giây)")
    args = parser.parse_args()

    server_url = args.server.strip().rstrip("/")
    token = args.token.strip()
    hot_folder = Path(args.folder)
    backup_dir = Path(args.backup)

    if not token:
        print("❌ Thiếu WATCHER_API_KEY! Hãy truyền --token <KEY> hoặc đặt biến môi trường WATCHER_API_KEY.")
        print("   Lấy Token tại trang Quản Trị (/admin) -> tab 'Máy Ảnh (Tether Mode)'.")
        sys.exit(1)

    hot_folder.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_found = shutil.which(args.ffmpeg) or (args.ffmpeg if Path(args.ffmpeg).exists() else None)
    print("=" * 64)
    print("  PHOTOBOOTH WINDOWS DSLR TETHER WATCHER")
    print("=" * 64)
    print(f"  Server       : {server_url}")
    print(f"  Hot-Folder   : {hot_folder}")
    print(f"  Backup cục bộ: {backup_dir}")
    print(f"  FFmpeg       : {ffmpeg_found or '⚠️ CHƯA TÌM THẤY (cần cài để tạo video MP4)'}")
    print("  Nhấn Ctrl + C để dừng.")
    print("=" * 64)

    state = TetherState()
    work_queue: queue.Queue = queue.Queue()
    stop_event = threading.Event()

    poller = threading.Thread(
        target=poll_server_loop,
        args=(server_url, token, state, stop_event, max(1.0, args.poll)),
        daemon=True,
    )
    worker = threading.Thread(
        target=upload_worker_loop,
        args=(server_url, token, backup_dir, args.ffmpeg, state, work_queue, stop_event),
        daemon=True,
    )
    poller.start()
    worker.start()

    handler = HotFolderEventHandler(hot_folder, backup_dir, work_queue)
    observer = Observer()
    observer.schedule(handler, str(hot_folder), recursive=False)
    observer.start()
    log(f"👀 Đang theo dõi ảnh JPG/JPEG mới trong {hot_folder} ...")

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log("🛑 Đang tắt Tether Watcher...")
    finally:
        stop_event.set()
        observer.stop()
        observer.join(timeout=3)


if __name__ == "__main__":
    main()
