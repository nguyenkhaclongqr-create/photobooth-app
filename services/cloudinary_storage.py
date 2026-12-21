import os
import uuid
from io import BytesIO
from typing import Any, Dict, Optional

import cloudinary
import cloudinary.uploader
from PIL import Image

from .chroma_key import MAX_FRAME_UPLOAD_BYTES, process_uploaded_frame_image
from .storage import FRAMES_DIR

Image.MAX_IMAGE_PIXELS = 25_000_000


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
        try:
            _configure_cloudinary()
            cloudinary.uploader.destroy(cloudinary_public_id, resource_type="image")
        except Exception:
            pass

    if filename and not is_default:
        local_path = FRAMES_DIR / filename
        if local_path.exists():
            try:
                local_path.unlink()
            except OSError:
                pass


def upload_export_image_to_cloudinary(raw_bytes: bytes, export_id: str) -> Optional[Dict[str, str]]:
    """
    Upload the final composed 300 DPI JPEG photobooth print to Cloudinary when configured
    so QR links & albums stay permanently accessible across Render restarts.
    """
    if not raw_bytes or not is_cloudinary_configured():
        return None
    _configure_cloudinary()
    safe_slug = f"export_{export_id}_{uuid.uuid4().hex[:6]}"
    result = cloudinary.uploader.upload(
        BytesIO(raw_bytes),
        folder="photobooth_exports",
        public_id=safe_slug,
        resource_type="image",
        format="jpg",
        overwrite=True,
    )
    secure_url = result.get("secure_url")
    public_id = result.get("public_id")
    if not secure_url:
        return None
    return {"secure_url": secure_url, "public_id": public_id or ""}


def upload_export_gif_to_cloudinary(raw_bytes: bytes, export_id: str) -> Optional[Dict[str, str]]:
    """Upload the composed Boomerang GIF to Cloudinary when configured."""
    if not raw_bytes or not is_cloudinary_configured():
        return None
    _configure_cloudinary()
    safe_slug = f"boomerang_{export_id}_{uuid.uuid4().hex[:6]}"
    result = cloudinary.uploader.upload(
        BytesIO(raw_bytes),
        folder="photobooth_exports",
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


def upload_video_mp4_to_cloudinary(raw_bytes: bytes, session_id: str) -> Optional[Dict[str, str]]:
    """
    Upload an H.264 .mp4 file to Cloudinary (resource_type='video') when configured.
    Returns {'secure_url': ..., 'public_id': ...} or None if Cloudinary is not configured.
    """
    if not is_cloudinary_configured():
        return None
    _configure_cloudinary()
    safe_slug = f"tether_{session_id}_{uuid.uuid4().hex[:6]}"
    result = cloudinary.uploader.upload(
        BytesIO(raw_bytes),
        folder="photobooth_videos",
        public_id=safe_slug,
        resource_type="video",
        format="mp4",
        overwrite=True,
    )
    secure_url = result.get("secure_url")
    public_id = result.get("public_id")
    if not secure_url:
        return None
    return {"secure_url": secure_url, "public_id": public_id or ""}
