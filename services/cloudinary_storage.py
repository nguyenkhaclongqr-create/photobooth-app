import os
import uuid
from io import BytesIO
from typing import Any, Dict, Optional

import cloudinary
import cloudinary.uploader
from PIL import Image

from .storage import FRAMES_DIR

# Defensive limits against oversized uploads & decompression bombs
MAX_FRAME_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB max for a PNG frame
MAX_FRAME_DIMENSION = 5000
MIN_FRAME_DIMENSION = 100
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


def upload_frame_png(raw_bytes: bytes) -> Dict[str, Any]:
    """
    Strictly validate uploaded frame via Pillow:
    - Enforces 10 MB max byte size
    - Verifies actual PNG binary signature/format (rejects disguised non-PNG files)
    - Enforces safe pixel bounds against decompression bombs
    - Re-encodes cleanly to RGBA PNG (stripping untrusted ancillary chunks/metadata)
    Uploads to Cloudinary when configured, otherwise falls back to local frames_assets/.
    """
    if not raw_bytes:
        raise ValueError("File ảnh trống")
    if len(raw_bytes) > MAX_FRAME_UPLOAD_BYTES:
        raise ValueError("File khung PNG quá lớn (tối đa 10MB)")

    # Quick PNG magic bytes check before Pillow decode
    if not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Chỉ chấp nhận file khung định dạng PNG hợp lệ (.png)")

    # Structural verification pass
    try:
        with Image.open(BytesIO(raw_bytes)) as probe:
            if (probe.format or "").upper() != "PNG":
                raise ValueError("File tải lên không phải định dạng PNG hợp lệ")
            probe.verify()
    except ValueError:
        raise
    except Image.DecompressionBombError:
        raise ValueError("File PNG có độ phân giải quá lớn (nghi ngờ decompression bomb)")
    except Exception as exc:
        raise ValueError(f"File PNG bị hỏng hoặc không hợp lệ: {exc}")

    # Full decode + dimension check + clean RGBA re-encode
    png_buf = BytesIO()
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w < MIN_FRAME_DIMENSION or h < MIN_FRAME_DIMENSION:
                raise ValueError(f"Kích thước khung quá nhỏ (tối thiểu {MIN_FRAME_DIMENSION}×{MIN_FRAME_DIMENSION}px)")
            if w > MAX_FRAME_DIMENSION or h > MAX_FRAME_DIMENSION:
                raise ValueError(f"Kích thước khung quá lớn (tối đa {MAX_FRAME_DIMENSION}×{MAX_FRAME_DIMENSION}px)")
            rgba = img.convert("RGBA")
            rgba.save(png_buf, format="PNG")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Không thể xử lý file PNG: {exc}")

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
