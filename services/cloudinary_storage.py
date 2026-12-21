import os
import uuid
from io import BytesIO
from typing import Any, Dict, Optional

import cloudinary
import cloudinary.uploader
from PIL import Image

from .storage import FRAMES_DIR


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


def upload_frame_png(raw_bytes: bytes) -> Dict[str, Any]:
    """
    Validate PNG bytes via Pillow (convert to RGBA PNG).
    - If Cloudinary env vars are set: upload to Cloudinary and return secure_url + public_id.
    - Otherwise (local dev fallback): save inside local frames_assets/ directory.
    """
    if not raw_bytes:
        raise ValueError("File ảnh trống")
    if len(raw_bytes) > 30 * 1024 * 1024:
        raise ValueError("File ảnh quá lớn (tối đa 30MB)")

    # Validate & normalize to clean RGBA PNG
    png_buf = BytesIO()
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            rgba = img.convert("RGBA")
            rgba.save(png_buf, format="PNG")
    except Exception as exc:
        raise ValueError(f"File ảnh không hợp lệ (hãy chọn file PNG): {exc}")
    png_bytes = png_buf.getvalue()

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
