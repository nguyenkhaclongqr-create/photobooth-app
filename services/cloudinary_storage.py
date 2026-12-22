import base64
import logging
import os
import re
import uuid
from io import BytesIO
from typing import Any, Dict, Optional

import cloudinary
import cloudinary.uploader
from PIL import Image

from .chroma_key import MAX_FRAME_UPLOAD_BYTES, process_uploaded_frame_image
from .storage import FRAMES_DIR

Image.MAX_IMAGE_PIXELS = 25_000_000
logger = logging.getLogger("photobooth.cloudinary")

MIN_EXPORT_IMAGE_BYTES = 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"


def detect_valid_export_image_format(raw_bytes: bytes) -> Optional[str]:
    """Verify bytes are strictly > 1024B and start with valid PNG or JPEG magic bytes. Returns 'png'/'jpg' or None."""
    if not raw_bytes or len(raw_bytes) <= MIN_EXPORT_IMAGE_BYTES:
        return None
    if raw_bytes[:8] == PNG_MAGIC:
        return "png"
    if raw_bytes[:3] == JPEG_MAGIC:
        return "jpg"
    return None


def decode_base64_image_bytes(raw_str: str) -> bytes:
    """Strip optional `data:image/...;base64,` prefix cleanly before base64 decoding."""
    txt = (raw_str or "").strip()
    if not txt:
        return b""
    if txt.lower().startswith("data:") and "," in txt:
        txt = txt.split(",", 1)[1].strip()
    try:
        return base64.b64decode(txt, validate=False)
    except Exception:
        return b""


def build_cloudinary_attachment_url(url: str, filename_stem: str = "") -> str:
    """
    Inject Cloudinary `fl_attachment` (with optional clean filename stem, e.g. `fl_attachment:PB_1EC06D`)
    right after `/upload/` so iOS Safari, Android Chrome, and Zalo download directly from CDN with the right filename.
    """
    clean_url = (url or "").strip()
    if not clean_url or "res.cloudinary.com" not in clean_url or "/upload/" not in clean_url:
        return clean_url
    if "/upload/fl_attachment" in clean_url:
        return clean_url
    safe_stem = re.sub(r"[^A-Za-z0-9_-]", "", (filename_stem or "").strip())[:64]
    flag = f"fl_attachment:{safe_stem}" if safe_stem else "fl_attachment"
    return clean_url.replace("/upload/", f"/upload/{flag}/", 1)


def _get_cloudinary_creds():
    cloud_name = os.environ.get("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.environ.get("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.environ.get("CLOUDINARY_API_SECRET", "").strip()
    return cloud_name, api_key, api_secret


def is_cloudinary_configured() -> bool:
    cloud_name, api_key, api_secret = _get_cloudinary_creds()
    return bool(cloud_name and api_key and api_secret)


def _configure_cloudinary() -> None:
    cloud_name, api_key, api_secret = _get_cloudinary_creds()
    if cloud_name and api_key and api_secret:
        cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )


