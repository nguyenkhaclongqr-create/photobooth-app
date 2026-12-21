import json
import os
import socket
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
HOT_FOLDER_DIR = BASE_DIR / "hot_folder"
FRAMES_DIR = BASE_DIR / "frames_assets"
EXPORTS_DIR = BASE_DIR / "exports"
THUMBS_DIR = BASE_DIR / "data" / "thumbs"

FRAMES_JSON = DATA_DIR / "frames.json"
SETTINGS_JSON = DATA_DIR / "settings.json"
EXPORTS_JSON = DATA_DIR / "exports.json"
SESSION_OWNERS_JSON = DATA_DIR / "session_owners.json"

_lock = threading.RLock()


def ensure_directories() -> None:
    for d in (DATA_DIR, HOT_FOLDER_DIR, FRAMES_DIR, EXPORTS_DIR, THUMBS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def get_lan_ip() -> str:
    """Detect local LAN IP so phones on the same Wi-Fi can scan the QR code."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------- Settings ----------

def get_settings() -> Dict[str, Any]:
    with _lock:
        defaults = {
            "public_base_url": "",  # Empty = auto-detect http://<LAN_IP>:<port>
            "studio_name": "PHOTOBOOTH STUDIO",
            "default_output_width": 1200,
            "default_output_height": 1800,
            "default_dpi": 300,
        }
        stored = _read_json(SETTINGS_JSON, {})
        defaults.update(stored)
        return defaults


def save_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        current = get_settings()
        for k in ("public_base_url", "studio_name"):
            if k in updates and updates[k] is not None:
                current[k] = str(updates[k]).strip().rstrip("/")
        _write_json(SETTINGS_JSON, current)
        return current


# ---------- Frames ----------

def list_frames() -> List[Dict[str, Any]]:
    with _lock:
        frames = _read_json(FRAMES_JSON, [])
        valid = []
        for fr in frames:
            file_path = FRAMES_DIR / fr.get("filename", "")
            if file_path.exists():
                valid.append(fr)
        return valid


def get_frame(frame_id: str) -> Optional[Dict[str, Any]]:
    for fr in list_frames():
        if fr["id"] == frame_id:
            return fr
    return None


def _normalize_slots(slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized = []
    for idx, s in enumerate(slots):
        x = max(0.0, min(1.0, float(s.get("x", 0))))
        y = max(0.0, min(1.0, float(s.get("y", 0))))
        w = max(0.02, min(1.0 - x, float(s.get("w", 0.4))))
        h = max(0.02, min(1.0 - y, float(s.get("h", 0.3))))
        normalized.append({
            "index": idx + 1,
            "x": round(x, 6),
            "y": round(y, 6),
            "w": round(w, 6),
            "h": round(h, 6),
            "border_radius": max(0, min(100, int(s.get("border_radius", 0)))),
        })
    return normalized


def create_frame(
    name: str,
    filename: str,
    slots: List[Dict[str, Any]],
    bg_color: str = "#ffffff",
    output_width: int = 1200,
    output_height: int = 1800,
    frame_id: Optional[str] = None,
) -> Dict[str, Any]:
    with _lock:
        frames = _read_json(FRAMES_JSON, [])
        fid = frame_id or f"frame_{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat(timespec="seconds")
        record = {
            "id": fid,
            "name": name.strip() or "Khung chưa đặt tên",
            "filename": filename,
            "bg_color": bg_color or "#ffffff",
            "output_width": int(output_width) or 1200,
            "output_height": int(output_height) or 1800,
            "slots": _normalize_slots(slots),
            "created_at": now,
            "updated_at": now,
        }
        frames.insert(0, record)
        _write_json(FRAMES_JSON, frames)
        return record


def update_frame(
    frame_id: str,
    name: Optional[str] = None,
    filename: Optional[str] = None,
    slots: Optional[List[Dict[str, Any]]] = None,
    bg_color: Optional[str] = None,
    output_width: Optional[int] = None,
    output_height: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    with _lock:
        frames = _read_json(FRAMES_JSON, [])
        for fr in frames:
            if fr["id"] == frame_id:
                if name is not None:
                    fr["name"] = name.strip() or fr["name"]
                if filename is not None:
                    old_file = fr.get("filename")
                    fr["filename"] = filename
                    if old_file and old_file != filename:
                        old_path = FRAMES_DIR / old_file
                        if old_path.exists():
                            try:
                                old_path.unlink()
                            except OSError:
                                pass
                if slots is not None:
                    fr["slots"] = _normalize_slots(slots)
                if bg_color is not None:
                    fr["bg_color"] = bg_color
                if output_width is not None:
                    fr["output_width"] = int(output_width)
                if output_height is not None:
                    fr["output_height"] = int(output_height)
                fr["updated_at"] = datetime.now().isoformat(timespec="seconds")
                _write_json(FRAMES_JSON, frames)
                return fr
        return None


def delete_frame(frame_id: str) -> bool:
    with _lock:
        frames = _read_json(FRAMES_JSON, [])
        target = None
        remaining = []
        for fr in frames:
            if fr["id"] == frame_id:
                target = fr
            else:
                remaining.append(fr)
        if not target:
            return False
        _write_json(FRAMES_JSON, remaining)
        file_path = FRAMES_DIR / target.get("filename", "")
        if file_path.exists():
            try:
                file_path.unlink()
            except OSError:
                pass
        return True


# ---------- Exports & User Album Registry ----------

def register_export(
    export_id: str,
    filename: str,
    frame_name: str,
    session_id: str,
    gif_filename: Optional[str] = None,
    mp4_filename: Optional[str] = None,
    user_id: Optional[str] = None,
    user_email: Optional[str] = None,
    user_name: Optional[str] = None,
    footer_text: str = "",
) -> Dict[str, Any]:
    with _lock:
        exports = _read_json(EXPORTS_JSON, {})
        record = {
            "id": export_id,
            "filename": filename,
            "gif_filename": gif_filename or "",
            "mp4_filename": mp4_filename or "",
            "frame_name": frame_name,
            "session_id": session_id,
            "user_id": user_id or "",
            "user_email": (user_email or "").lower(),
            "user_name": user_name or "",
            "footer_text": footer_text or "",
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        exports[export_id] = record
        # Keep registry tidy (last 1000 exports)
        if len(exports) > 1000:
            oldest_keys = sorted(exports.keys(), key=lambda k: exports[k].get("created_at", ""))[:-1000]
            for k in oldest_keys:
                exports.pop(k, None)
        _write_json(EXPORTS_JSON, exports)
        return record


def get_export(export_id: str) -> Optional[Dict[str, Any]]:
    with _lock:
        exports = _read_json(EXPORTS_JSON, {})
        rec = exports.get(export_id)
        if rec and (EXPORTS_DIR / rec["filename"]).exists():
            return rec
        return None


def _matches_owner(rec: Dict[str, Any], user_id: str, user_email: str = "", google_id: str = "") -> bool:
    """
    Strictly match album ownership by unique user_id (or legacy google_id).
    Never match solely by unverified email to prevent pre-hijacking cross-account album leakage.
    """
    uid = str(user_id or "").strip()
    gid = str(google_id or "").strip()
    rec_uid = str(rec.get("user_id") or "")
    return bool((uid and rec_uid == uid) or (gid and rec_uid == gid))


def list_user_exports(user_id: str, user_email: str = "", google_id: str = "") -> List[Dict[str, Any]]:
    """Return all exports owned by a specific user (Google or Local account), newest first."""
    if not any((user_id, user_email, google_id)):
        return []
    with _lock:
        exports = _read_json(EXPORTS_JSON, {})
        items = []
        for rec in exports.values():
            if not _matches_owner(rec, user_id, user_email, google_id):
                continue
            if not (EXPORTS_DIR / rec.get("filename", "")).exists():
                continue
            items.append(rec)
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items


def delete_user_export(export_id: str, user_id: str, user_email: str = "", google_id: str = "") -> bool:
    with _lock:
        exports = _read_json(EXPORTS_JSON, {})
        rec = exports.get(export_id)
        if not rec:
            return False
        if not _matches_owner(rec, user_id, user_email, google_id):
            return False
        exports.pop(export_id, None)
        _write_json(EXPORTS_JSON, exports)

        for key in ("filename", "gif_filename"):
            fname = rec.get(key)
            if fname:
                fpath = EXPORTS_DIR / fname
                if fpath.exists():
                    try:
                        fpath.unlink()
                    except OSError:
                        pass
        return True


# ---------- Session Ownership Registry (IDOR Protection) ----------

def register_session_owner(session_id: str, owner_user_id: str) -> None:
    """Bind a user-created upload/camera session to its owner's user_id."""
    if not session_id or not owner_user_id:
        return
    with _lock:
        owners = _read_json(SESSION_OWNERS_JSON, {})
        owners[session_id] = str(owner_user_id)
        if len(owners) > 2000:
            # Keep most recent 2000 entries
            keys = list(owners.keys())[:-2000]
            for k in keys:
                owners.pop(k, None)
        _write_json(SESSION_OWNERS_JSON, owners)


def get_session_owner(session_id: str) -> Optional[str]:
    """Return owner user_id for a private user session, or None for shared studio/mock sessions."""
    if not session_id:
        return None
    with _lock:
        owners = _read_json(SESSION_OWNERS_JSON, {})
        val = owners.get(session_id)
        return str(val) if val else None


def remove_session_owner(session_id: str) -> None:
    with _lock:
        owners = _read_json(SESSION_OWNERS_JSON, {})
        if session_id in owners:
            owners.pop(session_id, None)
            _write_json(SESSION_OWNERS_JSON, owners)
