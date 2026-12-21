import io
import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("photobooth.google_drive")

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]


def _sanitize_segment(raw: str, fallback: str = "Khach", max_len: int = 40) -> str:
    """
    Convert Vietnamese / arbitrary strings into clean, filesystem & Drive-safe CamelCase/alnum segments.
    Example: "Minh Quang" -> "MinhQuang", "DH15SNV1" -> "DH15SNV1".
    """
    txt = (raw or "").strip()
    if not txt:
        return fallback
    txt = txt.replace("đ", "d").replace("Đ", "D")
    norm = unicodedata.normalize("NFKD", txt)
    ascii_only = "".join(ch for ch in norm if not unicodedata.combining(ch))
    parts = re.findall(r"[A-Za-z0-9]+", ascii_only)
    if not parts:
        return fallback
    joined = "".join(p[0].upper() + p[1:] if len(p) > 1 else p.upper() for p in parts)
    return joined[:max_len] or fallback


def build_drive_folder_name(customer_class: str, customer_name: str, session_token: str) -> str:
    """Build canonical Google Drive subfolder name: `{customer_class}_{customer_name}_{session_token}`."""
    cls_part = _sanitize_segment(customer_class, fallback="CLASS", max_len=24).upper()
    name_part = _sanitize_segment(customer_name, fallback="Khach", max_len=36)
    tok_part = re.sub(r"[^A-Za-z0-9]", "", (session_token or "").strip())[:12].upper() or "SESSION"
    return f"{cls_part}_{name_part}_{tok_part}"


def is_google_drive_configured() -> bool:
    return bool(
        os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        and os.environ.get("GOOGLE_DRIVE_ROOT_FOLDER_ID", "").strip()
    )


def _build_drive_service():
    raw_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_json:
        return None
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError as exc:
        logger.warning("google-api-python-client / google-auth not installed: %s", exc)
        return None

    try:
        info = json.loads(raw_json)
        creds = service_account.Credentials.from_service_account_info(info, scopes=DRIVE_SCOPES)
        return build("drive", "v3", credentials=creds, cache_discovery=False)
    except Exception as exc:
        logger.warning("Failed to initialize Google Drive service account client: %s", exc)
        return None


def _create_folder(service: Any, name: str, parent_id: str) -> str:
    meta = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    res = service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
    return str(res["id"])


def _upload_bytes(service: Any, name: str, data: bytes, mime_type: str, parent_id: str) -> str:
    try:
        from googleapiclient.http import MediaIoBaseUpload
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=False)
    except ImportError:
        media = io.BytesIO(data)
    meta = {"name": name, "parents": [parent_id]}
    res = service.files().create(
        body=meta,
        media_body=media,
        fields="id",
        supportsAllDrives=True,
    ).execute()
    return str(res["id"])


def upload_session_to_google_drive(
    *,
    session_token: str,
    customer_class: str,
    customer_name: str,
    composed_png_bytes: bytes,
    paired_strip_png_bytes: Optional[bytes] = None,
    process_video_path: Optional[Path] = None,
    original_photo_paths: Optional[List[Path]] = None,
    drive_service: Any = None,
    root_folder_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Archive a completed photobooth session into Google Drive:
      RootFolder / {customer_class}_{customer_name}_{session_token} /
        - ANH_GHEP_300DPI.png
        - IN_GHEP_DOI_1200x1800_300DPI.png   (when paired_strip_png_bytes provided)
        - VIDEO_QUA_TRINH_CHUP.mp4 (or .gif)
        - anh_goc/
            - 01_original.jpg ...
    Gracefully logs a warning and returns None on missing env vars or transient network failure.
    """
    root_id = (root_folder_id or os.environ.get("GOOGLE_DRIVE_ROOT_FOLDER_ID", "")).strip()
    if not root_id:
        logger.info("Google Drive root folder ID not configured; skipping Drive archive.")
        return None

    service = drive_service or _build_drive_service()
    if service is None:
        logger.info("Google Drive credentials not configured; skipping Drive archive.")
        return None

    folder_name = build_drive_folder_name(customer_class, customer_name, session_token)
    try:
        session_folder_id = _create_folder(service, folder_name, root_id)
        uploaded_files: List[str] = []

        # 1. Master 300 DPI Lossless PNG
        if composed_png_bytes:
            _upload_bytes(service, "ANH_GHEP_300DPI.png", composed_png_bytes, "image/png", session_folder_id)
            uploaded_files.append("ANH_GHEP_300DPI.png")

        # 2. Paired 1200x1800 strip print PNG (if strip_2x6 & printing included)
        if paired_strip_png_bytes:
            _upload_bytes(
                service,
                "IN_GHEP_DOI_1200x1800_300DPI.png",
                paired_strip_png_bytes,
                "image/png",
                session_folder_id,
            )
            uploaded_files.append("IN_GHEP_DOI_1200x1800_300DPI.png")

        # 3. Process Video (MP4 preferred, else GIF)
        if process_video_path and process_video_path.exists():
            ext = process_video_path.suffix.lower()
            if ext == ".mp4":
                vname, vmime = "VIDEO_QUA_TRINH_CHUP.mp4", "video/mp4"
            else:
                vname, vmime = "VIDEO_QUA_TRINH_CHUP.gif", "image/gif"
            _upload_bytes(service, vname, process_video_path.read_bytes(), vmime, session_folder_id)
            uploaded_files.append(vname)

        # 4. Subfolder `anh_goc/` containing original captured photos
        valid_originals = [p for p in (original_photo_paths or []) if p and p.exists()]
        if valid_originals:
            orig_folder_id = _create_folder(service, "anh_goc", session_folder_id)
            for idx, p in enumerate(valid_originals, start=1):
                ext = p.suffix.lower() or ".jpg"
                mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
                fname = f"{idx:02d}_{p.name}"
                _upload_bytes(service, fname, p.read_bytes(), mime, orig_folder_id)
                uploaded_files.append(f"anh_goc/{fname}")

        folder_url = f"https://drive.google.com/drive/folders/{session_folder_id}"
        return {
            "folder_id": session_folder_id,
            "folder_name": folder_name,
            "folder_url": folder_url,
            "uploaded_files": uploaded_files,
        }
    except Exception as exc:
        logger.warning("Google Drive upload failed for session %s (non-fatal fallback): %s", session_token, exc)
        return None