def upload_frame_png(raw_bytes: bytes, remove_green: bool = True) -> Dict[str, Any]:
    """
    Strictly validate and process an uploaded frame (PNG/JPG/WEBP):
    - Enforces 10 MB max size & Pillow pixel/format security checks
    - Automatically removes #00FF00 green-screen windows (alpha = 0 + despill) when remove_green=True
    - Auto-detects photo window slots (x, y, w, h)
    - Always outputs & stores a clean RGBA .PNG asset (Cloudinary when configured, else local frames_assets/)
    """
    processed = process_uploaded_frame_image(raw_bytes, remove_green=remove_green)
    png_bytes = processed["png_bytes"]

    if is_cloudinary_configured():
        _configure_cloudinary()
        public_slug = f"frame_{uuid.uuid4().hex[:12]}"
        result = cloudinary.uploader.upload(
            BytesIO(png_bytes),
            folder="photobooth_frames",
            public_id=public_slug,
            resource_type="image",
            format="png",
            overwrite=True,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            raise ValueError("Cloudinary không trả về secure_url")
        return {
            "image_url": secure_url,
            "cloudinary_public_id": public_id,
            "filename": None,
            "storage": "cloudinary",
            "width": processed["width"],
            "height": processed["height"],
            "chroma_applied": processed["chroma_applied"],
            "detected_slots": processed["detected_slots"],
        }

    # Local fallback
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"frame_{uuid.uuid4().hex[:10]}.png"
    dest = FRAMES_DIR / filename
    dest.write_bytes(png_bytes)
    return {
        "image_url": f"/frames/{filename}",
        "cloudinary_public_id": None,
        "filename": filename,
        "storage": "local",
        "width": processed["width"],
        "height": processed["height"],
        "chroma_applied": processed["chroma_applied"],
        "detected_slots": processed["detected_slots"],
    }


def delete_frame_asset(
    cloudinary_public_id: Optional[str] = None,
    filename: Optional[str] = None,
    is_default: bool = False,
) -> None:
    if cloudinary_public_id and is_cloudinary_configured():
        destroy_cloudinary_asset(cloudinary_public_id, resource_type="image")

    if filename and not is_default:
        local_path = FRAMES_DIR / filename
        if local_path.exists():
            try:
                local_path.unlink()
            except OSError:
                pass


def destroy_cloudinary_asset(public_id: str, resource_type: str = "image") -> bool:
    """Safely delete an expired Cloudinary asset (`image` or `video`). Never raises on missing/network errors."""
    pid = (public_id or "").strip()
    if not pid or not is_cloudinary_configured():
        return False
    try:
        _configure_cloudinary()
        res = cloudinary.uploader.destroy(pid, resource_type=resource_type, invalidate=True)
        status = str((res or {}).get("result") or "")
        return status in ("ok", "not found")
    except Exception as exc:
        logger.warning("Cloudinary destroy failed (public_id=%s, type=%s): %s", pid, resource_type, exc)
        return False


def upload_export_image_to_cloudinary(
    raw_bytes: bytes,
    export_id: str,
    session_code: str = "",
) -> Optional[Dict[str, str]]:
    """
    Validate magic bytes (PNG/JPEG) + size > 1024B, then upload directly to `photobooth/exports`
    with NO eager transformations (saves Free-tier credits).
    Returns `{'secure_url': ..., 'public_id': ...}` or `None` on invalid bytes / config / network error.
    """
    if not is_cloudinary_configured():
        return None
    fmt = detect_valid_export_image_format(raw_bytes)
    if not fmt:
        logger.warning("Refusing to upload invalid/corrupt image to Cloudinary (%s, len=%d)", export_id, len(raw_bytes or b""))
        return None
    try:
        _configure_cloudinary()
        prefix = re.sub(r"[^A-Za-z0-9_-]", "", (session_code or export_id).strip())[:32] or "export"
        safe_slug = f"{prefix}_final_{uuid.uuid4().hex[:6]}"
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder="photobooth/exports",
            public_id=safe_slug,
            resource_type="image",
            format=fmt,
            overwrite=True,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {"secure_url": secure_url, "public_id": public_id or ""}
    except Exception as exc:
        logger.warning("Cloudinary image upload failed (%s): %s", export_id, exc)
        return None


def upload_export_gif_to_cloudinary(raw_bytes: bytes, export_id: str, session_code: str = "") -> Optional[Dict[str, str]]:
    """Upload the composed Boomerang GIF (> 0 bytes) to `photobooth/exports` without eager transformations."""
    if not raw_bytes or len(raw_bytes) <= 0 or not is_cloudinary_configured():
        return None
    try:
        _configure_cloudinary()
        prefix = re.sub(r"[^A-Za-z0-9_-]", "", (session_code or export_id).strip())[:32] or "boomerang"
        safe_slug = f"{prefix}_gif_{uuid.uuid4().hex[:6]}"
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder="photobooth/exports",
            public_id=safe_slug,
            resource_type="image",
            format="gif",
            overwrite=True,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {"secure_url": secure_url, "public_id": public_id or ""}
    except Exception as exc:
        logger.warning("Cloudinary GIF upload failed (%s): %s", export_id, exc)
        return None


def upload_video_mp4_to_cloudinary(
    raw_bytes: bytes,
    session_id: str,
    session_code: str = "",
) -> Optional[Dict[str, str]]:
    """
    Upload a non-empty video (> 0 bytes, MP4/WebM) to Cloudinary (`photobooth/exports`, `resource_type='video'`)
    with NO eager transformations to preserve Free credits.
    Returns `{'secure_url': ..., 'public_id': ...}` or `None` on empty/unconfigured/error.
    """
    if not raw_bytes or len(raw_bytes) <= 0 or not is_cloudinary_configured():
        return None
    try:
        _configure_cloudinary()
        prefix = re.sub(r"[^A-Za-z0-9_-]", "", (session_code or session_id).strip())[:32] or "video"
        safe_slug = f"{prefix}_video_{uuid.uuid4().hex[:6]}"
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder="photobooth/exports",
            public_id=safe_slug,
            resource_type="video",
            overwrite=True,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {"secure_url": secure_url, "public_id": public_id or ""}
    except Exception as exc:
        logger.warning("Cloudinary video upload failed (%s): %s", session_id, exc)
        return None
