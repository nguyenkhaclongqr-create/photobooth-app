import base64
import gc
import logging
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cloudinary
import cloudinary.uploader
from PIL import Image, ImageOps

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


def _safe_token_slug(token_or_id: str, fallback: str = "export") -> str:
    """Sanitize unique session token for use in isolated Cloudinary folder paths (`photobooth/exports/{token}/...`)."""
    clean = re.sub(r"[^A-Za-z0-9_-]", "", (token_or_id or "").strip())[:64]
    return clean or f"{fallback}_{uuid.uuid4().hex[:12]}"


def upload_export_image_to_cloudinary(
    raw_bytes: bytes,
    export_id: str,
    session_code: str = "",
    session_token: str = "",
) -> Optional[Dict[str, str]]:
    """
    Validate magic bytes (PNG/JPEG) + size > 1024B, then upload directly to
    `photobooth/exports/{token}/final` with `overwrite=False` & NO eager transformations.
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
        tok_slug = _safe_token_slug(session_token or export_id, fallback="export")
        folder = f"photobooth/exports/{tok_slug}"
        # Unique per-token public_id (`final` or `print2x`) with overwrite=False so no session can ever overwrite another
        pub_id = "print2x" if str(export_id).startswith("print2x_") else "final"
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder=folder,
            public_id=pub_id,
            resource_type="image",
            format=fmt,
            overwrite=False,
            unique_filename=False,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {"secure_url": secure_url, "public_id": public_id or ""}
    except Exception as exc:
        logger.warning("Cloudinary image upload failed (%s): %s", export_id, exc)
        return None


def upload_export_gif_to_cloudinary(
    raw_bytes: bytes,
    export_id: str,
    session_code: str = "",
    session_token: str = "",
) -> Optional[Dict[str, str]]:
    """Upload the composed Boomerang GIF (> 0 bytes) to `photobooth/exports/{token}/gif` with overwrite=False."""
    if not raw_bytes or len(raw_bytes) <= 0 or not is_cloudinary_configured():
        return None
    try:
        _configure_cloudinary()
        tok_slug = _safe_token_slug(session_token or export_id, fallback="gif")
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder=f"photobooth/exports/{tok_slug}",
            public_id="gif",
            resource_type="image",
            format="gif",
            overwrite=False,
            unique_filename=False,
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
    session_token: str = "",
) -> Optional[Dict[str, str]]:
    """
    Upload a non-empty video (> 0 bytes, MP4/WebM) to Cloudinary (`photobooth/exports/{token}/video`, `resource_type='video'`)
    with `overwrite=False` and NO eager transformations to preserve Free credits.
    Returns `{'secure_url': ..., 'public_id': ...}` or `None` on empty/unconfigured/error.
    """
    if not raw_bytes or len(raw_bytes) <= 0 or not is_cloudinary_configured():
        return None
    try:
        _configure_cloudinary()
        tok_slug = _safe_token_slug(session_token or session_id, fallback="video")
        result = cloudinary.uploader.upload(
            BytesIO(raw_bytes),
            folder=f"photobooth/exports/{tok_slug}",
            public_id="video",
            resource_type="video",
            overwrite=False,
            unique_filename=False,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {"secure_url": secure_url, "public_id": public_id or ""}
    except Exception as exc:
        logger.warning("Cloudinary video upload failed (%s): %s", session_id, exc)
        return None


def encode_raw_photo_jpeg_bytes(file_path: Path, quality: int = 90, max_side: int = 2400) -> bytes:
    """
    Convert a raw captured photo to clean RGB JPEG (~90% quality) preserving exact aspect ratio
    (NEVER crops or stretches), capping extreme dimensions to keep Render 512MB RAM light & fast on 4G.
    """
    if not file_path or not file_path.exists():
        return b""
    try:
        im = None
        try:
            with Image.open(file_path) as raw_im:
                im = ImageOps.exif_transpose(raw_im).convert("RGB")
                if max(im.width, im.height) > max_side:
                    im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                buf = BytesIO()
                im.save(buf, format="JPEG", quality=max(75, min(95, int(quality))), optimize=True, progressive=True)
                out = buf.getvalue()
        finally:
            if im is not None:
                try:
                    im.close()
                except Exception:
                    pass
        return out if detect_valid_export_image_format(out) == "jpg" else b""
    except Exception as exc:
        logger.warning("Failed to encode raw photo %s to JPEG: %s", file_path, exc)
        return b""


def upload_raw_photo_to_cloudinary(
    file_path: Path,
    session_code: str,
    index: int,
    session_token: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Encode one raw photo to JPEG 90% and upload directly to `photobooth/exports/{token}/raw_{i}`
    with `overwrite=False` and NO eager transformations. Wrapped in try/except so a single failure never harms the session.
    """
    if not is_cloudinary_configured():
        return None
    try:
        jpeg_bytes = encode_raw_photo_jpeg_bytes(file_path, quality=90)
        if not jpeg_bytes:
            return None
        _configure_cloudinary()
        tok_slug = _safe_token_slug(session_token or session_code, fallback="session")
        safe_code = re.sub(r"[^A-Za-z0-9_-]", "", (session_code or tok_slug[:6].upper()).strip())[:32] or "PB"
        folder = f"photobooth/exports/{tok_slug}"
        slug = f"raw_{index}"
        result = cloudinary.uploader.upload(
            BytesIO(jpeg_bytes),
            folder=folder,
            public_id=slug,
            resource_type="image",
            format="jpg",
            overwrite=False,
            unique_filename=False,
        )
        secure_url = result.get("secure_url")
        public_id = result.get("public_id")
        if not secure_url:
            return None
        return {
            "index": index,
            "secure_url": secure_url,
            "public_id": public_id or "",
            "filename": f"{safe_code}_raw_{index:02d}.jpg",
        }
    except Exception as exc:
        logger.warning("Cloudinary raw photo upload failed (token=%s, idx=%d): %s", session_token or session_code, index, exc)
        return None


