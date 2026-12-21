import hashlib
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from PIL import Image, ImageOps
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from .storage import HOT_FOLDER_DIR, THUMBS_DIR

Image.MAX_IMAGE_PIXELS = 25_000_000

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ROOT_SESSION_ID = "__root__"


def is_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTS and not path.name.startswith(".")


def _format_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S • %d/%m/%Y")


def _safe_stat_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def scan_sessions() -> List[Dict[str, Any]]:
    """
    Scan hot_folder for sessions:
    - Each subfolder containing at least 1 image is a session.
    - Loose images directly in hot_folder root form a session ("Ảnh trực tiếp (Hot Folder)").
    Sorted newest first.
    """
    HOT_FOLDER_DIR.mkdir(parents=True, exist_ok=True)
    sessions: List[Dict[str, Any]] = []

    # 1. Subfolders
    try:
        entries = list(HOT_FOLDER_DIR.iterdir())
    except OSError:
        entries = []

    for entry in entries:
        if entry.is_dir() and not entry.name.startswith("."):
            imgs = sorted(
                [p for p in entry.iterdir() if is_image_file(p)],
                key=lambda p: (_safe_stat_mtime(p), p.name),
            )
            if not imgs:
                continue
            latest_ts = max(_safe_stat_mtime(p) for p in imgs)
            sessions.append({
                "id": entry.name,
                "name": entry.name.replace("_", " "),
                "is_root": False,
                "photo_count": len(imgs),
                "updated_ts": latest_ts,
                "updated_label": _format_time(latest_ts),
                "photos": [
                    {
                        "filename": p.name,
                        "url": f"/api/photo/{quote(entry.name)}/{quote(p.name)}",
                        "thumb_url": f"/api/thumb/{quote(entry.name)}/{quote(p.name)}",
                        "mtime": _safe_stat_mtime(p),
                    }
                    for p in imgs
                ],
            })

    # 2. Loose images directly inside hot_folder/
    loose_imgs = sorted(
        [p for p in entries if is_image_file(p)],
        key=lambda p: (_safe_stat_mtime(p), p.name),
        reverse=True,
    )
    if loose_imgs:
        latest_ts = max(_safe_stat_mtime(p) for p in loose_imgs)
        sessions.append({
            "id": ROOT_SESSION_ID,
            "name": "Ảnh trực tiếp (Hot Folder)",
            "is_root": True,
            "photo_count": len(loose_imgs),
            "updated_ts": latest_ts,
            "updated_label": _format_time(latest_ts),
            "photos": [
                {
                    "filename": p.name,
                    "url": f"/api/photo/{ROOT_SESSION_ID}/{quote(p.name)}",
                    "thumb_url": f"/api/thumb/{ROOT_SESSION_ID}/{quote(p.name)}",
                    "mtime": _safe_stat_mtime(p),
                }
                for p in loose_imgs
            ],
        })

    sessions.sort(key=lambda s: s["updated_ts"], reverse=True)
    return sessions


def resolve_photo_path(session_id: str, filename: str) -> Optional[Path]:
    """Safely resolve a photo path within hot_folder preventing path traversal."""
    safe_name = Path(filename).name
    if safe_name != filename or safe_name.startswith("."):
        return None

    if session_id == ROOT_SESSION_ID:
        candidate = (HOT_FOLDER_DIR / safe_name).resolve()
        expected_parent = HOT_FOLDER_DIR.resolve()
    else:
        safe_session = Path(session_id).name
        if safe_session != session_id or safe_session.startswith("."):
            return None
        candidate = (HOT_FOLDER_DIR / safe_session / safe_name).resolve()
        expected_parent = (HOT_FOLDER_DIR / safe_session).resolve()

    try:
        if candidate.parent != expected_parent:
            return None
        if not candidate.exists() or not is_image_file(candidate):
            return None
        return candidate
    except OSError:
        return None


def get_or_create_thumbnail(photo_path: Path, max_size: int = 480) -> Path:
    """Create and cache a lightweight JPEG thumbnail for fast browser browsing."""
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    stat = photo_path.stat()
    key = f"{photo_path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{max_size}"
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    thumb_path = THUMBS_DIR / f"{digest}.jpg"
    if thumb_path.exists():
        return thumb_path

    # Retry briefly in case a camera/tether app is finishing writing the file
    for attempt in range(4):
        try:
            with Image.open(photo_path) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                elif img.mode == "L":
                    img = img.convert("RGB")
                img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                tmp = thumb_path.with_suffix(".tmp.jpg")
                img.save(tmp, "JPEG", quality=82, optimize=True)
                tmp.replace(thumb_path)
                return thumb_path
        except Exception:
            if attempt == 3:
                return photo_path
            time.sleep(0.15)
    return photo_path


class _HotFolderHandler(FileSystemEventHandler):
    def __init__(self, on_change: Callable[[], None]):
        super().__init__()
        self._on_change = on_change
        self._last_trigger = 0.0
        self._lock = threading.Lock()

    def _trigger(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            self._emit()
            return
        src = Path(getattr(event, "src_path", ""))
        dest = Path(getattr(event, "dest_path", "")) if hasattr(event, "dest_path") else None
        if src.suffix.lower() in IMAGE_EXTS or (dest and dest.suffix.lower() in IMAGE_EXTS):
            self._emit()

    def _emit(self) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last_trigger < 0.35:
                return
            self._last_trigger = now
        self._on_change()

    def on_created(self, event: FileSystemEvent) -> None:
        self._trigger(event)

    def on_modified(self, event: FileSystemEvent) -> None:
        self._trigger(event)

    def on_deleted(self, event: FileSystemEvent) -> None:
        self._trigger(event)

    def on_moved(self, event: FileSystemEvent) -> None:
        self._trigger(event)


class HotFolderWatcher:
    def __init__(self, on_change: Callable[[], None]):
        self._on_change = on_change
        self._observer: Optional[Observer] = None

    def start(self) -> None:
        HOT_FOLDER_DIR.mkdir(parents=True, exist_ok=True)
        if self._observer is not None:
            return
        handler = _HotFolderHandler(self._on_change)
        obs = Observer()
        obs.schedule(handler, str(HOT_FOLDER_DIR), recursive=True)
        obs.daemon = True
        obs.start()
        self._observer = obs

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2)
            self._observer = None