def upload_raw_photos_batch_to_cloudinary(
    photo_paths: List[Path],
    session_code: str,
    max_workers: int = 1,
    session_token: str = "",
    on_item_uploaded: Optional[Callable[[List[Dict[str, Any]], int, int], None]] = None,
) -> List[Dict[str, Any]]:
    """
    Upload all raw session photos to Cloudinary `photobooth/exports/{token}/raw_{i}`
    with `overwrite=False` and NO eager transformations.
    Supports progressive per-photo persistence via `on_item_uploaded(sorted_items, done_count, total_count)`
    so partial progress is immediately committed to PostgreSQL (never loses 1..k if network drops or container restarts).
    """
    if not photo_paths or not is_cloudinary_configured():
        return []
    capped_workers = max(1, min(3, int(max_workers or 1)))
    dedup_paths: List[Path] = []
    seen: set = set()
    for p in photo_paths:
        if not p:
            continue
        key = str(p.resolve()) if p.exists() else str(p)
        if key not in seen and p.exists():
            seen.add(key)
            dedup_paths.append(p)
    if not dedup_paths:
        return []

    total_count = len(dedup_paths)
    results_by_idx: Dict[int, Dict[str, Any]] = {}

    def _notify_progress() -> None:
        if on_item_uploaded is None:
            return
        try:
            snap = [results_by_idx[i] for i in sorted(results_by_idx.keys())]
            on_item_uploaded(snap, len(snap), total_count)
        except Exception as cb_exc:
            logger.warning("Raw photo progress callback failed (token=%s): %s", session_token or session_code, cb_exc)

    if capped_workers == 1:
        for idx, p in enumerate(dedup_paths, start=1):
            try:
                item = upload_raw_photo_to_cloudinary(p, session_code, idx, session_token)
                if item and item.get("secure_url"):
                    results_by_idx[idx] = item
                    _notify_progress()
            except Exception as exc:
                logger.warning("Raw photo upload failed (token=%s, idx=%d): %s", session_token or session_code, idx, exc)
            if idx % 2 == 0:
                gc.collect()
    else:
        with ThreadPoolExecutor(max_workers=capped_workers) as pool:
            future_map = {
                pool.submit(upload_raw_photo_to_cloudinary, p, session_code, idx, session_token): idx
                for idx, p in enumerate(dedup_paths, start=1)
            }
            for fut in as_completed(future_map):
                idx = future_map[fut]
                try:
                    item = fut.result()
                    if item and item.get("secure_url"):
                        results_by_idx[idx] = item
                        _notify_progress()
                except Exception as exc:
                    logger.warning("Raw photo worker failed (token=%s, idx=%d): %s", session_token or session_code, idx, exc)

    gc.collect()
    return [results_by_idx[i] for i in sorted(results_by_idx.keys())]
