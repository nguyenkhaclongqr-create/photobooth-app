import asyncio
import base64
import gc
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional
import urllib.request
from urllib.parse import quote, urlparse

import httpx
from authlib.integrations.starlette_client import OAuth
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict
from starlette.middleware.sessions import SessionMiddleware

from services.chroma_key import process_uploaded_frame_image
from services.cloudinary_storage import (
    MAX_FRAME_UPLOAD_BYTES,
    build_cloudinary_attachment_url,
    delete_frame_asset,
    destroy_cloudinary_asset,
    is_cloudinary_configured,
    upload_export_gif_to_cloudinary,
    upload_export_image_to_cloudinary,
    upload_frame_png,
    upload_raw_photos_batch_to_cloudinary,
    upload_video_mp4_to_cloudinary,
)
from services.compositor import (
    compose_boomerang_gif,
    compose_loop_mp4_if_ffmpeg,
    compose_photobooth_image,
    compose_ptb_process_video_mp4,
    compose_strip_double_sheet,
    generate_qr_data_uri,
    invalidate_frame_overlay_cache,
    render_lossless_300dpi_png_bytes,
    render_paired_strip_png_bytes,
    render_sheet_4x6_png_bytes,
    resolve_ffmpeg_exe,
)
from services.google_drive import (
    MIN_VALID_IMAGE_BYTES,
    build_drive_view_url,
    detect_valid_image_magic,
    download_drive_file_bytes,
    format_session_code,
    get_drive_file_metadata,
    is_google_drive_configured,
    open_drive_file_stream,
    upload_session_to_google_drive,
    upload_single_file_to_drive,
)
from services.database import (
    FRAME_CATEGORIES,
    IS_SQLITE,
    authenticate_admin_user,
    authenticate_local_user,
    cancel_awaiting_print_jobs_for_session,
    complete_booth_session,
    confirm_booth_session_payment,
    confirm_print_job_payment,
    count_awaiting_payment_print_jobs,
    count_pending_print_jobs,
    create_booth_session,
    create_db_frame,
    create_db_package,
    create_db_print_package,
    create_payment_order,
    create_print_job,
    create_tether_session,
    delete_db_export,
    delete_db_frame,
    delete_db_package,
    delete_db_print_package,
    expire_superseded_pending_orders,
    finish_booth_session_capture,
    get_active_tether_frame_id,
    get_active_tether_session_id,
    get_all_switch_states,
    get_booth_session,
    get_booth_session_by_export_id,
    get_booth_session_by_folder,
    get_booth_session_by_order_code,
    get_booth_sessions_by_tokens,
    get_camera_tether_mode,
    get_db_export,
    get_db_frame,
    get_db_package,
    get_db_print_package,
    get_env_watcher_api_key,
    get_free_watermark_enabled,
    get_latest_print_job_for_session,
    get_online_mode,
    get_or_create_tether_token,
    get_order_by_code,
    get_pending_print_job_for_session,
    get_pricing_enabled,
    get_print_job,
    get_print_job_by_order_code,
    get_print_jobs_by_ids,
    get_revenue_stats,
    get_tether_photo_limit,
    get_tether_session,
    has_paid_order,
    has_paid_package_order,
    infer_frame_format_type,
    init_db,
    is_admin_env_configured,
    is_payment_tx_processed,
    list_booth_sessions,
    list_db_frames,
    list_db_packages,
    list_db_print_packages,
    list_db_user_exports,
    list_expired_cloudinary_sessions,
    list_pending_frame_orders,
    list_print_jobs,
    list_tether_sessions,
    list_user_completed_booth_sessions,
    list_user_unlocked_frame_ids,
    list_user_unlocked_package_ids,
    mark_booth_session_capturing,
    mark_booth_session_cloudinary_cleaned,
    mark_order_paid,
    mark_print_jobs_status,
    register_local_user,
    rotate_tether_token,
    save_db_export,
    seed_admin_from_env,
    seed_default_packages,
    seed_default_print_packages,
    set_active_tether_frame_id,
    set_booth_session_cloudinary,
    set_booth_session_drive,
    set_camera_tether_mode,
    set_free_watermark_enabled,
    set_online_mode,
    set_pricing_enabled,
    set_switch_states,
    set_tether_photo_limit,
    set_tether_session_composed,
    set_tether_session_drive,
    set_tether_session_video,
    soft_hide_album_item,
    update_booth_session_media,
    update_booth_session_package,
    update_db_export_media,
    update_db_frame,
    update_db_package,
    update_db_print_package,
    update_tether_session_frame,
    upsert_google_user,
)
from services.mock_camera import ensure_default_frames, generate_mock_session
from scripts.generate_test_frames import generate_and_seed_test_frames
from services.payments import (
    build_vietqr_payment_info,
    extract_order_code,
    verify_and_parse_payment_webhook,
    verify_sepay_authorization,
)
from services.rate_limit import rate_limiter
from services.storage import (
    BASE_DIR,
    EXPORTS_DIR,
    FRAMES_DIR,
    HOT_FOLDER_DIR,
    delete_user_export,
    ensure_directories,
    get_export,
    get_lan_ip,
    get_session_owner,
    get_settings,
    list_user_exports,
    register_export,
    register_session_owner,
    remove_session_owner,
    save_settings,
)
from services.watcher import (
    HotFolderWatcher,
    ROOT_SESSION_ID,
    get_or_create_thumbnail,
    resolve_photo_path,
    scan_sessions,
)

STATIC_DIR = BASE_DIR / "static"

# ---------- Environment & Google OAuth Setup ----------

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
SESSION_SECRET = os.environ.get("SESSION_SECRET", "").strip() or secrets.token_hex(32)
ENV_BASE_URL = os.environ.get("BASE_URL", "").strip().rstrip("/")
IS_PRODUCTION = bool(
    os.environ.get("ENV", "").strip().lower() == "production"
    or os.environ.get("RENDER")
    or os.environ.get("RENDER_SERVICE_ID")
)
IS_HTTPS_ENV = bool(
    IS_PRODUCTION
    or os.environ.get("RENDER_EXTERNAL_HOSTNAME")
    or ENV_BASE_URL.startswith("https://")
    or os.environ.get("RENDER_EXTERNAL_URL", "").startswith("https://")
)

MAX_USER_PHOTO_BYTES = 15 * 1024 * 1024  # 15 MB per uploaded/captured student photo
MAX_TETHER_PHOTO_BYTES = 20 * 1024 * 1024  # 20 MB per DSLR JPEG upload
MAX_TETHER_VIDEO_BYTES = 50 * 1024 * 1024  # 50 MB per FFmpeg MP4 upload
MAX_USER_PHOTO_DIMENSION = 5000  # Max width or height (px) against decompression bombs
ALLOWED_PHOTO_FORMATS = {"JPEG", "PNG", "WEBP", "BMP"}
Image.MAX_IMAGE_PIXELS = 25_000_000

# Live heartbeat timestamp from laptop watcher.py (monotonic seconds)
_watcher_last_heartbeat: float = 0.0


def _build_allowed_cors_origins() -> List[str]:
    """Explicit allowlist for CORS — never combines '*' with credentials."""
    origins = [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    for candidate in (
        ENV_BASE_URL,
        os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/"),
    ):
        if candidate and candidate not in origins:
            origins.append(candidate)
    extra = os.environ.get("CORS_ORIGINS", "").strip()
    if extra:
        for item in extra.split(","):
            val = item.strip().rstrip("/")
            if val and val != "*" and val not in origins:
                origins.append(val)
    return origins

oauth = OAuth()
if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
    oauth.register(
        name="google",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )

# Live SSE subscribers
_event_loop: Optional[asyncio.AbstractEventLoop] = None
_subscribers: List[asyncio.Queue] = []


def _broadcast_event(event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    msg = json.dumps({"type": event_type, "data": payload or {}})
    if _event_loop and _event_loop.is_running():
        def _push():
            dead = []
            for q in _subscribers:
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:
                    dead.append(q)
            for q in dead:
                if q in _subscribers:
                    _subscribers.remove(q)

        _event_loop.call_soon_threadsafe(_push)


_watcher = HotFolderWatcher(on_change=lambda: _broadcast_event("sessions_updated"))


def _cleanup_stale_local_files(max_age_hours: int = 48) -> None:
    """Safely prune stale temporary export files older than 48h to keep Render ephemeral disk healthy."""
    cutoff = time.time() - max_age_hours * 3600
    for target_dir in (EXPORTS_DIR,):
        if not target_dir.exists():
            continue
        try:
            for item in target_dir.iterdir():
                if item.is_file() and item.stat().st_mtime < cutoff:
                    try:
                        item.unlink()
                    except OSError:
                        pass
        except OSError:
            pass


_last_cloudinary_cleanup_mono: float = 0.0
_cloudinary_cleanup_lock = threading.Lock()


def _is_cloudinary_cdn_url(url: Optional[str]) -> bool:
    """Return True strictly for real Cloudinary CDN URLs (never local Render/testserver `/exports/` URLs)."""
    u = (url or "").strip().lower()
    return u.startswith(("https://res.cloudinary.com/", "http://res.cloudinary.com/"))


def _cleanup_expired_cloudinary_assets(limit: int = 25) -> Dict[str, int]:
    """
    Auto-cleanup expired (> 24h) Cloudinary images, raw photos & videos to prevent Free-tier quota exhaustion.
    Every destroy() call is wrapped in try/except so missing assets or network blips never crash the server.
    """
    stats = {
        "scanned": 0,
        "destroyed_images": 0,
        "destroyed_raw_images": 0,
        "destroyed_videos": 0,
        "cleaned_sessions": 0,
    }
    if not is_cloudinary_configured():
        return stats
    try:
        expired = list_expired_cloudinary_sessions(limit=limit)
    except Exception as exc:
        logging.getLogger("photobooth.cloudinary").warning("Could not query expired Cloudinary sessions: %s", exc)
        return stats

    stats["scanned"] = len(expired)
    for bs in expired:
        tok = bs.get("session_token") or ""
        img_pid = (bs.get("cloudinary_image_public_id") or "").strip()
        vid_pid = (bs.get("cloudinary_video_public_id") or "").strip()
        raw_items = bs.get("raw_image_urls") or []
        if img_pid:
            if destroy_cloudinary_asset(img_pid, resource_type="image"):
                stats["destroyed_images"] += 1
        if vid_pid:
            if destroy_cloudinary_asset(vid_pid, resource_type="video"):
                stats["destroyed_videos"] += 1
        for r_item in raw_items:
            r_pid = str((r_item or {}).get("public_id") or "").strip()
            if r_pid:
                if destroy_cloudinary_asset(r_pid, resource_type="image"):
                    stats["destroyed_raw_images"] += 1
        try:
            if tok and mark_booth_session_cloudinary_cleaned(tok):
                stats["cleaned_sessions"] += 1
        except Exception:
            pass
    return stats


def _format_raw_image_urls_for_client(
    raw_items: Optional[List[Dict[str, Any]]],
    session_code: str,
) -> List[Dict[str, Any]]:
    """
    Enrich stored `raw_image_urls` with direct Cloudinary `fl_attachment` download URLs,
    or trusted relative `/api/exports/{token}/raw/{index}` fallback URLs when Cloudinary is unconfigured.
    """
    out: List[Dict[str, Any]] = []
    if not raw_items:
        return out
    safe_code = re.sub(r"[^A-Za-z0-9_-]", "", (session_code or "PB").strip())[:32] or "PB"
    for pos, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            continue
        url = str(item.get("secure_url") or item.get("url") or "").strip()
        is_cloud = _is_cloudinary_cdn_url(url)
        is_local_raw = bool(re.match(r"^/api/exports/[A-Za-z0-9_-]{4,64}/raw/\d+$", url))
        if not is_cloud and not is_local_raw:
            continue
        idx = int(item.get("index") or pos)
        fname = str(item.get("filename") or f"{safe_code}_raw_{idx}.jpg").strip()
        dl_url = (
            build_cloudinary_attachment_url(url, f"{safe_code}_raw_{idx}")
            if is_cloud
            else f"{url}?download=1"
        )
        out.append({
            "index": idx,
            "secure_url": url,
            "public_id": str(item.get("public_id") or "").strip(),
            "filename": fname,
            "download_url": dl_url,
        })
    return out


def _collect_all_session_raw_paths(
    source_folder: str,
    selected_paths: List[Path],
    all_photo_names: Optional[List[str]] = None,
    photo_data_urls: Optional[Dict[str, str]] = None,
    photo_urls: Optional[Dict[str, str]] = None,
) -> List[Path]:
    """
    Collect ALL raw photos captured/uploaded in the session (e.g. all 10 shots even if the user
    chose an 8-slot frame), deduplicated and preserving original capture order.
    If local ephemeral files were wiped (e.g. Render restart), also materializes from
    `photo_data_urls` / Cloudinary `photo_urls` when available.
    """
    ordered: List[Path] = []
    seen: set = set()

    def _add(p: Optional[Path]) -> None:
        if not p or not p.exists() or not p.is_file():
            return
        k = str(p.resolve())
        if k not in seen:
            seen.add(k)
            ordered.append(p)

    # 1. Explicit full photo list sent by frontend (exact capture order)
    for fname in (all_photo_names or [])[:30]:
        resolved = _resolve_or_materialize_photo_path(
            source_folder=source_folder,
            fname=fname,
            photo_data_urls=photo_data_urls,
            photo_urls=photo_urls,
        )
        _add(resolved)

    # 2. ALWAYS also scan the session folder on disk (chronological) so ALL N captured photos
    # (e.g. all 10 photos even for an 8-slot frame) are guaranteed to appear on `/d/{token}`
    if source_folder:
        folder_dir = (HOT_FOLDER_DIR / source_folder).resolve()
        if folder_dir.exists() and folder_dir.is_dir() and folder_dir.parent == HOT_FOLDER_DIR.resolve():
            img_files = [
                p for p in folder_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
            ]
            img_files.sort(key=lambda p: (p.stat().st_mtime, p.name))
            for p in img_files[:30]:
                _add(p)

    # 3. Always ensure every selected photo used in the composite is included
    for p in selected_paths:
        _add(p)

    return ordered


def _is_safe_cloudinary_image_url(raw_url: str) -> bool:
    """Strict SSRF allow-list: only HTTPS URLs hosted on res.cloudinary.com."""
    try:
        parsed = urlparse((raw_url or "").strip())
        return parsed.scheme == "https" and (parsed.hostname or "").lower() == "res.cloudinary.com"
    except Exception:
        return False


def _materialize_validated_image_bytes(source_folder: str, fname: str, img_bytes: bytes) -> Optional[Path]:
    """
    Validate raw image bytes (magic bytes + Pillow Image.open + MAX_IMAGE_PIXELS)
    and materialize safely inside HOT_FOLDER_DIR/{source_folder}/{safe_fname}.
    """
    if not img_bytes or len(img_bytes) < 64 or len(img_bytes) > 15 * 1024 * 1024:
        return None
    safe_folder = re.sub(r"[^A-Za-z0-9_.-]", "", (source_folder or "").strip())[:80]
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "", Path(fname or "").name)[:120]
    if not safe_folder or not safe_name or safe_name.startswith("."):
        return None
    if Path(safe_name).suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        safe_name = f"{Path(safe_name).stem}.jpg"

    hot_root = HOT_FOLDER_DIR.resolve()
    target_dir = (hot_root / safe_folder).resolve()
    if target_dir.parent != hot_root:
        return None

    # Validate actual image integrity via Pillow (decompression bomb protected by Image.MAX_IMAGE_PIXELS)
    im = None
    try:
        im = Image.open(BytesIO(img_bytes))
        im.verify()
    except Exception:
        return None
    finally:
        if im is not None:
            try:
                im.close()
            except Exception:
                pass

    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = (target_dir / safe_name).resolve()
    if target_path.parent != target_dir:
        return None
    target_path.write_bytes(img_bytes)
    return target_path


def _resolve_or_materialize_photo_path(
    source_folder: str,
    fname: str,
    photo_data_urls: Optional[Dict[str, str]] = None,
    photo_urls: Optional[Dict[str, str]] = None,
    existing_raw_items: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Path]:
    """
    3-tier photo resolver resilient to Render Free ephemeral disk wipes:
      1. Local disk (`HOT_FOLDER_DIR/{source_folder}/{fname}`)
      2. Direct frontend base64 data URL (`photo_data_urls[fname]`)
      3. Validated Cloudinary HTTPS URL (`photo_urls[fname]` or `existing_raw_items`)
    """
    # Tier 1: Local disk
    resolved = resolve_photo_path(source_folder, fname)
    if resolved and resolved.exists() and resolved.stat().st_size > 0:
        return resolved

    # Tier 2: Direct base64 image data from frontend
    if photo_data_urls and fname in photo_data_urls:
        raw_data_url = str(photo_data_urls.get(fname) or "").strip()
        if raw_data_url:
            b64_part = raw_data_url.split(",", 1)[1] if "," in raw_data_url else raw_data_url
            try:
                decoded = base64.b64decode(b64_part, validate=False)
                mat = _materialize_validated_image_bytes(source_folder, fname, decoded)
                if mat:
                    return mat
            except Exception:
                pass

    # Tier 3: Cloudinary HTTPS URL (from payload.photo_urls or existing session raw_image_urls)
    cand_urls: List[str] = []
    if photo_urls and fname in photo_urls:
        u = str(photo_urls.get(fname) or "").strip()
        if _is_safe_cloudinary_image_url(u):
            cand_urls.append(u)
    if existing_raw_items:
        base_stem = Path(fname).stem.lower()
        for item in existing_raw_items:
            if not isinstance(item, dict):
                continue
            item_url = str(item.get("secure_url") or "").strip()
            item_fn = str(item.get("filename") or "").lower()
            if item_url and _is_safe_cloudinary_image_url(item_url) and (
                item_fn == fname.lower() or (base_stem and base_stem in item_fn)
            ):
                if item_url not in cand_urls:
                    cand_urls.append(item_url)

    for cl_url in cand_urls:
        try:
            req = urllib.request.Request(cl_url, headers={"User-Agent": "PhotoboothStudio/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                dl_bytes = resp.read(15 * 1024 * 1024 + 1)
            if dl_bytes and len(dl_bytes) <= 15 * 1024 * 1024:
                mat = _materialize_validated_image_bytes(source_folder, fname, dl_bytes)
                if mat:
                    return mat
        except Exception:
            continue

    return None


def _resolve_selected_slot_photo_names(
    needed: int,
    photos: Optional[List[str]] = None,
    selected_photo_ids: Optional[List[str]] = None,
    selected_photo_indices: Optional[List[int]] = None,
    all_photos: Optional[List[str]] = None,
) -> List[str]:
    """
    Resolve the exact `needed` slot photo filenames strictly from frontend selection
    (`selected_photo_ids` -> `selected_photo_indices` -> `photos`).
    NEVER slices `all_photos[:needed]` automatically!
    """
    chosen: List[str] = []
    if selected_photo_ids and len(selected_photo_ids) > 0:
        chosen = [str(x or "").strip() for x in selected_photo_ids[:needed]]
    elif selected_photo_indices and len(selected_photo_indices) > 0 and all_photos:
        for raw_idx in selected_photo_indices[:needed]:
            try:
                idx = int(raw_idx)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Chỉ số ảnh được chọn không hợp lệ.")
            if idx < 0 or idx >= len(all_photos):
                raise HTTPException(
                    status_code=400,
                    detail=f"Chỉ số ảnh #{idx + 1} vượt quá số ảnh đã chụp ({len(all_photos)}).",
                )
            chosen.append(str(all_photos[idx] or "").strip())
    elif photos and len(photos) > 0:
        chosen = [str(x or "").strip() for x in photos[:needed]]

    filled = [f for f in chosen if f]
    if len(chosen) < needed or len(filled) < needed:
        raise HTTPException(
            status_code=400,
            detail=f"Khung này cần đúng {needed} ảnh (bạn mới chọn {len(filled)}/{needed}).",
        )
    return chosen[:needed]


def _maybe_schedule_cloudinary_cleanup(background_tasks: Optional[BackgroundTasks] = None) -> None:
    """Throttled lightweight hook: run 24h Cloudinary cleanup at most once per hour in background."""
    global _last_cloudinary_cleanup_mono
    if not is_cloudinary_configured():
        return
    now_m = time.monotonic()
    with _cloudinary_cleanup_lock:
        if now_m - _last_cloudinary_cleanup_mono < 3600.0:
            return
        _last_cloudinary_cleanup_mono = now_m
    if background_tasks is not None:
        background_tasks.add_task(_cleanup_expired_cloudinary_assets, 25)
    else:
        threading.Thread(target=_cleanup_expired_cloudinary_assets, args=(25,), daemon=True).start()


def _run_heavy_startup_tasks() -> None:
    """Run non-critical frame seeding & cleanup off the event loop so uvicorn binds $PORT immediately."""
    boot_log = logging.getLogger("photobooth.startup")
    boot_log.info(
        "Media storage check: cloudinary=%s, google_drive=%s",
        "enabled" if is_cloudinary_configured() else "not_configured",
        "enabled" if is_google_drive_configured() else "not_configured",
    )
    for label, fn in (
        ("ensure_default_frames", ensure_default_frames),
        ("generate_and_seed_test_frames", lambda: generate_and_seed_test_frames(force_regen=False, upload_to_cloudinary=False)),
        ("invalidate_frames_cache", _invalidate_frames_cache),
        ("cleanup_stale_local_files", lambda: _cleanup_stale_local_files(48)),
        ("cleanup_expired_cloudinary", lambda: _cleanup_expired_cloudinary_assets(25)),
    ):
        try:
            fn()
        except Exception as exc:
            boot_log.warning("Startup background task '%s' failed: %s", label, exc)
    try:
        if not scan_sessions():
            generate_mock_session(photo_count=6)
    except Exception as exc:
        boot_log.warning("Startup mock session seed failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _event_loop
    _event_loop = asyncio.get_running_loop()
    boot_log = logging.getLogger("photobooth.startup")
    ensure_directories()

    # Resilient DB init (retry once on transient Render PostgreSQL wakeup)
    for attempt in (1, 2):
        try:
            await asyncio.to_thread(init_db)
            break
        except Exception as exc:
            boot_log.warning("init_db attempt %s failed: %s", attempt, exc)
            if attempt == 1:
                await asyncio.sleep(1.5)

    for label, fn in (
        ("seed_admin_from_env", seed_admin_from_env),
        ("seed_default_packages", seed_default_packages),
        ("seed_default_print_packages", seed_default_print_packages),
    ):
        try:
            await asyncio.to_thread(fn)
        except Exception as exc:
            boot_log.warning("Startup seed '%s' failed: %s", label, exc)

    # Defer heavier 40-frame DB/disk verification to background so Render /health responds in <2s
    bg_seed_task = asyncio.create_task(asyncio.to_thread(_run_heavy_startup_tasks))

    try:
        _watcher.start()
    except Exception:
        pass
    try:
        yield
    finally:
        if not bg_seed_task.done():
            bg_seed_task.cancel()
        _watcher.stop()


app = FastAPI(
    title="Photobooth Studio Web App",
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

# SessionMiddleware sets HttpOnly automatically; SameSite="lax" + Secure on HTTPS/production
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="pb_session",
    same_site="lax",
    https_only=IS_HTTPS_ENV,
    max_age=60 * 60 * 24 * 7,
)

app.add_middleware(GZipMiddleware, minimum_size=500)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_build_allowed_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # 100% Free kiosk speed boost: cache immutable versioned static assets & frame PNGs in browser cache
    if request.method in ("GET", "HEAD") and response.status_code == 200:
        path = request.url.path or ""
        if path.startswith(("/static/css/", "/static/js/")) and request.query_params.get("v"):
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif path.startswith(("/static/img/", "/static/frames/", "/frames/")):
            response.headers.setdefault("Cache-Control", "public, max-age=86400")
    return response

ensure_directories()
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/frames", StaticFiles(directory=str(FRAMES_DIR)), name="frames")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")


# ---------- URL Resolution Helpers ----------

def _is_local_hostname(hostname: str) -> bool:
    h = (hostname or "").strip().lower()
    return h in {"", "localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "testserver"}


def _resolve_request_origin(request: Request) -> str:
    """Resolve scheme + host respecting Render/reverse-proxy X-Forwarded-* headers (enforces https on public domains)."""
    raw_proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    proto = raw_proto.split(",")[0].strip().lower()
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or ""
    host = raw_host.split(",")[0].strip()
    if host:
        hostname = host.split(":")[0].lower()
        if not _is_local_hostname(hostname) and (IS_HTTPS_ENV or hostname.endswith(".onrender.com") or proto == "https"):
            proto = "https"
        return f"{proto}://{host}".rstrip("/")
    port = request.url.port or int(os.environ.get("PORT", 8000))
    return f"http://localhost:{port}"


def _resolve_oauth_base_url(request: Request) -> str:
    """Resolve public base URL for Google OAuth redirect_uri (supports BASE_URL, Render HTTPS, or localhost)."""
    if ENV_BASE_URL:
        return ENV_BASE_URL
    origin = _resolve_request_origin(request)
    hostname = origin.split("://", 1)[-1].split(":")[0].lower()
    if hostname not in {"", "testserver", "0.0.0.0"}:
        return origin
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        return render_url
    port = request.url.port or int(os.environ.get("PORT", 8000))
    return f"http://localhost:{port}"


def _resolve_auto_base_url(request: Request) -> str:
    """
    Resolve best absolute URL for QR codes (`https://<domain>/d/{token}` on production/Render):
    1. ENV BASE_URL if set (upgraded to https if public).
    2. Reverse proxy HTTPS/public host (e.g. https://photobooth-app-lkoy.onrender.com).
    3. RENDER_EXTERNAL_URL if set.
    4. Local Windows LAN IP (http://<LAN_IP>:<port>) ONLY for local development.
    """
    if ENV_BASE_URL:
        u = ENV_BASE_URL.rstrip("/")
        h = u.split("://", 1)[-1].split("/")[0].split(":")[0].lower()
        if u.startswith("http://") and not _is_local_hostname(h) and (IS_HTTPS_ENV or h.endswith(".onrender.com")):
            u = "https://" + u[len("http://"):]
        return u

    origin = _resolve_request_origin(request)
    hostname = origin.split("://", 1)[-1].split(":")[0].lower()

    if hostname and not _is_local_hostname(hostname):
        return origin

    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        if render_url.startswith("http://"):
            render_url = "https://" + render_url[len("http://"):]
        return render_url

    lan_ip = get_lan_ip()
    port = request.url.port or int(os.environ.get("PORT", 8000))
    return f"http://{lan_ip}:{port}"


# ---------- Auth Helpers & Routes ----------

def _get_session_user(request: Request) -> Optional[Dict[str, Any]]:
    user = request.session.get("user")
    if isinstance(user, dict) and user.get("id") and (user.get("email") or user.get("identifier")):
        return user
    return None


def require_google_user(request: Request) -> Dict[str, Any]:
    """Dependency that strictly blocks unauthenticated user requests with HTTP 401."""
    user = _get_session_user(request)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Vui lòng đăng nhập tài khoản để sử dụng tính năng này.",
        )
    return user


def _get_session_admin(request: Request) -> Optional[Dict[str, Any]]:
    adm = request.session.get("admin_user")
    if isinstance(adm, dict) and adm.get("role") == "admin" and adm.get("id"):
        return adm
    user = request.session.get("user")
    if isinstance(user, dict) and user.get("role") == "admin" and user.get("id"):
        return user
    return None


def require_admin_user(request: Request) -> Dict[str, Any]:
    """
    Strict RBAC dependency for Admin routes:
    - Not logged in at all -> 401 Unauthorized
    - Logged in as regular student (role != 'admin') -> 403 Forbidden
    - Logged in as Admin (role == 'admin') -> allowed
    """
    admin = _get_session_admin(request)
    if admin:
        return admin
    if _get_session_user(request):
        raise HTTPException(
            status_code=403,
            detail="Bạn không có quyền Quản trị viên (Admin) để thực hiện thao tác này.",
        )
    raise HTTPException(
        status_code=401,
        detail="Vui lòng đăng nhập tài khoản Quản trị viên (Admin).",
    )


def require_tether_or_admin(request: Request) -> Dict[str, Any]:
    """
    Authenticate requests from the laptop watcher.py script (via X-Watcher-Key or X-Tether-Token header)
    or from a logged-in Admin session. Constant-time comparison prevents timing attacks.
    """
    admin = _get_session_admin(request)
    if admin:
        return admin

    provided = (
        request.headers.get("x-watcher-key")
        or request.headers.get("x-tether-token")
        or ""
    ).strip()
    if provided:
        expected = get_or_create_tether_token()
        if expected and hmac.compare_digest(provided, expected):
            return {"id": "tether_watcher", "role": "admin", "provider": "watcher_key"}
        raise HTTPException(status_code=401, detail="WATCHER_API_KEY / Tether Token không hợp lệ.")

    if _get_session_user(request):
        raise HTTPException(status_code=403, detail="Chỉ Admin hoặc Tether Watcher được phép truy cập.")
    raise HTTPException(status_code=401, detail="Thiếu X-Watcher-Key / X-Tether-Token hoặc phiên đăng nhập Admin.")


class AdminLoginPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: str


@app.get("/api/admin/me")
async def api_admin_me(request: Request):
    admin = _get_session_admin(request)
    return {
        "authenticated": bool(admin),
        "admin": admin,
        "admin_configured": is_admin_env_configured(),
        "storage_mode": "cloudinary" if is_cloudinary_configured() else "local",
        "db_mode": "sqlite" if IS_SQLITE else "postgresql",
    }


@app.post("/auth/admin-login")
async def auth_admin_login(payload: AdminLoginPayload, request: Request):
    client_ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_and_record(
        bucket="admin_login",
        key=client_ip,
        max_attempts=5,
        window_seconds=300,
        error_message="Quá nhiều lần đăng nhập Admin sai.",
    )
    try:
        admin_user = authenticate_admin_user(payload.username, payload.password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    rate_limiter.reset("admin_login", client_ip)
    request.session["admin_user"] = admin_user
    return {"ok": True, "admin": admin_user}


@app.post("/auth/admin-logout")
async def auth_admin_logout(request: Request):
    request.session.pop("admin_user", None)
    user = request.session.get("user")
    if isinstance(user, dict) and user.get("role") == "admin":
        request.session.pop("user", None)
    return {"ok": True}


class RegisterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str
    identifier: str  # Email or MSSV
    password: str


class LocalLoginPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: str  # Email or MSSV
    password: str


@app.post("/auth/register")
async def auth_register(payload: RegisterPayload, request: Request):
    client_ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_and_record(
        bucket="register",
        key=client_ip,
        max_attempts=5,
        window_seconds=900,
        error_message="Quá nhiều yêu cầu tạo tài khoản từ địa chỉ này.",
    )
    try:
        session_user = register_local_user(
            full_name=payload.full_name,
            identifier=payload.identifier,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    request.session["user"] = session_user
    return {"ok": True, "user": session_user}


@app.post("/auth/login-local")
async def auth_login_local(payload: LocalLoginPayload, request: Request):
    client_ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_and_record(
        bucket="local_login",
        key=client_ip,
        max_attempts=10,
        window_seconds=300,
        error_message="Quá nhiều lần đăng nhập thất bại.",
    )
    try:
        session_user = authenticate_local_user(
            identifier=payload.identifier,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    rate_limiter.reset("local_login", client_ip)
    request.session["user"] = session_user
    return {"ok": True, "user": session_user}


def _is_oauth_configured() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


@app.get("/api/me")
async def api_me(request: Request):
    user = _get_session_user(request)
    return {
        "authenticated": bool(user),
        "user": user,
        "oauth_configured": _is_oauth_configured(),
    }


@app.get("/auth/login")
async def auth_login(request: Request):
    client_ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_and_record(
        bucket="google_login",
        key=client_ip,
        max_attempts=20,
        window_seconds=300,
        error_message="Quá nhiều yêu cầu đăng nhập Google.",
    )
    if not _is_oauth_configured():
        return RedirectResponse(url="/?auth_error=not_configured", status_code=302)
    redirect_uri = f"{_resolve_oauth_base_url(request)}/auth/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri, prompt="select_account")


@app.get("/auth/callback")
async def auth_callback(request: Request):
    if not _is_oauth_configured():
        return RedirectResponse(url="/?auth_error=not_configured", status_code=302)
    try:
        token = await oauth.google.authorize_access_token(request)
        userinfo = token.get("userinfo")
        if not userinfo:
            resp = await oauth.google.get("https://openidconnect.googleapis.com/v1/userinfo", token=token)
            userinfo = resp.json()
        if not userinfo or not userinfo.get("email"):
            return RedirectResponse(url="/?auth_error=missing_profile", status_code=302)
        if userinfo.get("email_verified") is False:
            return RedirectResponse(url="/?auth_error=unverified_email", status_code=302)

        session_user = upsert_google_user(
            google_id=str(userinfo.get("sub") or userinfo.get("email")),
            email=str(userinfo.get("email")).lower(),
            full_name=str(userinfo.get("name") or userinfo.get("email").split("@")[0]),
            avatar_url=str(userinfo.get("picture") or ""),
            email_verified=bool(userinfo.get("email_verified", True)),
        )
        request.session["user"] = session_user
        return RedirectResponse(url="/", status_code=302)
    except Exception:
        return RedirectResponse(url="/?auth_error=oauth_failed", status_code=302)


@app.post("/auth/logout")
async def auth_logout_post(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/auth/logout")
async def auth_logout_get(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=302)


# ---------- Pages ----------

@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def page_customer():
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/admin", response_class=HTMLResponse)
async def page_admin():
    return FileResponse(
        STATIC_DIR / "admin.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    return {"status": "ok"}


@app.get("/d/{export_id}", response_class=HTMLResponse)
async def page_download(export_id: str):
    """
    Strictly look up `WHERE session_token = :token` (or exact `export_id = :token`) — NEVER fall back to latest!
    Returns HTTP 404 with static `/static/img/smc-logo.png` when token does not exist, and always sends
    `Cache-Control: no-store, max-age=0` so phones/Zalo never cache another person's QR page.
    """
    no_store_headers = {"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"}
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    if not bs and not rec:
        not_found_html = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Không tìm thấy mã QR — SMC Photobooth Studio</title>
  <style>
    body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#FAF9F6;color:#222;font-family:'Be Vietnam Pro',system-ui,sans-serif;padding:18px;}
    .card{max-width:440px;width:100%;background:#fff;border:1px solid #EAE7E1;border-radius:20px;padding:28px 22px;text-align:center;box-shadow:0 8px 30px rgba(0,0,0,0.06);}
    .logo{width:72px;height:72px;object-fit:contain;border-radius:50%;margin:0 auto 12px;display:block;}
    h1{margin:0 0 8px;font-size:20px;}
    p{margin:0;color:#7A7670;font-size:14px;line-height:1.5;}
  </style>
</head>
<body>
  <div class="card">
    <img class="logo" src="/static/img/smc-logo.png" alt="SMC Logo" />
    <h1>Không tìm thấy phiên chụp (404)</h1>
    <p>Mã QR hoặc đường dẫn này không tồn tại hoặc đã bị xóa. Vui lòng kiểm tra lại mã QR đúng của bạn.</p>
  </div>
</body>
</html>"""
        return HTMLResponse(content=not_found_html, status_code=404, headers=no_store_headers)
    return FileResponse(STATIC_DIR / "download.html", headers=no_store_headers)


@app.get("/tether/{session_id}", response_class=HTMLResponse)
async def page_tether_album(session_id: str):
    return FileResponse(STATIC_DIR / "tether_album.html")


@app.get("/album/{session_id}", response_class=HTMLResponse)
async def page_public_album(session_id: str):
    return FileResponse(STATIC_DIR / "tether_album.html")


# ---------- Live SSE Stream ----------

@app.get("/api/events")
async def sse_events(request: Request):
    if not _get_session_user(request) and not _get_session_admin(request):
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để nhận cập nhật trực tiếp.")
    queue: asyncio.Queue = asyncio.Queue(maxsize=32)
    _subscribers.append(queue)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            if queue in _subscribers:
                _subscribers.remove(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------- System Info & Settings (Admin-compatible) ----------

class SettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    public_base_url: Optional[str] = None
    studio_name: Optional[str] = None
    camera_tether_mode: Optional[bool] = None
    online_mode: Optional[bool] = None
    pricing_enabled: Optional[bool] = None
    free_watermark_enabled: Optional[bool] = None
    tether_photo_limit: Optional[int] = None


@app.get("/api/info")
def api_info(request: Request):
    settings = get_settings()
    is_admin = _get_session_admin(request) is not None
    if not is_admin:
        # Expose only safe public studio branding to unauthenticated / regular users
        return JSONResponse(
            {"settings": {"studio_name": settings.get("studio_name", "PHOTOBOOTH STUDIO")}},
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    lan_ip = get_lan_ip()
    port = request.url.port or int(os.environ.get("PORT", 8000))
    auto_url = _resolve_auto_base_url(request)
    is_public = not auto_url.startswith(f"http://{lan_ip}:") and "localhost" not in auto_url and "127.0.0.1" not in auto_url
    return JSONResponse(
        {
            "lan_ip": lan_ip,
            "port": port,
            "is_public": is_public,
            "auto_base_url": auto_url,
            "effective_base_url": settings["public_base_url"] or auto_url,
            "hot_folder": str(HOT_FOLDER_DIR),
            "settings": settings,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/settings")
def api_save_settings(
    payload: SettingsPayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    data = payload.model_dump(exclude_none=True)
    sw_tether = data.pop("camera_tether_mode", None)
    sw_pricing = data.pop("pricing_enabled", None)
    if sw_pricing is None and "online_mode" in data:
        sw_pricing = data.pop("online_mode")
    else:
        data.pop("online_mode", None)
    sw_wm = data.pop("free_watermark_enabled", None)
    if sw_tether is not None or sw_pricing is not None or sw_wm is not None:
        switches = set_switch_states(
            camera_tether_mode=sw_tether,
            pricing_enabled=sw_pricing,
            free_watermark_enabled=sw_wm,
        )
    else:
        switches = get_all_switch_states()
    if "tether_photo_limit" in data:
        set_tether_photo_limit(int(data.pop("tether_photo_limit")))
    updated = save_settings(data)
    updated["camera_tether_mode"] = switches["camera_tether_mode"]
    updated["pricing_enabled"] = switches["pricing_enabled"]
    updated["paid_mode"] = switches["pricing_enabled"]
    updated["online_mode"] = switches["pricing_enabled"]
    updated["free_watermark_enabled"] = switches["free_watermark_enabled"]
    updated["tether_photo_limit"] = get_tether_photo_limit()
    _broadcast_event("settings_updated", switches)
    _broadcast_event("tether_updated", switches)
    return JSONResponse(
        {"ok": True, "settings": updated, **switches},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


# ---------- Public / User Operating Modes Snapshot ----------

@app.get("/api/modes")
def api_modes(request: Request):
    user = _get_session_user(request)
    unlocked = list_user_unlocked_frame_ids(user["id"]) if user else []
    unlocked_pkgs = list_user_unlocked_package_ids(user["id"]) if user else []
    switches = get_all_switch_states()
    return JSONResponse(
        {
            "camera_tether_mode": switches["camera_tether_mode"],
            "pricing_enabled": switches["pricing_enabled"],
            "paid_mode": switches["pricing_enabled"],
            "online_mode": switches["pricing_enabled"],
            "free_watermark_enabled": switches["free_watermark_enabled"],
            "unlocked_frame_ids": unlocked,
            "unlocked_package_ids": unlocked_pkgs,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


class OnlineModePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class AdminSwitchesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    camera_tether_mode: Optional[bool] = None
    pricing_enabled: Optional[bool] = None
    paid_mode: Optional[bool] = None
    free_watermark_enabled: Optional[bool] = None


@app.post("/api/admin/online-mode")
def api_admin_set_online_mode(
    payload: OnlineModePayload,
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    switches = set_switch_states(pricing_enabled=bool(payload.enabled))
    _broadcast_event("settings_updated", switches)
    _broadcast_event("tether_updated", switches)
    return JSONResponse(
        {"ok": True, **switches},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/switches")
def api_admin_update_switches(
    payload: AdminSwitchesPayload,
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin-only endpoint to independently toggle the 3 master switches directly in PostgreSQL (fast, non-blocking)."""
    pricing_val = payload.pricing_enabled if payload.pricing_enabled is not None else payload.paid_mode
    switches = set_switch_states(
        camera_tether_mode=payload.camera_tether_mode,
        pricing_enabled=pricing_val,
        free_watermark_enabled=payload.free_watermark_enabled,
    )
    # Invalidate RAM frame cache immediately so effective_price & pricing_enabled stay 100% synced with DB
    _invalidate_frames_cache()

    if payload.camera_tether_mode is True:
        active_sid = get_active_tether_session_id()
        if not active_sid or not get_tether_session(active_sid):
            created = create_tether_session(
                photo_limit=get_tether_photo_limit(),
                frame_id=get_active_tether_frame_id(),
            )
            (HOT_FOLDER_DIR / created["id"]).mkdir(parents=True, exist_ok=True)

    _broadcast_event("settings_updated", switches)
    _broadcast_event("tether_updated", switches)

    # Lightweight response for pricing/watermark toggles (instant <50ms), full snapshot when tether toggled
    if payload.camera_tether_mode is not None:
        resp_body = _build_tether_admin_snapshot(request)
    else:
        resp_body = {"ok": True, **switches}
    return JSONResponse(
        resp_body,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


# ---------- Camera Tether Mode (Admin-Only Control + Watcher Upload APIs) ----------

def _get_tether_session_photos(session_id: str) -> List[Dict[str, Any]]:
    if not session_id:
        return []
    safe_id = Path(session_id).name
    if safe_id != session_id or safe_id.startswith("."):
        return []
    folder = (HOT_FOLDER_DIR / safe_id).resolve()
    if folder.parent != HOT_FOLDER_DIR.resolve() or not folder.exists() or not folder.is_dir():
        return []
    imgs = sorted(
        [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}],
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    return [
        {
            "filename": p.name,
            "url": f"/api/tether/album/{quote(safe_id)}/photo/{quote(p.name)}",
            "admin_thumb_url": f"/api/thumb/{quote(safe_id)}/{quote(p.name)}",
        }
        for p in imgs
    ]


def _resolve_tether_video_url(meta: Dict[str, Any]) -> Optional[str]:
    if not meta:
        return None
    vurl = (meta.get("video_url") or "").strip()
    if vurl.startswith("http://") or vurl.startswith("https://"):
        return vurl
    vf = meta.get("video_filename") or ""
    if vf and (EXPORTS_DIR / vf).exists():
        return f"/api/tether/album/{quote(meta['id'])}/video"
    return None


def _resolve_tether_composed_url(meta: Dict[str, Any]) -> Optional[str]:
    if not meta:
        return None
    curl = (meta.get("composed_url") or "").strip()
    if curl.startswith("http://") or curl.startswith("https://"):
        return curl
    cf = meta.get("composed_filename") or ""
    if cf and (EXPORTS_DIR / cf).exists():
        return f"/exports/{cf}"
    return None


_tether_qr_uri_cache: Dict[str, str] = {}


def _get_cached_tether_qr(qr_url: str) -> str:
    """Tiny bounded cache (max 8 QR data URIs, ~2KB each) so /api/admin/tether polls never reallocate PIL images."""
    if not qr_url:
        return ""
    cached = _tether_qr_uri_cache.get(qr_url)
    if cached is not None:
        return cached
    uri = generate_qr_data_uri(qr_url)
    if len(_tether_qr_uri_cache) >= 8:
        _tether_qr_uri_cache.clear()
    _tether_qr_uri_cache[qr_url] = uri
    return uri


def _build_tether_admin_snapshot(request: Request) -> Dict[str, Any]:
    switches = get_all_switch_states()
    enabled = switches["camera_tether_mode"]
    photo_limit = get_tether_photo_limit()
    active_sid = get_active_tether_session_id()
    active_frame_id = get_active_tether_frame_id()
    active_meta = get_tether_session(active_sid) if active_sid else None

    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)

    now_mono = time.monotonic()
    last_seen_sec = int(now_mono - _watcher_last_heartbeat) if _watcher_last_heartbeat > 0 else None
    watcher_connected = bool(last_seen_sec is not None and last_seen_sec <= 12)

    active_photos = _get_tether_session_photos(active_sid) if active_meta else []
    video_url = _resolve_tether_video_url(active_meta) if active_meta else None
    composed_url = _resolve_tether_composed_url(active_meta) if active_meta else None

    qr_url = f"{base_url}/album/{active_sid}" if active_meta else ""
    qr_data_uri = _get_cached_tether_qr(qr_url) if qr_url else ""

    recent = []
    for item in list_tether_sessions(limit=10):
        p_list = _get_tether_session_photos(item["id"])
        recent.append({
            **item,
            "photo_count": len(p_list),
            "has_video": bool(_resolve_tether_video_url(item)),
            "has_composed": bool(_resolve_tether_composed_url(item)),
            "qr_url": f"{base_url}/album/{item['id']}",
        })

    return {
        "ok": True,
        "camera_tether_mode": switches["camera_tether_mode"],
        "pricing_enabled": switches["pricing_enabled"],
        "paid_mode": switches["pricing_enabled"],
        "online_mode": switches["pricing_enabled"],
        "free_watermark_enabled": switches["free_watermark_enabled"],
        "tether_photo_limit": photo_limit,
        "active_frame_id": (active_meta or {}).get("frame_id") or active_frame_id,
        "active_session_id": active_sid if active_meta else "",
        "active_session": {
            **(active_meta or {}),
            "photo_count": len(active_photos),
            "photos": active_photos,
            "has_video": bool(video_url),
            "video_url": video_url,
            "has_composed": bool(composed_url),
            "composed_url": composed_url,
            "qr_url": qr_url,
            "qr_data_uri": qr_data_uri,
        } if active_meta else None,
        "watcher_connected": watcher_connected,
        "watcher_last_seen_seconds": last_seen_sec,
        "tether_token": get_or_create_tether_token(),
        "tether_token_from_env": bool(get_env_watcher_api_key()),
        "server_base_url": base_url,
        "recent_sessions": recent,
    }


class TetherModePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    photo_limit: Optional[int] = None
    frame_id: Optional[str] = None


class NewTetherSessionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = ""
    photo_limit: Optional[int] = None
    frame_id: Optional[str] = None


@app.get("/api/admin/tether")
def api_admin_get_tether(
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    return JSONResponse(
        _build_tether_admin_snapshot(request),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/tether-mode")
def api_admin_set_tether_mode(
    payload: TetherModePayload,
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    if payload.frame_id is not None:
        set_active_tether_frame_id(payload.frame_id)
        fr = get_db_frame(payload.frame_id) if payload.frame_id else None
        if fr and payload.photo_limit is None:
            set_tether_photo_limit(fr.get("slot_count") or len(fr.get("slots", [])) or 6)
    if payload.photo_limit is not None:
        set_tether_photo_limit(payload.photo_limit)
    set_camera_tether_mode(payload.enabled)

    # Auto-create an active tether session when turning ON if none exists yet
    active_sid = get_active_tether_session_id()
    if payload.enabled:
        if not active_sid or not get_tether_session(active_sid):
            created = create_tether_session(
                photo_limit=get_tether_photo_limit(),
                frame_id=get_active_tether_frame_id(),
            )
            (HOT_FOLDER_DIR / created["id"]).mkdir(parents=True, exist_ok=True)
        elif payload.frame_id is not None:
            update_tether_session_frame(active_sid, payload.frame_id, get_tether_photo_limit())

    _broadcast_event("tether_updated")
    _broadcast_event("sessions_updated")
    return JSONResponse(
        _build_tether_admin_snapshot(request),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/tether/new-session")
def api_admin_new_tether_session(
    request: Request,
    payload: Optional[NewTetherSessionPayload] = None,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    fid = (payload.frame_id if (payload and payload.frame_id is not None) else get_active_tether_frame_id()) or ""
    if fid:
        set_active_tether_frame_id(fid)
    fr = get_db_frame(fid) if fid else None
    default_limit = (fr.get("slot_count") or len(fr.get("slots", [])) or 6) if fr else get_tether_photo_limit()
    limit = payload.photo_limit if (payload and payload.photo_limit is not None) else default_limit
    set_tether_photo_limit(limit)

    label = payload.label if payload else ""
    created = create_tether_session(label=label, photo_limit=limit, frame_id=fid)
    (HOT_FOLDER_DIR / created["id"]).mkdir(parents=True, exist_ok=True)
    _broadcast_event("tether_updated")
    _broadcast_event("sessions_updated")
    return _build_tether_admin_snapshot(request)


@app.post("/api/admin/tether/rotate-token")
async def api_admin_rotate_tether_token(
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    rotate_tether_token()
    return _build_tether_admin_snapshot(request)


@app.get("/api/tether/status")
async def api_tether_watcher_status(
    caller: Dict[str, Any] = Depends(require_tether_or_admin),
):
    """Polled by laptop watcher.py to check camera_tether_mode & active_session_id."""
    global _watcher_last_heartbeat
    _watcher_last_heartbeat = time.monotonic()

    enabled = get_camera_tether_mode()
    active_sid = get_active_tether_session_id()
    meta = get_tether_session(active_sid) if active_sid else None
    photos = _get_tether_session_photos(active_sid) if meta else []
    vf = (meta or {}).get("video_filename") or ""
    return {
        "ok": True,
        "camera_tether_mode": enabled,
        "active_session_id": active_sid if meta else "",
        "photo_limit": (meta or {}).get("photo_limit") or get_tether_photo_limit(),
        "current_photo_count": len(photos),
        "has_video": bool(vf and (EXPORTS_DIR / vf).exists()),
    }


def _upload_tether_asset_to_drive_bg(
    tether_session_id: str,
    label: str,
    file_type: str,
    file_bytes: bytes,
    ext: str,
    mime_type: str,
    asset_kind: str = "original",
) -> None:
    """Background task: upload DSLR original photo, composed image, or FFmpeg MP4 video to Google Drive."""
    try:
        meta = get_tether_session(tether_session_id)
        existing_fid = (meta.get("drive_folder_id") if meta else "") or ""
        res = upload_single_file_to_drive(
            session_code=tether_session_id[-10:],
            group_name=label or tether_session_id,
            file_type=file_type,
            file_bytes=file_bytes,
            ext=ext,
            mime_type=mime_type,
            existing_folder_id=existing_fid,
        )
        if res and res.get("file_id"):
            set_tether_session_drive(
                tether_session_id,
                drive_folder_id=res.get("folder_id"),
                drive_folder_url=res.get("folder_url"),
                drive_video_file_id=res["file_id"] if asset_kind == "video" else None,
                drive_composed_file_id=res["file_id"] if asset_kind == "composed" else None,
            )
            _broadcast_event("tether_updated", {"session_id": tether_session_id})
    except Exception as exc:
        import logging
        logging.getLogger("photobooth.google_drive").warning(
            "Background tether Drive upload failed (%s/%s): %s", tether_session_id, file_type, exc
        )


def _upload_booth_original_to_drive_bg(
    session_token: str,
    local_filename: str,
    shot_index: int,
    file_bytes: bytes,
    ext: str = "jpg",
    mime_type: str = "image/jpeg",
) -> None:
    """Background task: upload each captured/uploaded original shot immediately to Google Drive."""
    try:
        bs = get_booth_session(session_token)
        if not bs:
            return
        group_name = f"{bs.get('customer_class') or ''} {bs.get('customer_name') or ''}".strip() or "Khach"
        res = upload_single_file_to_drive(
            session_code=session_token,
            group_name=group_name,
            file_type=f"raw_{shot_index}",
            file_bytes=file_bytes,
            ext=ext,
            mime_type=mime_type,
            customer_class=bs.get("customer_class") or "",
            existing_folder_id=bs.get("drive_folder_id") or "",
        )
        if res and res.get("file_id"):
            set_booth_session_drive(
                session_token=session_token,
                drive_folder_id=res.get("folder_id"),
                drive_folder_url=res.get("folder_url"),
                append_original_files=[{
                    "local_filename": local_filename,
                    "file_name": res["filename"],
                    "drive_filename": res["filename"],
                    "file_id": res["file_id"],
                    "view_url": res["view_url"],
                }],
            )
    except Exception as exc:
        import logging
        logging.getLogger("photobooth.google_drive").warning(
            "Background original photo Drive upload failed (%s/%s): %s", session_token, local_filename, exc
        )


@app.post("/api/tether/upload-photo")
async def api_tether_upload_photo(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    session_token: Optional[str] = Form(None),
    caller: Dict[str, Any] = Depends(require_tether_or_admin),
):
    """Receive DSLR JPG/JPEG shot automatically from Windows watcher.py into active_session_id."""
    global _watcher_last_heartbeat
    _watcher_last_heartbeat = time.monotonic()

    if not get_camera_tether_mode():
        raise HTTPException(status_code=409, detail="Chế độ chụp máy ảnh (Tether Mode) đang TẮT trên /admin.")

    target_sid = (session_id or get_active_tether_session_id() or "").strip()
    bs = _assert_booth_session_capture_open(session_token=session_token, folder_id=target_sid)
    if bs and not target_sid:
        target_sid = bs["photo_folder_id"]

    meta = get_tether_session(target_sid) if target_sid else None
    if not meta and not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt chụp máy ảnh (active_session_id) hợp lệ.")

    raw = await _read_upload_limited(file, MAX_TETHER_PHOTO_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="File ảnh trống")

    session_dir = (HOT_FOLDER_DIR / target_sid).resolve()
    if session_dir.parent != HOT_FOLDER_DIR.resolve():
        raise HTTPException(status_code=400, detail="Tên phiên không hợp lệ")
    session_dir.mkdir(parents=True, exist_ok=True)

    try:
        with Image.open(BytesIO(raw)) as img:
            if (img.format or "").upper() not in ALLOWED_PHOTO_FORMATS:
                raise HTTPException(status_code=400, detail="Chỉ chấp nhận ảnh JPG/PNG/WEBP hợp lệ")
            if img.width > 8000 or img.height > 8000:
                raise HTTPException(status_code=400, detail="Độ phân giải ảnh vượt giới hạn cho phép")
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
            existing_count = len(_get_tether_session_photos(target_sid))
            fname = f"DSLR_{existing_count + 1:02d}_{uuid.uuid4().hex[:6]}.jpg"
            img.save(session_dir / fname, "JPEG", quality=93, optimize=True)
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(status_code=400, detail="Ảnh vượt quá giới hạn pixel an toàn")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể xử lý ảnh DSLR: {exc}")

    total_now = len(_get_tether_session_photos(target_sid))
    saved_photo_path = session_dir / fname
    if saved_photo_path.exists():
        saved_bytes = saved_photo_path.read_bytes()
        if meta:
            background_tasks.add_task(
                _upload_tether_asset_to_drive_bg,
                target_sid,
                meta.get("label") or target_sid,
                f"raw_{total_now}",
                saved_bytes,
                "jpg",
                "image/jpeg",
                "original",
            )
        if bs:
            background_tasks.add_task(
                _upload_booth_original_to_drive_bg,
                bs["session_token"],
                fname,
                total_now,
                saved_bytes,
                "jpg",
                "image/jpeg",
            )
    if bs:
        mark_booth_session_capturing(bs["session_token"], target_sid)

    # Auto-compose framed photobooth print once enough DSLR shots arrive for the selected tether frame
    composed_url = _resolve_tether_composed_url(meta) if meta else None
    chosen_fid = (meta.get("frame_id") if meta else "") or get_active_tether_frame_id()
    if meta and chosen_fid:
        fr = get_db_frame(chosen_fid)
        needed = len(fr.get("slots", [])) if fr else 0
        if fr and needed > 0 and total_now >= needed and not composed_url:
            all_p = _get_tether_session_photos(target_sid)
            p_paths = [resolve_photo_path(target_sid, item["filename"]) for item in all_p[:needed]]
            p_paths = [p for p in p_paths if p is not None]
            if len(p_paths) >= needed:
                try:
                    _, out_path = compose_photobooth_image(
                        photo_paths=p_paths,
                        frame=fr,
                        photo_filter="original",
                        target_width=int(fr.get("width") or 1200),
                        target_height=int(fr.get("height") or 1800),
                        dpi=300,
                        export_id=f"tether_{target_sid}",
                    )
                    final_composed_url = f"/exports/{out_path.name}"
                    try:
                        cloud_comp = upload_export_image_to_cloudinary(out_path.read_bytes(), f"tether_{target_sid}")
                        if cloud_comp and cloud_comp.get("secure_url"):
                            final_composed_url = cloud_comp["secure_url"]
                    except Exception:
                        pass
                    set_tether_session_composed(
                        target_sid,
                        composed_filename=out_path.name,
                        composed_url=final_composed_url,
                    )
                    composed_url = final_composed_url
                    background_tasks.add_task(
                        _upload_tether_asset_to_drive_bg,
                        target_sid,
                        meta.get("label") or target_sid,
                        "final",
                        out_path.read_bytes(),
                        out_path.suffix.lstrip(".") or "png",
                        "image/png" if out_path.suffix.lower() == ".png" else "image/jpeg",
                        "composed",
                    )
                except Exception:
                    pass

    _broadcast_event("sessions_updated", {"session_id": target_sid})
    background_tasks.add_task(
        _upload_tether_asset_to_drive_bg,
        target_sid,
        meta.get("label") or target_sid,
        "video",
        raw,
        "mp4",
        "video/mp4",
        "video",
    )
    _broadcast_event("tether_updated", {"session_id": target_sid})
    return {
        "ok": True,
        "session_id": target_sid,
        "filename": fname,
        "current_photo_count": total_now,
        "photo_limit": (meta["photo_limit"] if meta else get_tether_photo_limit()),
        "composed_url": composed_url,
    }


@app.post("/api/tether/upload-video")
async def api_tether_upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    caller: Dict[str, Any] = Depends(require_tether_or_admin),
):
    """
    Receive auto-generated 3-loop H.264 MP4 video from Windows watcher.py.
    Uploads to Cloudinary (resource_type='video') when configured, else stores locally in exports/.
    """
    global _watcher_last_heartbeat
    _watcher_last_heartbeat = time.monotonic()

    target_sid = (session_id or get_active_tether_session_id() or "").strip()
    meta = get_tether_session(target_sid)
    if not meta:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt chụp máy ảnh hợp lệ.")

    raw = await _read_upload_limited(file, MAX_TETHER_VIDEO_BYTES)
    if len(raw) < 16 or b"ftyp" not in raw[:32]:
        raise HTTPException(status_code=400, detail="File video không đúng định dạng MP4 hợp lệ.")

    # Upload to Cloudinary permanently when configured
    cloud_vid = None
    try:
        cloud_vid = upload_video_mp4_to_cloudinary(raw, target_sid)
    except Exception:
        cloud_vid = None

    if cloud_vid and cloud_vid.get("secure_url"):
        set_tether_session_video(
            target_sid,
            video_filename="",
            video_url=cloud_vid["secure_url"],
            video_public_id=cloud_vid.get("public_id", ""),
        )
        final_video_url = cloud_vid["secure_url"]
    else:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        video_fname = f"tether_video_{target_sid}.mp4"
        dest = (EXPORTS_DIR / video_fname).resolve()
        if dest.parent != EXPORTS_DIR.resolve():
            raise HTTPException(status_code=400, detail="Tên file video không hợp lệ")
        dest.write_bytes(raw)
        set_tether_session_video(target_sid, video_filename=video_fname, video_url="")
        final_video_url = f"/api/tether/album/{quote(target_sid)}/video"

    background_tasks.add_task(
        _upload_tether_asset_to_drive_bg,
        target_sid,
        meta.get("label") or target_sid,
        "video",
        raw,
        "mp4",
        "video/mp4",
        "video",
    )
    _broadcast_event("tether_updated", {"session_id": target_sid})
    return {
        "ok": True,
        "session_id": target_sid,
        "video_url": final_video_url,
    }


# ---------- Public QR Tether Album Downloads (Only for DB-registered Tether Sessions) ----------

@app.get("/api/tether/album/{session_id}")
async def api_public_tether_album(session_id: str):
    meta = get_tether_session(session_id)
    if meta:
        photos = _get_tether_session_photos(session_id)
        video_url = _resolve_tether_video_url(meta)
        composed_url = _resolve_tether_composed_url(meta)
        return {
            "ok": True,
            "session_id": meta["id"],
            "label": meta["label"],
            "photo_limit": meta["photo_limit"],
            "created_at": meta["created_at"],
            "composed_url": composed_url,
            "photos": [
                {
                    "filename": p["filename"],
                    "url": p["url"],
                }
                for p in photos
            ],
            "video_url": video_url,
        }

    # Fallback: allow /album/{export_id} to also display a finished online/studio composite export
    exp = _resolve_export_record(session_id)
    if exp:
        return {
            "ok": True,
            "session_id": exp["id"],
            "label": exp.get("frame_name") or "Ảnh Photobooth Studio",
            "photo_limit": 1,
            "created_at": exp.get("created_at", ""),
            "composed_url": _resolve_export_image_url(exp),
            "photos": [],
            "video_url": _resolve_export_mp4_url(exp),
        }

    raise HTTPException(status_code=404, detail="Không tìm thấy lượt chụp máy ảnh này.")


@app.get("/api/tether/album/{session_id}/photo/{filename}")
async def api_public_tether_photo(session_id: str, filename: str):
    if not get_tether_session(session_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt chụp")
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    return FileResponse(path, media_type="image/jpeg", filename=path.name)


@app.get("/api/tether/album/{session_id}/video")
async def api_public_tether_video(session_id: str):
    meta = get_tether_session(session_id)
    if not meta or not meta.get("video_filename"):
        raise HTTPException(status_code=404, detail="Video lượt chụp chưa sẵn sàng.")
    vpath = (EXPORTS_DIR / meta["video_filename"]).resolve()
    if vpath.parent != EXPORTS_DIR.resolve() or not vpath.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file video.")
    return FileResponse(
        vpath,
        media_type="video/mp4",
        filename=f"Photobooth_DSLR_{session_id}.mp4",
        headers={"Content-Disposition": f'inline; filename="Photobooth_DSLR_{session_id}.mp4"'},
    )


# ---------- Admin Sessions & Photo Serving (Protected RBAC for /admin) ----------

@app.get("/api/sessions")
async def api_list_sessions(admin: Dict[str, Any] = Depends(require_admin_user)):
    return {"sessions": scan_sessions(), "hot_folder": str(HOT_FOLDER_DIR)}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(
    session_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    if session_id == ROOT_SESSION_ID:
        removed = 0
        for p in HOT_FOLDER_DIR.iterdir():
            if p.is_file():
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        _broadcast_event("sessions_updated")
        return {"ok": True, "removed": removed}

    safe_id = Path(session_id).name
    if safe_id != session_id or safe_id.startswith("."):
        raise HTTPException(status_code=400, detail="Tên phiên không hợp lệ")
    target = (HOT_FOLDER_DIR / safe_id).resolve()
    if target.parent != HOT_FOLDER_DIR.resolve() or not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp")
    shutil.rmtree(target, ignore_errors=True)
    remove_session_owner(safe_id)
    _broadcast_event("sessions_updated")
    return {"ok": True}


# ---------- Session Ownership / IDOR Enforcement Helpers ----------

def _can_read_session(
    session_id: str,
    user: Optional[Dict[str, Any]],
    admin: Optional[Dict[str, Any]],
) -> bool:
    """
    IDOR guard for reading/exporting a session:
    - Admin can access all sessions.
    - A logged-in student can access:
      (a) sessions explicitly owned by their user['id'], OR
      (b) shared studio/mock sessions (no registered private owner).
    - A student can NEVER read another student's private Upload/Camera session.
    """
    if admin:
        return True
    if not user:
        return False
    owner_id = get_session_owner(session_id)
    if owner_id is None:
        return True
    return owner_id == str(user.get("id", ""))


def _can_mutate_session(session_id: str, user: Dict[str, Any]) -> bool:
    """Only the exact owner of a private session (or an active Admin-created BoothSession) may mutate it."""
    owner_id = get_session_owner(session_id)
    if owner_id and owner_id == str(user.get("id", "")):
        return True
    bs = get_booth_session_by_folder(session_id)
    if bs and (not bs.get("user_id") or bs.get("user_id") == str(user.get("id", ""))):
        return True
    return False


def _can_access_booth_session(
    bs: Dict[str, Any],
    user: Optional[Dict[str, Any]],
    admin: Optional[Dict[str, Any]],
) -> bool:
    if admin:
        return True
    if not user:
        return False
    owner_uid = (bs.get("user_id") or "").strip()
    if not owner_uid:
        return True
    return owner_uid == str(user.get("id", ""))


def _assert_booth_session_capture_open(
    session_token: Optional[str] = None,
    folder_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Enforce two strict BoothSession intake guards:
    1. Hard-lock once session enters `capture_ended` or `completed` (409 Conflict).
    2. Anti-bypass when Paid Mode is ON: reject photo capture/upload if BoothSession is not yet paid (402 Payment Required).
    """
    bs = None
    if session_token:
        bs = get_booth_session(session_token)
    if not bs and folder_id:
        bs = get_booth_session_by_folder(folder_id)
    if bs and bs.get("status") in ("capture_ended", "completed"):
        raise HTTPException(
            status_code=409,
            detail="Phiên chụp đã kết thúc (đang chọn khung hoặc đã hoàn tất), không thể nhận thêm ảnh mới.",
        )
    if bs and get_pricing_enabled() and bs.get("status") in ("created", "package_selected"):
        raise HTTPException(
            status_code=402,
            detail="Vui lòng chọn gói chụp và hoàn tất thanh toán VietQR trước khi chụp hoặc tải ảnh!",
        )
    return bs


async def _read_upload_limited(upload: UploadFile, max_bytes: int) -> bytes:
    """Read UploadFile in bounded chunks to prevent OOM from oversized uploads."""
    chunks: List[bytes] = []
    total = 0
    chunk_size = 256 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            mb = max(1, max_bytes // (1024 * 1024))
            raise HTTPException(
                status_code=413,
                detail=f"File tải lên vượt quá giới hạn tối đa ({mb}MB).",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@app.get("/api/photo/{session_id}/{filename}")
async def api_get_photo(session_id: str, filename: str, request: Request):
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem ảnh.")
    if not _can_read_session(session_id, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập ảnh của phiên chụp này.")
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/thumb/{session_id}/{filename}")
async def api_get_thumb(session_id: str, filename: str, request: Request):
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem ảnh.")
    if not _can_read_session(session_id, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập ảnh của phiên chụp này.")
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    thumb = get_or_create_thumbnail(path, max_size=480)
    return FileResponse(thumb, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# ---------- Mock Camera (Admin) ----------

class MockShootPayload(BaseModel):
    photo_count: int = 6


@app.post("/api/mock-shoot")
async def api_mock_shoot(
    payload: Optional[MockShootPayload] = None,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    count = payload.photo_count if payload else 6
    result = generate_mock_session(photo_count=count)
    _broadcast_event("sessions_updated", {"session_id": result["session_id"]})
    return {"ok": True, **result}


# ---------- User-Authenticated Photo Intake (Requires Google Login -> 401) ----------

def _make_safe_session_dir(prefix: str, existing_session_id: Optional[str] = None) -> Path:
    HOT_FOLDER_DIR.mkdir(parents=True, exist_ok=True)
    if existing_session_id:
        safe_id = Path(existing_session_id).name
        if safe_id == existing_session_id and not safe_id.startswith("."):
            candidate = (HOT_FOLDER_DIR / safe_id).resolve()
            if candidate.parent == HOT_FOLDER_DIR.resolve() and candidate.exists() and candidate.is_dir():
                return candidate

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_name = f"{prefix}_{ts}"
    session_dir = HOT_FOLDER_DIR / session_name
    suffix = 1
    while session_dir.exists():
        session_name = f"{prefix}_{ts}_{suffix}"
        session_dir = HOT_FOLDER_DIR / session_name
        suffix += 1
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir


@app.get("/api/user/sessions")
def api_user_sessions(user: Dict[str, Any] = Depends(require_google_user)):
    all_sessions = scan_sessions()
    visible = [s for s in all_sessions if _can_read_session(s["id"], user, None)]
    return {"sessions": visible, "user": user}


@app.post("/api/upload-photos")
async def api_upload_photos(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    session_id: Optional[str] = Form(None),
    session_token: Optional[str] = Form(None),
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Upload multiple JPG/PNG/WEBP photos from phone or computer (requires login & ownership)."""
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 ảnh để tải lên")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="Tối đa 20 ảnh mỗi lượt tải lên")

    bs = _assert_booth_session_capture_open(session_token=session_token, folder_id=session_id)
    # STRICT TOKEN ISOLATION: When a BoothSession token is active, ALWAYS write into THAT token's isolated `Booth_{token}` folder
    # (never let a stale frontend `session_id` from a previous customer hijack this session's folder!).
    effective_sid = (bs["photo_folder_id"] if (bs and bs.get("photo_folder_id")) else None) or session_id

    if effective_sid and not _can_mutate_session(effective_sid, user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thêm ảnh vào phiên chụp này.")

    if bs and effective_sid == bs["photo_folder_id"]:
        session_dir = (HOT_FOLDER_DIR / Path(effective_sid).name).resolve()
        if session_dir.parent != HOT_FOLDER_DIR.resolve():
            raise HTTPException(status_code=400, detail="Tên phiên không hợp lệ")
        session_dir.mkdir(parents=True, exist_ok=True)
    else:
        session_dir = _make_safe_session_dir("Upload", effective_sid)
    register_session_owner(session_dir.name, user["id"])
    saved_items: List[Dict[str, str]] = []

    for up in files:
        try:
            raw = await _read_upload_limited(up, MAX_USER_PHOTO_BYTES)
        except HTTPException:
            continue
        if not raw:
            continue
        try:
            with Image.open(BytesIO(raw)) as img:
                if (img.format or "").upper() not in ALLOWED_PHOTO_FORMATS:
                    continue
                if img.width > MAX_USER_PHOTO_DIMENSION or img.height > MAX_USER_PHOTO_DIMENSION:
                    continue
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                fname = f"UP_{uuid.uuid4().hex[:8]}.jpg"
                img.save(session_dir / fname, "JPEG", quality=92, optimize=True)
                saved_items.append({
                    "filename": fname,
                    "url": f"/api/photo/{quote(session_dir.name)}/{quote(fname)}",
                    "thumb_url": f"/api/thumb/{quote(session_dir.name)}/{quote(fname)}",
                })
        except (Image.DecompressionBombError, Exception):
            continue

    if not saved_items:
        if not list(session_dir.iterdir()):
            shutil.rmtree(session_dir, ignore_errors=True)
            remove_session_owner(session_dir.name)
        raise HTTPException(status_code=400, detail="Không có file ảnh hợp lệ nào (hãy chọn JPG, PNG hoặc WEBP tối đa 15MB)")

    if bs:
        mark_booth_session_capturing(bs["session_token"], session_dir.name)
        existing_cnt = len(_list_folder_photos_for_booth(session_dir.name))
        start_idx = max(1, existing_cnt - len(saved_items) + 1)
        for offset, item in enumerate(saved_items):
            p = session_dir / item["filename"]
            if p.exists():
                background_tasks.add_task(
                    _upload_booth_original_to_drive_bg,
                    bs["session_token"],
                    item["filename"],
                    start_idx + offset,
                    p.read_bytes(),
                    "jpg",
                    "image/jpeg",
                )
    _broadcast_event("sessions_updated", {"session_id": session_dir.name})
    return {
        "ok": True,
        "session_id": session_dir.name,
        "photo_count": len(saved_items),
        "files": [item["filename"] for item in saved_items],
        "photos": saved_items,
    }


def _save_camera_capture_sync(raw: bytes, session_dir: Path) -> str:
    with Image.open(BytesIO(raw)) as img:
        if (img.format or "").upper() not in ALLOWED_PHOTO_FORMATS:
            raise HTTPException(status_code=400, detail="Định dạng ảnh chụp không hợp lệ")
        if img.width > MAX_USER_PHOTO_DIMENSION or img.height > MAX_USER_PHOTO_DIMENSION:
            raise HTTPException(
                status_code=400,
                detail=f"Kích thước ảnh vượt quá giới hạn tối đa ({MAX_USER_PHOTO_DIMENSION}×{MAX_USER_PHOTO_DIMENSION}px)",
            )
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        fname = f"CAM_{uuid.uuid4().hex[:8]}.jpg"
        img.save(session_dir / fname, "JPEG", quality=93, optimize=True)
        return fname


@app.post("/api/camera-capture")
async def api_camera_capture(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    session_token: Optional[str] = Form(None),
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Save a single live webcam/selfie capture into the student's own active camera session."""
    bs = _assert_booth_session_capture_open(session_token=session_token, folder_id=session_id)
    # STRICT TOKEN ISOLATION: When a BoothSession token is active, ALWAYS write into THAT token's isolated `Booth_{token}` folder
    # (never let a stale frontend `session_id` from a previous customer hijack this session's folder!).
    effective_sid = (bs["photo_folder_id"] if (bs and bs.get("photo_folder_id")) else None) or session_id

    if effective_sid and not _can_mutate_session(effective_sid, user):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thêm ảnh vào phiên chụp này.")

    raw = await _read_upload_limited(file, MAX_USER_PHOTO_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="Ảnh chụp không hợp lệ")

    if bs and effective_sid == bs["photo_folder_id"]:
        session_dir = (HOT_FOLDER_DIR / Path(effective_sid).name).resolve()
        if session_dir.parent != HOT_FOLDER_DIR.resolve():
            raise HTTPException(status_code=400, detail="Tên phiên không hợp lệ")
        session_dir.mkdir(parents=True, exist_ok=True)
    else:
        session_dir = _make_safe_session_dir("Camera", effective_sid)
    register_session_owner(session_dir.name, user["id"])
    try:
        fname = await asyncio.to_thread(_save_camera_capture_sync, raw, session_dir)
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(status_code=400, detail="Ảnh có độ phân giải quá lớn, không được phép xử lý.")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể xử lý ảnh chụp: {exc}")

    if bs:
        mark_booth_session_capturing(bs["session_token"], session_dir.name)
        shot_num = max(1, len(_list_folder_photos_for_booth(session_dir.name)))
        saved_p = session_dir / fname
        if saved_p.exists():
            background_tasks.add_task(
                _upload_booth_original_to_drive_bg,
                bs["session_token"],
                fname,
                shot_num,
                saved_p.read_bytes(),
                "jpg",
                "image/jpeg",
            )
    _broadcast_event("sessions_updated", {"session_id": session_dir.name})
    return {
        "ok": True,
        "session_id": session_dir.name,
        "photo": {
            "filename": fname,
            "url": f"/api/photo/{quote(session_dir.name)}/{quote(fname)}",
            "thumb_url": f"/api/thumb/{quote(session_dir.name)}/{quote(fname)}",
        },
    }


@app.delete("/api/user/photo/{session_id}/{filename}")
async def api_user_delete_photo(
    session_id: str,
    filename: str,
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Allow logged-in student to delete a shot ONLY from their own session (IDOR protected)."""
    if not _can_mutate_session(session_id, user):
        raise HTTPException(
            status_code=403,
            detail="Bạn chỉ có thể xóa ảnh trong phiên chụp của chính mình.",
        )
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    try:
        path.unlink()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Không thể xóa ảnh: {exc}")
    _broadcast_event("sessions_updated")
    return {"ok": True}


# ---------- Persistent Frames CRUD (PostgreSQL/SQLite + Cloudinary, Admin RBAC Protected) ----------

async def _upload_frame_asset(upload: UploadFile, remove_green: bool = True) -> Dict[str, Any]:
    content = await _read_upload_limited(upload, MAX_FRAME_UPLOAD_BYTES)
    try:
        # Run CPU-intensive resize + chroma-key + Cloudinary upload off the asyncio event loop
        return await asyncio.to_thread(upload_frame_png, content, bool(remove_green))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể tải khung ảnh lên hệ thống lưu trữ: {exc}")


def _parse_slots_json(slots_str: Optional[str], fallback_slots: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    raw = (slots_str or "").strip()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list) and len(data) > 0:
                return data
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Cấu hình ô ảnh không hợp lệ: {exc}")
    if fallback_slots:
        return fallback_slots
    raise HTTPException(status_code=400, detail="Cấu hình ô ảnh không hợp lệ: Cần ít nhất 1 ô ảnh trên khung")


def _canonical_print_dimensions(raw_w: int, raw_h: int) -> tuple[int, int, str]:
    fmt = infer_frame_format_type(raw_w, raw_h)
    if fmt == "strip_2x6":
        return 600, 1800, "strip_2x6"
    return 1200, 1800, "sheet_4x6"


@app.post("/api/frames/preview-process")
async def api_preview_process_frame(
    file: UploadFile = File(...),
    remove_green: bool = Form(True),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """
    Admin-only instant preview processor:
    Validates uploaded frame (PNG/JPG/WEBP), optionally runs Auto Chroma Key (#00FF00 -> transparent),
    auto-detects photo window slots & real print format (600x1800 strip_2x6 vs 1200x1800 sheet_4x6),
    and returns a transparent PNG data URI for immediate checkerboard preview.
    """
    content = await _read_upload_limited(file, MAX_FRAME_UPLOAD_BYTES)
    try:
        processed = await asyncio.to_thread(process_uploaded_frame_image, content, bool(remove_green))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể xử lý xem trước khung ảnh: {exc}")

    canon_w, canon_h, fmt_type = _canonical_print_dimensions(processed["width"], processed["height"])
    b64 = base64.b64encode(processed["png_bytes"]).decode("ascii")
    return {
        "ok": True,
        "preview_data_url": f"data:image/png;base64,{b64}",
        "width": canon_w,
        "height": canon_h,
        "raw_width": processed["width"],
        "raw_height": processed["height"],
        "format_type": fmt_type,
        "chroma_applied": processed["chroma_applied"],
        "detected_slots": processed["detected_slots"],
    }


# ---------- Short RAM Cache for Frames List (Invalidated Immediately on Admin Mutate) ----------

_FRAMES_CACHE_LOCK = threading.Lock()
_FRAMES_CACHE_TTL_SEC = 60.0
_frames_cache_items: Optional[List[Dict[str, Any]]] = None
_frames_cache_ts: float = 0.0


def _invalidate_frames_cache(frame_id: Optional[str] = None) -> None:
    global _frames_cache_items, _frames_cache_ts
    with _FRAMES_CACHE_LOCK:
        _frames_cache_items = None
        _frames_cache_ts = 0.0
    try:
        invalidate_frame_overlay_cache(frame_id)
    except Exception:
        pass


def _get_cached_frames(category: Optional[str] = None) -> List[Dict[str, Any]]:
    global _frames_cache_items, _frames_cache_ts
    now_m = time.monotonic()
    with _FRAMES_CACHE_LOCK:
        if _frames_cache_items is not None and (now_m - _frames_cache_ts) < _FRAMES_CACHE_TTL_SEC:
            all_frames = _frames_cache_items
        else:
            all_frames = None
    if all_frames is None:
        fresh = list_db_frames(category=None)
        with _FRAMES_CACHE_LOCK:
            _frames_cache_items = fresh
            _frames_cache_ts = time.monotonic()
            all_frames = fresh
    cat_filter = (category or "").strip().lower()
    if cat_filter and cat_filter != "all":
        return [f for f in all_frames if (f.get("category") or "daily") == cat_filter]
    return all_frames


@app.get("/api/frames")
def api_list_frames(category: Optional[str] = None):
    pricing_on = get_pricing_enabled()
    frames = []
    for f in _get_cached_frames(category=category):
        item = dict(f)
        orig_price = max(0, int(item.get("price") or 0))
        item["price"] = orig_price
        item["effective_price"] = orig_price if pricing_on else 0
        frames.append(item)
    return JSONResponse(
        {
            "frames": frames,
            "categories": FRAME_CATEGORIES,
            "pricing_enabled": pricing_on,
            "free_watermark_enabled": get_free_watermark_enabled(),
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/api/frames")
async def api_create_frame(
    name: str = Form(...),
    slots: Optional[str] = Form(None),
    bg_color: str = Form("#ffffff"),
    category: str = Form("daily"),
    price: int = Form(0),
    is_premium: Optional[bool] = Form(None),
    includes_video: bool = Form(False),
    remove_green: bool = Form(True),
    file: UploadFile = File(...),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    uploaded = await _upload_frame_asset(file, remove_green=bool(remove_green))
    try:
        parsed_slots = _parse_slots_json(slots, fallback_slots=uploaded.get("detected_slots"))
        canon_w, canon_h, fmt_type = _canonical_print_dimensions(uploaded.get("width", 1200), uploaded.get("height", 1800))
        record = create_db_frame(
            name=name,
            image_url=uploaded["image_url"],
            cloudinary_public_id=uploaded["cloudinary_public_id"],
            filename=uploaded["filename"],
            slots=parsed_slots,
            bg_color=bg_color,
            width=canon_w,
            height=canon_h,
            price=max(0, int(price)),
            is_premium=is_premium,
            includes_video=bool(includes_video),
            category=category,
            format_type=fmt_type,
        )
    except Exception as exc:
        # Roll back uploaded Cloudinary/local asset if slot validation or PostgreSQL save fails (zero orphan files!)
        try:
            delete_frame_asset(
                cloudinary_public_id=uploaded.get("cloudinary_public_id"),
                filename=uploaded.get("filename"),
                is_default=False,
            )
        except Exception as cleanup_exc:
            logging.getLogger("photobooth.cloudinary").warning("Rollback frame asset cleanup failed: %s", cleanup_exc)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail=f"Không thể lưu khung vào cơ sở dữ liệu: {exc}")
    _invalidate_frames_cache(record.get("id") if record else None)
    _broadcast_event("frames_updated")
    return {
        "ok": True,
        "frame": record,
        "chroma_applied": uploaded.get("chroma_applied", False),
        "detected_slots": uploaded.get("detected_slots", []),
    }


async def _handle_update_frame(
    frame_id: str,
    name: str,
    slots: Optional[str],
    bg_color: str,
    file: Optional[UploadFile],
    price: Optional[int] = None,
    is_premium: Optional[bool] = None,
    includes_video: Optional[bool] = None,
    remove_green: bool = True,
    category: Optional[str] = None,
):
    existing = get_db_frame(frame_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")

    new_url = None
    new_pub_id = None
    new_filename = None
    new_width = None
    new_height = None
    new_fmt = None
    chroma_applied = False
    detected_slots: List[Dict[str, Any]] = []
    uploaded_new_asset = False
    if file is not None and file.filename:
        uploaded = await _upload_frame_asset(file, remove_green=bool(remove_green))
        uploaded_new_asset = True
        new_url = uploaded["image_url"]
        new_pub_id = uploaded["cloudinary_public_id"]
        new_filename = uploaded["filename"]
        new_width, new_height, new_fmt = _canonical_print_dimensions(
            uploaded.get("width", 1200), uploaded.get("height", 1800)
        )
        chroma_applied = bool(uploaded.get("chroma_applied", False))
        detected_slots = uploaded.get("detected_slots", [])

    try:
        parsed_slots = _parse_slots_json(slots, fallback_slots=detected_slots or existing.get("slots"))
        updated = update_db_frame(
            frame_id=frame_id,
            name=name,
            slots=parsed_slots,
            bg_color=bg_color,
            image_url=new_url,
            cloudinary_public_id=new_pub_id,
            filename=new_filename,
            width=new_width,
            height=new_height,
            price=price,
            is_premium=is_premium,
            includes_video=includes_video,
            category=category,
            format_type=new_fmt,
        )
    except Exception as exc:
        # Roll back newly uploaded Cloudinary/local asset if PostgreSQL update fails (zero orphan files!)
        if uploaded_new_asset:
            try:
                delete_frame_asset(
                    cloudinary_public_id=new_pub_id,
                    filename=new_filename,
                    is_default=False,
                )
            except Exception as cleanup_exc:
                logging.getLogger("photobooth.cloudinary").warning("Rollback updated frame asset failed: %s", cleanup_exc)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail=f"Không thể cập nhật khung trong cơ sở dữ liệu: {exc}")

    # Only delete the old replaced asset AFTER PostgreSQL update succeeded!
    if uploaded_new_asset:
        try:
            delete_frame_asset(
                cloudinary_public_id=existing.get("cloudinary_public_id"),
                filename=existing.get("filename"),
                is_default=existing.get("is_default", False),
            )
        except Exception:
            pass
    _invalidate_frames_cache(frame_id)
    _broadcast_event("frames_updated")
    return {
        "ok": True,
        "frame": updated,
        "chroma_applied": chroma_applied,
        "detected_slots": detected_slots,
    }


class UpdateFrameCategoryPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str


@app.patch("/api/frames/{frame_id}/category")
async def api_quick_update_frame_category(
    frame_id: str,
    payload: UpdateFrameCategoryPayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    updated = update_db_frame(frame_id=frame_id, category=payload.category)
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")
    _invalidate_frames_cache(frame_id)
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": updated}


class UpdateFramePricePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    price: int


@app.patch("/api/frames/{frame_id}/price")
async def api_quick_update_frame_price(
    frame_id: str,
    payload: UpdateFramePricePayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin quick inline price edit — saves base price to DB without being overwritten when toggling Paid Mode."""
    updated = update_db_frame(frame_id=frame_id, price=max(0, int(payload.price or 0)))
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")
    pricing_on = get_pricing_enabled()
    updated["effective_price"] = max(0, int(updated.get("price") or 0)) if pricing_on else 0
    _invalidate_frames_cache(frame_id)
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": updated, "pricing_enabled": pricing_on}


@app.put("/api/frames/{frame_id}")
async def api_update_frame_put(
    frame_id: str,
    name: str = Form(...),
    slots: Optional[str] = Form(None),
    bg_color: str = Form("#ffffff"),
    category: Optional[str] = Form(None),
    price: Optional[int] = Form(None),
    is_premium: Optional[bool] = Form(None),
    includes_video: Optional[bool] = Form(None),
    remove_green: bool = Form(True),
    file: Optional[UploadFile] = File(None),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    return await _handle_update_frame(
        frame_id, name, slots, bg_color, file, price, is_premium, includes_video, remove_green=remove_green, category=category
    )


@app.patch("/api/frames/{frame_id}")
async def api_update_frame_patch(
    frame_id: str,
    name: str = Form(...),
    slots: Optional[str] = Form(None),
    bg_color: str = Form("#ffffff"),
    category: Optional[str] = Form(None),
    price: Optional[int] = Form(None),
    is_premium: Optional[bool] = Form(None),
    includes_video: Optional[bool] = Form(None),
    remove_green: bool = Form(True),
    file: Optional[UploadFile] = File(None),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    return await _handle_update_frame(
        frame_id, name, slots, bg_color, file, price, is_premium, includes_video, remove_green=remove_green, category=category
    )


@app.delete("/api/frames/{frame_id}")
async def api_delete_frame(
    frame_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    deleted = delete_db_frame(frame_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")
    delete_frame_asset(
        cloudinary_public_id=deleted.get("cloudinary_public_id"),
        filename=deleted.get("filename"),
        is_default=deleted.get("is_default", False),
    )
    _invalidate_frames_cache(frame_id)
    _broadcast_event("frames_updated")
    return {"ok": True}


# ---------- Shoot Packages & Print Packages CRUD (Real-time DB Pricing + Paid Mode Sync) ----------

class CreatePackagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    price: int = 15000
    shot_count: Optional[int] = None
    shots: Optional[int] = None
    countdown_per_shot_sec: int = 7
    shoot_duration_sec: int = 90
    description: str = ""
    is_active: bool = True
    sort_order: Optional[int] = None


class UpdatePackagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = None
    price: Optional[int] = None
    shot_count: Optional[int] = None
    shots: Optional[int] = None
    countdown_per_shot_sec: Optional[int] = None
    shoot_duration_sec: Optional[int] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class CreatePrintPackagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    copies: int = 1
    price: int = 10000
    description: str = ""
    is_active: bool = True
    sort_order: Optional[int] = None


class UpdatePrintPackagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = None
    copies: Optional[int] = None
    price: Optional[int] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


def _decorate_packages(raw_packages: List[Dict[str, Any]], pricing_on: bool) -> List[Dict[str, Any]]:
    out = []
    for p in raw_packages:
        item = dict(p)
        orig_price = max(0, int(item.get("price") or 0))
        item["price"] = orig_price
        item["effective_price"] = orig_price if pricing_on else 0
        out.append(item)
    return out


@app.get("/api/packages")
def api_list_packages(request: Request):
    """Public/customer endpoint: always returns fresh active (`is_active=True`) shoot packages + matching frame counts (no cache)."""
    from fastapi.responses import JSONResponse
    pricing_on = get_pricing_enabled()
    user = _get_session_user(request)
    raw = list_db_packages(include_inactive=False)
    unlocked_pkgs = list_user_unlocked_package_ids(user["id"]) if user else []
    slot_counts_map: Dict[int, int] = {}
    for fr in _get_cached_frames():
        sc = len(fr.get("slots") or []) or int(fr.get("slot_count") or 0)
        if sc > 0:
            slot_counts_map[sc] = slot_counts_map.get(sc, 0) + 1
    decorated = _decorate_packages(raw, pricing_on)
    for item in decorated:
        req = int(item.get("shot_count") or item.get("shots") or 0)
        item["required_slots"] = req
        item["matching_frame_count"] = slot_counts_map.get(req, 0)
    return JSONResponse(
        content={
            "ok": True,
            "packages": decorated,
            "pricing_enabled": pricing_on,
            "unlocked_package_ids": unlocked_pkgs,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/admin/packages")
def api_admin_list_packages(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin-only endpoint: returns ALL shoot packages (including inactive/hidden ones)."""
    pricing_on = get_pricing_enabled()
    raw = list_db_packages(include_inactive=True)
    return JSONResponse(
        {
            "ok": True,
            "packages": _decorate_packages(raw, pricing_on),
            "pricing_enabled": pricing_on,
            "paid_mode": pricing_on,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/packages")
async def api_admin_create_package(
    payload: CreatePackagePayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    sc = payload.shot_count if payload.shot_count is not None else (payload.shots if payload.shots is not None else 4)
    try:
        created = create_db_package(
            name=payload.name,
            price=payload.price,
            shot_count=sc,
            countdown_per_shot_sec=payload.countdown_per_shot_sec,
            shoot_duration_sec=payload.shoot_duration_sec,
            description=payload.description,
            is_active=payload.is_active,
            sort_order=payload.sort_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    pricing_on = get_pricing_enabled()
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "package": _decorate_packages([created], pricing_on)[0],
        "pricing_enabled": pricing_on,
    }


@app.put("/api/admin/packages/{package_id}")
async def api_admin_update_package(
    package_id: str,
    payload: UpdatePackagePayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    sc = payload.shot_count if payload.shot_count is not None else payload.shots
    updated = update_db_package(
        package_id=package_id,
        name=payload.name,
        price=payload.price,
        shot_count=sc,
        countdown_per_shot_sec=payload.countdown_per_shot_sec,
        shoot_duration_sec=payload.shoot_duration_sec,
        description=payload.description,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy gói chụp này.")
    pricing_on = get_pricing_enabled()
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "package": _decorate_packages([updated], pricing_on)[0],
        "pricing_enabled": pricing_on,
    }


@app.delete("/api/admin/packages/{package_id}")
async def api_admin_delete_package(
    package_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    deleted = delete_db_package(package_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy gói chụp này.")
    _broadcast_event("packages_updated")
    return {"ok": True, "deleted": deleted}


@app.post("/api/admin/packages/reset-defaults")
async def api_admin_reset_packages(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    reset_list = seed_default_packages(force_reset=True)
    pricing_on = get_pricing_enabled()
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "packages": _decorate_packages(reset_list, pricing_on),
        "pricing_enabled": pricing_on,
    }


# ---------- Print Packages CRUD (`print_packages` — Separated Hardcopy Printing) ----------

@app.get("/api/print-packages")
def api_list_print_packages():
    """Public endpoint for customer page & `/d/{token}`: always returns fresh active print packages from DB (no cache)."""
    from fastapi.responses import JSONResponse
    pricing_on = get_pricing_enabled()
    raw = list_db_print_packages(include_inactive=False)
    return JSONResponse(
        content={
            "ok": True,
            "print_packages": _decorate_packages(raw, pricing_on),
            "pricing_enabled": pricing_on,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/admin/print-packages")
async def api_admin_list_print_packages(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin-only endpoint: returns ALL print packages (including inactive/hidden ones)."""
    pricing_on = get_pricing_enabled()
    raw = list_db_print_packages(include_inactive=True)
    return {
        "ok": True,
        "print_packages": _decorate_packages(raw, pricing_on),
        "pricing_enabled": pricing_on,
    }


@app.post("/api/admin/print-packages")
async def api_admin_create_print_package(
    payload: CreatePrintPackagePayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    try:
        created = create_db_print_package(
            name=payload.name,
            copies=payload.copies,
            price=payload.price,
            description=payload.description,
            is_active=payload.is_active,
            sort_order=payload.sort_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    pricing_on = get_pricing_enabled()
    _broadcast_event("print_packages_updated")
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "print_package": _decorate_packages([created], pricing_on)[0],
        "pricing_enabled": pricing_on,
    }


@app.put("/api/admin/print-packages/{print_package_id}")
async def api_admin_update_print_package(
    print_package_id: str,
    payload: UpdatePrintPackagePayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    updated = update_db_print_package(
        print_package_id=print_package_id,
        name=payload.name,
        copies=payload.copies,
        price=payload.price,
        description=payload.description,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy gói in này.")
    pricing_on = get_pricing_enabled()
    _broadcast_event("print_packages_updated")
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "print_package": _decorate_packages([updated], pricing_on)[0],
        "pricing_enabled": pricing_on,
    }


@app.delete("/api/admin/print-packages/{print_package_id}")
async def api_admin_delete_print_package(
    print_package_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    deleted = delete_db_print_package(print_package_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy gói in này.")
    _broadcast_event("print_packages_updated")
    _broadcast_event("packages_updated")
    return {"ok": True, "deleted": deleted}


@app.post("/api/admin/print-packages/reset-defaults")
async def api_admin_reset_print_packages(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    reset_list = seed_default_print_packages(force_reset=True)
    pricing_on = get_pricing_enabled()
    _broadcast_event("print_packages_updated")
    _broadcast_event("packages_updated")
    return {
        "ok": True,
        "print_packages": _decorate_packages(reset_list, pricing_on),
        "pricing_enabled": pricing_on,
    }


# ---------- VietQR Orders & Payment Webhooks (PayOS / SePay) ----------

class CreateOrderPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frame_id: Optional[str] = None
    package_id: Optional[str] = None
    print_package_id: Optional[str] = None
    session_id: str = "online_session"


@app.post("/api/orders/create")
async def api_create_order(
    payload: CreateOrderPayload,
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    client_ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_and_record(
        bucket="order_create",
        key=client_ip,
        max_attempts=20,
        window_seconds=900,
        error_message="Quá nhiều yêu cầu tạo đơn thanh toán.",
    )

    pricing_on = get_pricing_enabled()
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)

    # Branch A: Shoot Package (+ optional Print Package) VietQR payment — ALWAYS queries latest DB price!
    if payload.package_id:
        pkg = get_db_package(payload.package_id)
        if not pkg or not pkg.get("is_active", True):
            raise HTTPException(status_code=404, detail="Không tìm thấy gói chụp hợp lệ.")

        print_pkg = None
        if payload.print_package_id:
            print_pkg = get_db_print_package(payload.print_package_id)
            if not print_pkg or not print_pkg.get("is_active", True):
                raise HTTPException(status_code=404, detail="Không tìm thấy gói in ảnh hợp lệ.")

        shoot_price = max(0, int(pkg.get("price") or 0))
        print_price = max(0, int(print_pkg.get("price") or 0)) if print_pkg else 0
        amount = (shoot_price + print_price) if pricing_on else 0
        if amount <= 0:
            return {
                "ok": True,
                "free": True,
                "unlocked": True,
                "package_id": pkg["id"],
                "print_package_id": print_pkg["id"] if print_pkg else "",
                "shoot_price": 0,
                "print_price": 0,
                "total_amount": 0,
            }

        paid_existing = None if print_pkg else has_paid_package_order(user["id"], pkg["id"], payload.session_id)
        if paid_existing:
            return {
                "ok": True,
                "already_paid": True,
                "unlocked": True,
                "package_id": pkg["id"],
                "order": paid_existing,
            }

        item_key = f"pkg:{pkg['id']}+{print_pkg['id']}" if print_pkg else f"pkg:{pkg['id']}"
        item_label = f"{pkg['name']} + {print_pkg['name']}" if print_pkg else pkg["name"]
        order = create_payment_order(
            user_id=user["id"],
            frame_id=item_key,
            package_id=pkg["id"],
            session_id=payload.session_id or "online_session",
            amount=amount,
        )
        qr_info = build_vietqr_payment_info(order["order_code"], order["amount"], base_url=base_url)
        return {
            "ok": True,
            "unlocked": False,
            "order": order,
            "payment": qr_info,
            "package_id": pkg["id"],
            "print_package_id": print_pkg["id"] if print_pkg else "",
            "shoot_price": shoot_price,
            "print_price": print_price,
            "total_amount": amount,
            "frame_name": item_label,
        }

    # Branch A2: Standalone Print Package VietQR order
    if payload.print_package_id:
        print_pkg = get_db_print_package(payload.print_package_id)
        if not print_pkg or not print_pkg.get("is_active", True):
            raise HTTPException(status_code=404, detail="Không tìm thấy gói in ảnh hợp lệ.")
        amount = max(0, int(print_pkg.get("price") or 0)) if pricing_on else 0
        if amount <= 0:
            return {"ok": True, "free": True, "unlocked": True, "print_package_id": print_pkg["id"], "total_amount": 0}
        order = create_payment_order(
            user_id=user["id"],
            frame_id=f"print:{print_pkg['id']}",
            package_id=print_pkg["id"],
            session_id=payload.session_id or "online_session",
            amount=amount,
            prefix="PR",
        )
        qr_info = build_vietqr_payment_info(order["order_code"], order["amount"], base_url=base_url)
        return {
            "ok": True,
            "unlocked": False,
            "order": order,
            "payment": qr_info,
            "print_package_id": print_pkg["id"],
            "print_price": amount,
            "total_amount": amount,
            "frame_name": print_pkg["name"],
        }

    # Branch B: Frame VietQR payment (existing logic)
    if not payload.frame_id:
        raise HTTPException(status_code=400, detail="Vui lòng chọn mẫu khung hoặc gói chụp.")

    frame = get_db_frame(payload.frame_id)
    if not frame:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khung.")

    amount = max(0, int(frame.get("price") or 0)) if pricing_on else 0
    if amount <= 0:
        return {"ok": True, "free": True, "unlocked": True, "frame_id": frame["id"]}

    paid_existing = has_paid_order(user["id"], frame["id"], payload.session_id)
    if paid_existing:
        return {
            "ok": True,
            "already_paid": True,
            "unlocked": True,
            "order": paid_existing,
        }

    order = create_payment_order(
        user_id=user["id"],
        frame_id=frame["id"],
        session_id=payload.session_id or "online_session",
        amount=amount,
        prefix="FR",
    )
    qr_info = build_vietqr_payment_info(order["order_code"], order["amount"], base_url=base_url)
    _broadcast_event("booth_sessions_updated", {"order_code": order["order_code"]})

    return {
        "ok": True,
        "unlocked": False,
        "order": order,
        "payment": qr_info,
        "frame_name": frame["name"],
    }


@app.get("/api/orders/{order_code}/status")
async def api_order_status(
    order_code: str,
    user: Dict[str, Any] = Depends(require_google_user),
):
    order = get_order_by_code(order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn thanh toán.")
    if order.get("user_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Bạn không có quyền xem đơn thanh toán này.")
    return JSONResponse(
        {"ok": True, "order": order, "unlocked": order["status"] == "paid"},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/admin/frame-orders")
def api_admin_list_pending_frame_orders(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """List pending `FR...` paid-frame unlock orders for Admin counter cash confirmation (threadpool, batched)."""
    rows = list_pending_frame_orders(limit=50)
    frame_map = {f["id"]: f for f in list_db_frames()} if rows else {}
    enriched = []
    for o in rows:
        fr = frame_map.get(o.get("frame_id") or "")
        bs = get_booth_session_by_folder(o["session_id"]) if o.get("session_id") else None
        cust_label = (
            " - ".join([x for x in ((bs.get("customer_class") if bs else ""), (bs.get("customer_name") if bs else "")) if x])
            or f"Phiên {o.get('session_id', '')[:10]}"
        )
        enriched.append({
            **o,
            "frame_name": fr["name"] if fr else o.get("frame_id", ""),
            "customer_label": cust_label,
        })
    return JSONResponse(
        {"ok": True, "orders": enriched, "pending_count": len(enriched)},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/orders/{order_code}/confirm-payment")
async def api_admin_confirm_order_payment(
    order_code: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin cash confirmation for any pending order (especially `FR...` paid-frame unlock orders)."""
    ord_row = get_order_by_code(order_code)
    if not ord_row:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn thanh toán.")
    res = _apply_verified_order_payment(
        order_code=ord_row["order_code"],
        received_amount=int(ord_row["amount"] or 0),
        provider="admin_cash",
        tx_id=f"fcash_{uuid.uuid4().hex[:8]}",
    )
    _broadcast_event("booth_sessions_updated", {"order_code": ord_row["order_code"]})
    return res


_payment_settlement_lock = threading.Lock()


def _apply_verified_order_payment(
    order_code: str,
    received_amount: int,
    provider: str,
    tx_id: str,
) -> Dict[str, Any]:
    """
    Shared idempotent payment settlement helper for SePay & PayOS webhooks.
    - Serialized with `_payment_settlement_lock` + atomic DB conditional update so concurrent webhooks
      for the same bank transaction `referenceCode`/`id` can NEVER create duplicate print jobs or alerts.
    - Verifies `received_amount >= order.amount`.
    - Unlocks BoothSession (`PB...`) or PrintJob (`PR...` -> assigns `#Pxx` & pushes to Admin Print Queue).
    """
    clean_tx = (tx_id or "").strip()
    with _payment_settlement_lock:
        if clean_tx and is_payment_tx_processed(clean_tx):
            return {"success": True, "ok": True, "duplicate": True, "matched": True, "reference_code": clean_tx}

        order = get_order_by_code(order_code)
        if not order:
            return {"success": True, "ok": True, "matched": False, "detail": "Không khớp đơn hàng nào."}

        if order.get("status") == "paid":
            return {"success": True, "ok": True, "matched": True, "already_paid": True, "order_code": order["order_code"]}

        if int(received_amount) < int(order["amount"]):
            return {
                "success": True,
                "ok": True,
                "matched": True,
                "underpaid": True,
                "order_code": order["order_code"],
                "expected_amount": int(order["amount"]),
                "received_amount": int(received_amount),
                "detail": f"Số tiền chuyển ({received_amount}đ) nhỏ hơn giá trị đơn ({order['amount']}đ).",
            }

        updated = mark_order_paid(
            order_code=order["order_code"],
            received_amount=received_amount,
            provider=provider,
            provider_tx_id=clean_tx,
        )
        if not updated:
            return {
                "success": True,
                "ok": True,
                "duplicate": True,
                "matched": True,
                "order_code": order["order_code"],
                "detail": "Giao dịch đã được xử lý trước đó.",
            }

        unlocked_type = "order"
        print_code = ""
        linked_bs = get_booth_session_by_order_code(updated["order_code"])
        if linked_bs:
            confirm_booth_session_payment(linked_bs["session_token"], updated["order_code"])
            _broadcast_event("booth_sessions_updated", {"session_token": linked_bs["session_token"]})
            unlocked_type = "booth_session"

        linked_pj = get_print_job_by_order_code(updated["order_code"])
        if linked_pj:
            was_already_paid = linked_pj.get("payment_status") == "paid"
            confirmed_pj = confirm_print_job_payment(linked_pj["id"], payment_tx_id=clean_tx)
            if confirmed_pj:
                print_code = confirmed_pj["print_code"]
                if not was_already_paid:
                    enriched_pj = _enrich_print_job(confirmed_pj)
                    _broadcast_event(
                        "print_queue_updated",
                        {
                            "notify": True,
                            "job_id": confirmed_pj["id"],
                            "print_code": print_code,
                            "session_code": enriched_pj["session_code"],
                            "order_code": enriched_pj.get("order_code") or "",
                            "copies": enriched_pj["copies"],
                            "customer_label": enriched_pj["customer_label"],
                            "drive_file_name": enriched_pj["drive_file_name"],
                            "payment_status": enriched_pj["payment_status"],
                        },
                    )
                unlocked_type = "print_job"

        _broadcast_event("order_paid", {"order_code": updated["order_code"], "frame_id": updated["frame_id"]})
        return {
            "success": True,
            "ok": True,
            "matched": True,
            "order_code": updated["order_code"],
            "status": updated["status"],
            "unlocked_type": unlocked_type,
            "print_code": print_code,
        }


@app.post("/api/webhooks/sepay")
async def api_sepay_webhook(request: Request):
    """
    Dedicated SePay Automatic VietQR Webhook (`POST /api/webhooks/sepay`):
    - Verifies `Authorization: Apikey <SEPAY_API_KEY>` (returns 401 on mismatch when SEPAY_API_KEY is set).
    - Accepts only incoming transfers (`transferType == "in"`).
    - Deduplicates by `referenceCode` (or `id`).
    - Matches `PB...` (initial shoot/bundle -> unlocks Camera) or `PR...` (extra print -> unlocks & pushes `#Pxx` to Print Queue).
    - Always returns 200 OK JSON after auth so SePay does not spam retries.
    """
    try:
        verify_sepay_authorization(dict(request.headers))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"success": True, "ok": True, "ignored": True, "reason": "invalid_json"}, status_code=200)
    if not isinstance(payload, dict):
        return JSONResponse({"success": True, "ok": True, "ignored": True, "reason": "non_object_payload"}, status_code=200)

    transfer_type = str(payload.get("transferType") or "").strip().lower()
    if transfer_type and transfer_type != "in":
        return JSONResponse({"success": True, "ok": True, "ignored": True, "reason": "outgoing_transfer"}, status_code=200)

    ref_code = str(payload.get("referenceCode") or payload.get("id") or "").strip()
    if ref_code and is_payment_tx_processed(ref_code):
        return JSONResponse({"success": True, "ok": True, "duplicate": True, "reference_code": ref_code}, status_code=200)

    try:
        amount = int(float(payload.get("transferAmount") or payload.get("amount") or 0))
    except (TypeError, ValueError):
        amount = 0

    content_blob = " ".join(
        str(payload.get(k) or "") for k in ("content", "code", "description")
    )
    order_code = extract_order_code(content_blob)
    if not order_code or amount <= 0:
        return JSONResponse(
            {"success": True, "ok": True, "matched": False, "detail": "Không tìm thấy mã đơn PB.../PR.../FR... hoặc số tiền hợp lệ."},
            status_code=200,
        )

    result = _apply_verified_order_payment(
        order_code=order_code,
        received_amount=amount,
        provider="sepay",
        tx_id=ref_code,
    )
    return JSONResponse(result, status_code=200)


@app.post("/api/webhooks/payment")
async def api_payment_webhook(request: Request):
    """
    Unified Verified Payment Webhook for PayOS (HMAC-SHA256) and SePay (Apikey header).
    Never trusts unverified payloads; checks received_amount >= order.amount before unlocking.
    """
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Payload JSON không hợp lệ.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload phải là JSON object.")

    try:
        provider, order_code, received_amount, tx_id = verify_and_parse_payment_webhook(
            dict(request.headers),
            payload,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    result = _apply_verified_order_payment(
        order_code=order_code,
        received_amount=received_amount,
        provider=provider,
        tx_id=tx_id,
    )
    if result.get("underpaid"):
        raise HTTPException(status_code=400, detail=result.get("detail") or "Số tiền chuyển nhỏ hơn giá trị đơn.")
    return result


# ---------- Export 300 DPI + Boomerang GIF / MP4 + QR (Requires Login + Payment Check) ----------

class StickerItem(BaseModel):
    type: str
    x: float
    y: float
    size: float = 0.14
    rotation: float = 0.0


class SlotCropItem(BaseModel):
    zoom: float = 1.0
    offset_x: float = 0.0
    offset_y: float = 0.0


class ExportPayload(BaseModel):
    session_id: str
    frame_id: str
    photos: List[str] = []
    selected_photo_ids: Optional[List[str]] = None
    selected_photo_indices: Optional[List[int]] = None
    all_photos: List[str] = []
    photo_data_urls: Dict[str, str] = {}
    photo_urls: Dict[str, str] = {}
    filter: str = "original"
    footer_text: str = ""
    footer_color: str = "auto"
    footer_bg_mode: str = "transparent"
    footer_x: float = 0.5
    footer_y: float = 0.5
    footer_scale: float = 1.0
    footer_rotation: float = 0.0
    stickers: List[StickerItem] = []
    slot_crops: List[SlotCropItem] = []
    order_code: Optional[str] = None


def _cloudinary_attachment_url(url: str, filename_stem: str = "") -> str:
    return build_cloudinary_attachment_url(url, filename_stem)


def _resolve_export_record(export_id: str) -> Optional[Dict[str, Any]]:
    rec = get_db_export(export_id)
    if rec:
        has_remote = bool((rec.get("image_url") or "").startswith(("http://", "https://")))
        has_local = bool(rec.get("filename") and (EXPORTS_DIR / rec["filename"]).exists())
        if has_remote or has_local:
            return rec
    return get_export(export_id)


def _resolve_export_image_url(rec: Dict[str, Any]) -> str:
    remote = (rec.get("image_url") or "").strip()
    if remote.startswith(("http://", "https://")):
        return remote
    return f"/exports/{rec['filename']}"


def _resolve_export_gif_url(rec: Dict[str, Any]) -> Optional[str]:
    remote = (rec.get("gif_url") or "").strip()
    if remote.startswith(("http://", "https://")):
        return remote
    gif_name = rec.get("gif_filename") or ""
    if gif_name and (EXPORTS_DIR / gif_name).exists():
        return f"/exports/{gif_name}"
    return None


def _resolve_export_mp4_url(rec: Dict[str, Any]) -> Optional[str]:
    remote = (rec.get("mp4_url") or "").strip()
    if remote.startswith(("http://", "https://")):
        return remote
    mp4_name = rec.get("mp4_filename") or ""
    if mp4_name and (EXPORTS_DIR / mp4_name).exists():
        return f"/exports/{mp4_name}"
    return None


def _resolve_export_print_sheet_url(rec: Dict[str, Any]) -> Optional[str]:
    remote = (rec.get("print_sheet_url") or "").strip()
    if remote.startswith(("http://", "https://")):
        return remote
    ps_name = rec.get("print_sheet_filename") or ""
    if ps_name and (EXPORTS_DIR / ps_name).exists():
        return f"/exports/{ps_name}"
    return None


def _format_export_response(
    rec: Dict[str, Any],
    request: Request,
    *,
    base_url_override: Optional[str] = None,
    frame_dims_map: Optional[Dict[str, tuple[int, int]]] = None,
) -> Dict[str, Any]:
    if base_url_override:
        base_url = base_url_override
    else:
        settings = get_settings()
        base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    eid = rec["id"]
    download_page_url = f"{base_url}/d/{eid}"
    gif_url = _resolve_export_gif_url(rec)
    mp4_url = _resolve_export_mp4_url(rec)
    ps_url = _resolve_export_print_sheet_url(rec)
    out_w = 600 if ps_url else 1200
    out_h = 1800
    fid = rec.get("frame_id")
    if fid:
        if frame_dims_map is not None:
            if fid in frame_dims_map:
                out_w, out_h = frame_dims_map[fid]
        else:
            fr_meta = get_db_frame(fid)
            if fr_meta:
                out_w = int(fr_meta.get("width") or out_w)
                out_h = int(fr_meta.get("height") or out_h)
    return {
        "export_id": eid,
        "frame_name": rec.get("frame_name", ""),
        "footer_text": rec.get("footer_text", ""),
        "created_at": rec.get("created_at", ""),
        "image_url": _resolve_export_image_url(rec),
        "download_url": f"/api/exports/{eid}/download",
        "print_sheet_url": ps_url,
        "print_sheet_download_url": f"/api/exports/{eid}/print-sheet" if ps_url else None,
        "gif_url": gif_url,
        "gif_download_url": f"/api/exports/{eid}/gif" if gif_url else None,
        "mp4_url": mp4_url,
        "mp4_download_url": f"/api/exports/{eid}/mp4" if mp4_url else None,
        "qr_url": download_page_url,
        "qr_data_uri": generate_qr_data_uri(download_page_url),
        "width": out_w,
        "height": out_h,
        "format_type": "strip_2x6" if out_w <= 700 else "sheet_4x6",
        "dpi": 300,
    }


def _render_and_upload_export_sync(
    *,
    photo_paths: List[Path],
    frame: Dict[str, Any],
    photo_filter: str,
    footer_text: str,
    footer_color: str,
    footer_bg_mode: str = "transparent",
    footer_x: float = 0.5,
    footer_y: float = 0.5,
    footer_scale: float = 1.0,
    footer_rotation: float = 0.0,
    stickers: List[Dict[str, Any]],
    slot_crops: List[Dict[str, Any]],
    add_watermark: bool,
    target_w: int,
    target_h: int,
    is_strip: bool,
    always_mp4: bool,
    defer_heavy_media: bool = False,
) -> Dict[str, Any]:
    """
    Runs Pillow composition off the asyncio event loop.
    When `defer_heavy_media=True` (Kiosk Screen 7 -> Screen 8), returns IMMEDIATELY after composing
    the 300 DPI framed photo (< 0.8s) so FFmpeg video encoding, Cloudinary sync & Google Drive upload
    never block the customer UI transition!
    """
    export_id = uuid.uuid4().hex[:10]
    export_id, output_path = compose_photobooth_image(
        photo_paths=photo_paths,
        frame=frame,
        photo_filter=photo_filter,
        footer_text=footer_text,
        footer_color=footer_color,
        footer_bg_mode=footer_bg_mode,
        footer_x=footer_x,
        footer_y=footer_y,
        footer_scale=footer_scale,
        footer_rotation=footer_rotation,
        stickers=stickers,
        slot_crops=slot_crops,
        add_watermark=add_watermark,
        target_width=target_w,
        target_height=target_h,
        dpi=300,
        export_id=export_id,
    )

    print_sheet_path = None
    if is_strip:
        print_sheet_path = compose_strip_double_sheet(output_path, export_id=export_id, dpi=300)

    if defer_heavy_media:
        return {
            "export_id": export_id,
            "output_path": output_path,
            "print_sheet_path": print_sheet_path,
            "gif_path": None,
            "mp4_path": None,
            "cloud_img_url": "",
            "cloud_img_pid": "",
            "cloud_ps_url": "",
            "cloud_gif_url": "",
            "cloud_mp4_url": "",
        }

    gif_path = compose_boomerang_gif(
        photo_paths=photo_paths,
        export_id=export_id,
        photo_filter=photo_filter,
        footer_text=footer_text,
        frame_name=frame.get("name", "PHOTOBOOTH"),
    )

    mp4_path = None
    if always_mp4 or frame.get("includes_video"):
        mp4_path = compose_loop_mp4_if_ffmpeg(
            photo_paths=photo_paths,
            export_id=export_id,
            photo_filter=photo_filter,
        )

    cloud_img_url = ""
    cloud_img_pid = ""
    try:
        cloud_img = upload_export_image_to_cloudinary(output_path.read_bytes(), export_id)
        if cloud_img and cloud_img.get("secure_url"):
            cloud_img_url = cloud_img["secure_url"]
            cloud_img_pid = cloud_img.get("public_id", "")
    except Exception:
        pass

    cloud_ps_url = ""
    if print_sheet_path and print_sheet_path.exists():
        try:
            cloud_ps = upload_export_image_to_cloudinary(print_sheet_path.read_bytes(), f"print2x_{export_id}")
            if cloud_ps and cloud_ps.get("secure_url"):
                cloud_ps_url = cloud_ps["secure_url"]
        except Exception:
            pass

    cloud_gif_url = ""
    if gif_path and gif_path.exists():
        try:
            cloud_gif = upload_export_gif_to_cloudinary(gif_path.read_bytes(), export_id)
            if cloud_gif and cloud_gif.get("secure_url"):
                cloud_gif_url = cloud_gif["secure_url"]
        except Exception:
            pass

    cloud_mp4_url = ""
    if mp4_path and mp4_path.exists():
        try:
            cloud_mp4 = upload_video_mp4_to_cloudinary(mp4_path.read_bytes(), f"exp_{export_id}")
            if cloud_mp4 and cloud_mp4.get("secure_url"):
                cloud_mp4_url = cloud_mp4["secure_url"]
        except Exception:
            pass

    return {
        "export_id": export_id,
        "output_path": output_path,
        "print_sheet_path": print_sheet_path,
        "gif_path": gif_path,
        "mp4_path": mp4_path,
        "cloud_img_url": cloud_img_url,
        "cloud_img_pid": cloud_img_pid,
        "cloud_ps_url": cloud_ps_url,
        "cloud_gif_url": cloud_gif_url,
        "cloud_mp4_url": cloud_mp4_url,
    }


@app.post("/api/export")
async def api_export(
    payload: ExportPayload,
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    if not _can_read_session(payload.session_id, user, _get_session_admin(request)):
        raise HTTPException(status_code=403, detail="Bạn không có quyền xuất ảnh từ phiên chụp này.")

    frame = get_db_frame(payload.frame_id)
    if not frame:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khung đã chọn")

    # Strict server-side payment & watermark logic based on independent switches
    pricing_on = get_pricing_enabled()
    watermark_on = get_free_watermark_enabled()
    orig_price = max(0, int(frame.get("price") or 0))
    effective_price = orig_price if pricing_on else 0

    # Anti-bypass: if session_id belongs to an unpaid BoothSession under Paid Mode, block export!
    linked_bs = get_booth_session_by_folder(payload.session_id)
    if pricing_on and linked_bs and linked_bs.get("status") in ("created", "package_selected"):
        raise HTTPException(
            status_code=402,
            detail="Phiên chụp chưa được thanh toán. Vui lòng hoàn tất thanh toán VietQR trước khi xuất ảnh!",
        )

    if effective_price > 0:
        paid = has_paid_order(user["id"], frame["id"], payload.session_id, payload.order_code)
        if not paid:
            raise HTTPException(
                status_code=402,
                detail="Khung trả phí này chưa được thanh toán. Vui lòng quét mã VietQR để mở khóa!",
            )

    # Watermark only when free_watermark_enabled == True AND the frame is effectively free (0đ)
    add_watermark = bool(watermark_on and effective_price == 0)

    needed = len(frame.get("slots", []))
    chosen_photo_names = _resolve_selected_slot_photo_names(
        needed=needed,
        photos=payload.photos,
        selected_photo_ids=payload.selected_photo_ids,
        selected_photo_indices=payload.selected_photo_indices,
        all_photos=payload.all_photos,
    )

    photo_paths: List[Path] = []
    for fname in chosen_photo_names:
        resolved = await asyncio.to_thread(
            _resolve_or_materialize_photo_path,
            payload.session_id,
            fname,
            payload.photo_data_urls,
            payload.photo_urls,
            None,
        )
        if not resolved:
            raise HTTPException(
                status_code=410,
                detail=f"Ảnh tạm ({fname}) đã hết hạn trên máy chủ do hệ thống vừa khởi động lại — vui lòng chụp hoặc tải ảnh lại giúp mình nhé!",
                headers={"X-Photo-Fallback-Needed": "1"},
            )
        photo_paths.append(resolved)

    target_w = int(frame.get("width") or frame.get("output_width") or 1200)
    target_h = int(frame.get("height") or frame.get("output_height") or 1800)
    is_strip = frame.get("format_type") == "strip_2x6" or target_w <= 700

    rendered = await asyncio.to_thread(
        _render_and_upload_export_sync,
        photo_paths=photo_paths,
        frame=frame,
        photo_filter=payload.filter,
        footer_text=payload.footer_text,
        footer_color=payload.footer_color,
        footer_bg_mode=payload.footer_bg_mode,
        footer_x=payload.footer_x,
        footer_y=payload.footer_y,
        footer_scale=payload.footer_scale,
        footer_rotation=payload.footer_rotation,
        stickers=[s.model_dump() for s in payload.stickers],
        slot_crops=[c.model_dump() for c in payload.slot_crops],
        add_watermark=add_watermark,
        target_w=target_w,
        target_h=target_h,
        is_strip=is_strip,
        always_mp4=False,
    )
    export_id = rendered["export_id"]
    output_path = rendered["output_path"]
    print_sheet_path = rendered["print_sheet_path"]
    gif_path = rendered["gif_path"]
    mp4_path = rendered["mp4_path"]
    cloud_img_url = rendered["cloud_img_url"]
    cloud_img_pid = rendered["cloud_img_pid"]
    cloud_ps_url = rendered["cloud_ps_url"]
    cloud_gif_url = rendered["cloud_gif_url"]
    cloud_mp4_url = rendered["cloud_mp4_url"]

    register_export(
        export_id=export_id,
        filename=output_path.name,
        gif_filename=gif_path.name if gif_path else None,
        mp4_filename=mp4_path.name if mp4_path else None,
        frame_name=frame["name"],
        session_id=payload.session_id,
        user_id=user["id"],
        user_email=user.get("email") or user.get("identifier", ""),
        user_name=user.get("name", ""),
        footer_text=payload.footer_text,
    )
    rec = save_db_export(
        export_id=export_id,
        filename=output_path.name,
        image_url=cloud_img_url or f"/exports/{output_path.name}",
        cloudinary_public_id=cloud_img_pid,
        gif_filename=gif_path.name if gif_path else "",
        gif_url=cloud_gif_url,
        mp4_filename=mp4_path.name if mp4_path else "",
        mp4_url=cloud_mp4_url,
        print_sheet_filename=print_sheet_path.name if print_sheet_path else "",
        print_sheet_url=cloud_ps_url,
        frame_id=frame["id"],
        frame_name=frame["name"],
        session_id=payload.session_id,
        user_id=user["id"],
        user_email=user.get("email") or user.get("identifier", ""),
        user_name=user.get("name", ""),
        footer_text=payload.footer_text,
    )

    return {"ok": True, **_format_export_response(rec, request)}


# ---------- Personal Album ("Album của tôi", Requires Google Login -> 401) ----------

def _is_valid_composite_local_file(fname: str) -> Optional[Path]:
    """Return local export Path ONLY if it exists inside EXPORTS_DIR and is strictly > 0 bytes."""
    clean = (fname or "").strip()
    if not clean:
        return None
    base = Path(clean).name
    if base != clean or base.startswith("."):
        return None
    # Prefer lossless PNG master if present and non-empty
    png_cand = (EXPORTS_DIR / Path(base).with_suffix(".png").name).resolve()
    if png_cand.parent == EXPORTS_DIR.resolve() and png_cand.is_file():
        try:
            if png_cand.stat().st_size > 0:
                return png_cand
        except OSError:
            pass
    fp = (EXPORTS_DIR / base).resolve()
    if fp.parent == EXPORTS_DIR.resolve() and fp.is_file():
        try:
            if fp.stat().st_size > 0:
                return fp
        except OSError:
            pass
    return None


def _is_blocked_demo_or_frame_url(url: str) -> bool:
    u = (url or "").strip().lower()
    if not u:
        return False
    return (
        "/frames/" in u
        or "gemini_generated" in u
        or "gemini generated" in u
        or "sample_demo" in u
    )


@app.get("/api/album")
def api_user_album(
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    """
    Personal Album ("Album của tôi"):
    - Returns ONLY this authenticated user's completed sessions/exports that have a real composite final image.
    - NEVER returns frame PNGs (`/frames/...`), mock/demo images, or other users' photos.
    - Checks real storage availability in order: (1) local file > 0 bytes -> (2) Google Drive `drive_file_id` -> (3) Cloudinary HTTPS.
      If none exist, marks `storage_expired = True` so UI shows "File đã hết hạn lưu trữ" & disables Download (never serves 0-byte/blank files!).
    """
    uid = str(user["id"])
    uemail = user.get("email") or user.get("identifier", "")
    ugid = str(user.get("google_id") or "")

    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    all_frames = list_db_frames()
    frame_map = {f["id"]: f for f in all_frames}

    items: List[Dict[str, Any]] = []
    seen_export_ids: set[str] = set()
    seen_tokens: set[str] = set()

    # 1. Primary source: User's completed BoothSessions (newest first, not hidden_in_album)
    for bs in list_user_completed_booth_sessions(uid, ugid, limit=30):
        tok = bs["session_token"]
        if tok in seen_tokens:
            continue
        seen_tokens.add(tok)
        eid = (bs.get("export_id") or "").strip()
        if eid:
            seen_export_ids.add(eid)

        rec = get_db_export(eid) if eid else None
        raw_img_url = (
            (bs.get("cloudinary_image_url") or "")
            or bs.get("result_image_url")
            or (rec.get("image_url") if rec else "")
            or ""
        ).strip()
        if _is_blocked_demo_or_frame_url(raw_img_url):
            continue

        fname = (bs.get("result_filename") or (rec.get("filename") if rec else "") or "").strip()
        local_fp = _is_valid_composite_local_file(fname)
        drive_fid = (bs.get("drive_composite_file_id") or bs.get("drive_file_id") or "").strip()
        has_cloud = _is_cloudinary_cdn_url(raw_img_url)
        storage_available = bool(has_cloud or local_fp or drive_fid)
        storage_source = "cloudinary" if has_cloud else ("local" if local_fp else ("drive" if drive_fid else "expired"))

        sess_code = bs.get("session_code") or format_session_code(tok)
        fr = frame_map.get(bs.get("frame_id") or "")
        frame_name = (fr.get("name") if fr else "") or (rec.get("frame_name") if rec else "") or f"Phiên {sess_code}"
        out_w = int(bs.get("result_width") or (fr.get("width") if fr else 1200) or 1200)
        out_h = int(bs.get("result_height") or (fr.get("height") if fr else 1800) or 1800)

        mp4_fname = (bs.get("process_video_filename") or (rec.get("mp4_filename") if rec else "") or "").strip()
        drive_vid_id = (bs.get("drive_video_file_id") or "").strip()
        cloud_vid_album = (bs.get("cloudinary_video_url") or (rec.get("mp4_url") if rec else "") or "").strip()
        has_mp4 = bool(
            _is_cloudinary_cdn_url(cloud_vid_album)
            or (mp4_fname and mp4_fname.lower().endswith((".mp4", ".webm")) and (EXPORTS_DIR / Path(mp4_fname).name).exists())
            or drive_vid_id
        )
        gif_fname = (rec.get("gif_filename") if rec else "") or ""
        has_gif = bool(
            (gif_fname and (EXPORTS_DIR / Path(gif_fname).name).exists())
            or _is_cloudinary_cdn_url((rec.get("gif_url") if rec else "") or "")
        )

        qr_url = f"{base_url}/d/{tok}"
        items.append({
            "export_id": tok,
            "session_token": tok,
            "session_code": sess_code,
            "frame_name": frame_name,
            "footer_text": bs.get("footer_text") or (rec.get("footer_text") if rec else "") or "",
            "created_at": bs.get("completed_at") or bs.get("created_at") or "",
            "image_url": f"/api/exports/{tok}/image" if storage_available else "",
            "download_url": f"/api/exports/{tok}/download" if storage_available else "",
            "download_filename": f"{sess_code}_final.png",
            "mp4_download_url": f"/api/exports/{tok}/mp4" if has_mp4 else None,
            "gif_url": f"/api/exports/{tok}/gif" if has_gif else None,
            "gif_download_url": f"/api/exports/{tok}/gif" if has_gif else None,
            "qr_url": qr_url,
            "qr_data_uri": generate_qr_data_uri(qr_url) if storage_available else "",
            "width": out_w,
            "height": out_h,
            "storage_available": storage_available,
            "storage_expired": not storage_available,
            "storage_source": storage_source,
            "storage_status_label": "" if storage_available else "File đã hết hạn lưu trữ",
        })

    # 2. Secondary source: Legacy direct `/api/export` records owned by this user (not hidden, not already linked to a BoothSession)
    for rec in list_db_user_exports(uid, uemail, ugid):
        eid = rec["id"]
        if eid in seen_export_ids:
            continue
        raw_img_url = (rec.get("image_url") or "").strip()
        if _is_blocked_demo_or_frame_url(raw_img_url):
            continue
        linked_bs = get_booth_session_by_export_id(eid)
        if linked_bs:
            if linked_bs.get("hidden_in_album") or linked_bs["session_token"] in seen_tokens:
                continue
        local_fp = _is_valid_composite_local_file(rec.get("filename") or "")
        drive_fid = (linked_bs.get("drive_composite_file_id") if linked_bs else "") or ""
        has_cloud = bool(
            raw_img_url.startswith(("http://", "https://"))
            and "drive.google.com" not in raw_img_url.lower()
        )
        storage_available = bool(local_fp or drive_fid or has_cloud)
        storage_source = "local" if local_fp else ("drive" if drive_fid else ("cloudinary" if has_cloud else "expired"))
        fr = frame_map.get(rec.get("frame_id") or "")
        out_w = int((fr.get("width") if fr else 1200) or 1200)
        out_h = int((fr.get("height") if fr else 1800) or 1800)
        qr_url = f"{base_url}/d/{eid}"
        items.append({
            "export_id": eid,
            "session_token": linked_bs["session_token"] if linked_bs else "",
            "session_code": format_session_code(linked_bs["session_token"]) if linked_bs else f"PB_{eid[:6].upper()}",
            "frame_name": rec.get("frame_name") or (fr.get("name") if fr else "Photobooth"),
            "footer_text": rec.get("footer_text") or "",
            "created_at": rec.get("created_at") or "",
            "image_url": f"/api/exports/{eid}/image" if storage_available else "",
            "download_url": f"/api/exports/{eid}/download" if storage_available else "",
            "download_filename": f"PB_{eid[:6].upper()}_final.png",
            "mp4_download_url": f"/api/exports/{eid}/mp4" if _resolve_export_mp4_url(rec) else None,
            "gif_url": _resolve_export_gif_url(rec),
            "gif_download_url": f"/api/exports/{eid}/gif" if _resolve_export_gif_url(rec) else None,
            "qr_url": qr_url,
            "qr_data_uri": generate_qr_data_uri(qr_url) if storage_available else "",
            "width": out_w,
            "height": out_h,
            "storage_available": storage_available,
            "storage_expired": not storage_available,
            "storage_source": storage_source,
            "storage_status_label": "" if storage_available else "File đã hết hạn lưu trữ",
        })

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    items = items[:30]
    return {
        "ok": True,
        "count": len(items),
        "items": items,
    }


@app.delete("/api/album/{export_id}")
def api_delete_album_item(
    export_id: str,
    user: Dict[str, Any] = Depends(require_google_user),
):
    """
    Soft-delete from user's personal Album ONLY (`hidden_in_album = True`).
    NEVER deletes local/Drive `{session_code}_final.png` or Cloudinary asset so any pending `PR_...` print job stays 100% intact!
    """
    uid = str(user["id"])
    ugid = str(user.get("google_id") or "")
    res = soft_hide_album_item(export_id, uid, ugid)
    if not res.get("found"):
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh trong Album của bạn")
    return {
        "ok": True,
        "soft_deleted": True,
        "has_pending_print": bool(res.get("has_pending_print")),
        "protected_pending_print": bool(res.get("has_pending_print")),
    }


# ---------- Mall Photobooth Session State Machine (`/api/sessions/...`) ----------

class SelectSessionPackagePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_id: str
    print_package_id: Optional[str] = None
    customer_name: str = ""
    customer_class: str = ""


class CompleteSessionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frame_id: str
    photos: List[str] = []
    selected_photo_ids: Optional[List[str]] = None
    selected_photo_indices: Optional[List[int]] = None
    all_photos: List[str] = []
    photo_data_urls: Dict[str, str] = {}
    photo_urls: Dict[str, str] = {}
    filter: str = "original"
    footer_text: str = ""
    footer_color: str = "auto"
    footer_bg_mode: str = "transparent"
    footer_x: float = 0.5
    footer_y: float = 0.5
    footer_scale: float = 1.0
    footer_rotation: float = 0.0
    stickers: List[StickerItem] = []
    slot_crops: List[SlotCropItem] = []
    session_id: Optional[str] = None
    order_code: Optional[str] = None


class RequestPrintPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    print_package_id: Optional[str] = None
    copies: Optional[int] = None


class PrintQueueIdsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_ids: List[str] = []


def _list_folder_photos_for_booth(folder_id: str) -> List[Dict[str, str]]:
    if not folder_id:
        return []
    safe_id = Path(folder_id).name
    if safe_id != folder_id or safe_id.startswith("."):
        return []
    folder = (HOT_FOLDER_DIR / safe_id).resolve()
    if folder.parent != HOT_FOLDER_DIR.resolve() or not folder.exists() or not folder.is_dir():
        return []
    imgs = sorted(
        [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}],
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    return [
        {
            "filename": p.name,
            "url": f"/api/photo/{quote(safe_id)}/{quote(p.name)}",
            "thumb_url": f"/api/thumb/{quote(safe_id)}/{quote(p.name)}",
        }
        for p in imgs
    ]


def _enrich_booth_session(bs: Dict[str, Any], base_url: str) -> Dict[str, Any]:
    pkg = get_db_package(bs["package_id"]) if bs.get("package_id") else None
    print_pkg = get_db_print_package(bs["print_package_id"]) if bs.get("print_package_id") else None
    photos = _list_folder_photos_for_booth(bs.get("photo_folder_id") or "")
    pj = get_latest_print_job_for_session(bs["session_token"])
    pricing_on = get_pricing_enabled()
    pkg_price = int(pkg.get("price") or 0) if pkg else 0
    print_price = int(print_pkg.get("price") or 0) if print_pkg else 0
    total_price = pkg_price + print_price
    return {
        **bs,
        "package_name": pkg["name"] if pkg else "",
        "package_price": pkg_price,
        "package_effective_price": pkg_price if pricing_on else 0,
        "package_shot_count": int(pkg.get("shot_count") or 0) if pkg else 0,
        "print_package_name": print_pkg["name"] if print_pkg else "",
        "print_package_copies": int(print_pkg.get("copies") or 0) if print_pkg else 0,
        "print_package_price": print_price,
        "print_package_effective_price": print_price if pricing_on else 0,
        "total_price": total_price,
        "total_effective_price": total_price if pricing_on else 0,
        "photo_count": len(photos),
        "print_job": pj,
        "kiosk_url": f"{base_url}/?booth={bs['session_token']}",
        "download_url": f"{base_url}/d/{bs['session_token']}" if bs.get("status") == "completed" else "",
    }


@app.post("/api/admin/sessions/create")
async def api_admin_create_booth_session(
    request: Request,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin creates a fresh Mall Photobooth session -> returns session_token & kiosk link."""
    bs = create_booth_session(user_id=None)
    folder = (HOT_FOLDER_DIR / bs["photo_folder_id"]).resolve()
    if folder.parent == HOT_FOLDER_DIR.resolve():
        folder.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    enriched = _enrich_booth_session(bs, base_url)
    _broadcast_event("booth_sessions_updated", {"session_token": bs["session_token"]})
    return {
        "ok": True,
        "session": enriched,
        "session_token": bs["session_token"],
        "kiosk_url": enriched["kiosk_url"],
    }


@app.get("/api/admin/sessions")
def api_admin_list_booth_sessions(
    request: Request,
    limit: int = 30,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    rows = list_booth_sessions(limit=max(1, min(100, limit)))
    return JSONResponse(
        {
            "ok": True,
            "sessions": [_enrich_booth_session(r, base_url) for r in rows],
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/sessions/start")
def api_student_start_booth_session(
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Student self-starts a tracked Mall Photobooth session upon entering `/`."""
    bs = create_booth_session(user_id=user["id"])
    folder = (HOT_FOLDER_DIR / bs["photo_folder_id"]).resolve()
    if folder.parent == HOT_FOLDER_DIR.resolve():
        folder.mkdir(parents=True, exist_ok=True)
    register_session_owner(bs["photo_folder_id"], user["id"])
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    _broadcast_event("booth_sessions_updated", {"session_token": bs["session_token"]})
    return {"ok": True, "session": _enrich_booth_session(bs, base_url)}


@app.get("/api/sessions/{token}")
def api_get_booth_session_detail(token: str, request: Request):
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để truy cập phiên chụp.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập phiên chụp này.")
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    pkg = get_db_package(bs["package_id"]) if bs.get("package_id") else None
    print_pkg = get_db_print_package(bs["print_package_id"]) if bs.get("print_package_id") else None
    photos = _list_folder_photos_for_booth(bs.get("photo_folder_id") or "")
    pricing_on = get_pricing_enabled()
    ready_pj = get_pending_print_job_for_session(token, ready_only=True)
    ord_obj = get_order_by_code(bs["order_code"]) if bs.get("order_code") else None
    pay_obj = (
        build_vietqr_payment_info(ord_obj["order_code"], ord_obj["amount"], base_url=base_url)
        if (ord_obj and bs.get("status") == "package_selected")
        else None
    )
    return JSONResponse(
        {
            "ok": True,
            "session": _enrich_booth_session(bs, base_url),
            "package": _decorate_packages([pkg], pricing_on)[0] if pkg else None,
            "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
            "print_job": _enrich_print_job(ready_pj) if ready_pj else None,
            "order": ord_obj,
            "payment": pay_obj,
            "photos": photos,
            "pricing_enabled": pricing_on,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/api/sessions/{token}/select-package")
def api_select_booth_session_package(
    token: str,
    payload: SelectSessionPackagePayload,
    request: Request,
):
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để chọn gói chụp.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thao tác trên phiên chụp này.")
    if bs["status"] in ("capture_ended", "completed"):
        raise HTTPException(status_code=409, detail="Phiên chụp đã kết thúc, không thể đổi gói chụp.")

    pkg = get_db_package(payload.package_id)
    if not pkg or not pkg.get("is_active", True):
        raise HTTPException(status_code=404, detail="Không tìm thấy gói chụp đã chọn hoặc gói đã ẩn.")

    print_pkg = None
    if payload.print_package_id:
        print_pkg = get_db_print_package(payload.print_package_id)
        if not print_pkg or not print_pkg.get("is_active", True):
            raise HTTPException(status_code=404, detail="Không tìm thấy gói in đã chọn hoặc gói đã ẩn.")

    # ALWAYS calculate total from real-time DB prices (never trust frontend amounts!)
    pricing_on = get_pricing_enabled()
    shoot_price = max(0, int(pkg.get("price") or 0))
    print_price = max(0, int(print_pkg.get("price") or 0)) if print_pkg else 0
    effective_price = (shoot_price + print_price) if pricing_on else 0
    actor_uid = str((user or admin)["id"])
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    chosen_print_id = print_pkg["id"] if print_pkg else ""

    if effective_price <= 0:
        updated = update_booth_session_package(
            session_token=token,
            package_id=pkg["id"],
            print_package_id=chosen_print_id,
            customer_name=payload.customer_name,
            customer_class=payload.customer_class,
            shoot_price=0,
            print_price=0,
            print_paid=bool(chosen_print_id),
            auto_paid=True,
            user_id=user["id"] if user else None,
        )
        _broadcast_event("booth_sessions_updated", {"session_token": token})
        return {
            "ok": True,
            "free": True,
            "unlocked": True,
            "shoot_price": 0,
            "print_price": 0,
            "total_amount": 0,
            "session": _enrich_booth_session(updated, base_url),
            "package": _decorate_packages([pkg], pricing_on)[0],
            "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
        }

    # Check if THIS EXACT session is already paid for this exact package & print_package combination
    # (Never reuse another session's payment on a shared Kiosk tablet!)
    already_paid = (
        bs["status"] in ("paid", "capturing")
        and bs.get("package_id") == pkg["id"]
        and (bs.get("print_package_id") or "") == chosen_print_id
    )
    if already_paid:
        updated = update_booth_session_package(
            session_token=token,
            package_id=pkg["id"],
            print_package_id=chosen_print_id,
            customer_name=payload.customer_name,
            customer_class=payload.customer_class,
            shoot_price=shoot_price,
            print_price=print_price,
            print_paid=bool(chosen_print_id),
            auto_paid=True,
            user_id=user["id"] if user else None,
        )
        _broadcast_event("booth_sessions_updated", {"session_token": token})
        return {
            "ok": True,
            "free": False,
            "unlocked": True,
            "already_paid": True,
            "shoot_price": shoot_price,
            "print_price": print_price,
            "total_amount": effective_price,
            "session": _enrich_booth_session(updated, base_url),
            "package": _decorate_packages([pkg], pricing_on)[0],
            "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
        }

    item_key = f"pkg:{pkg['id']}+{chosen_print_id}" if chosen_print_id else f"pkg:{pkg['id']}"
    item_label = f"{pkg['name']} + {print_pkg['name']}" if print_pkg else pkg["name"]
    order = create_payment_order(
        user_id=actor_uid,
        frame_id=item_key,
        package_id=pkg["id"],
        session_id=bs["photo_folder_id"],
        amount=effective_price,
        prefix="PB",
    )
    # Cleanly expire any superseded pending PB... orders for this session when user clicked Back & changed package
    expire_superseded_pending_orders(bs["photo_folder_id"], prefix="PB", keep_order_code=order["order_code"])
    updated = update_booth_session_package(
        session_token=token,
        package_id=pkg["id"],
        print_package_id=chosen_print_id,
        customer_name=payload.customer_name,
        customer_class=payload.customer_class,
        shoot_price=shoot_price,
        print_price=print_price,
        print_paid=False,
        order_code=order["order_code"],
        auto_paid=False,
        user_id=user["id"] if user else None,
    )
    qr_info = build_vietqr_payment_info(order["order_code"], order["amount"], base_url=base_url)
    _broadcast_event("booth_sessions_updated", {"session_token": token})
    return {
        "ok": True,
        "free": False,
        "unlocked": False,
        "shoot_price": shoot_price,
        "print_price": print_price,
        "total_amount": effective_price,
        "item_label": item_label,
        "session": _enrich_booth_session(updated, base_url),
        "package": _decorate_packages([pkg], pricing_on)[0],
        "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
        "order": order,
        "payment": qr_info,
    }


@app.get("/api/sessions/{token}/payment-status")
async def api_get_booth_session_payment_status(token: str, request: Request):
    """Lightweight 3s polling endpoint for Screen 5 VietQR payment confirmation."""
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để kiểm tra thanh toán.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập phiên chụp này.")
    ord_row = get_order_by_code(bs["order_code"]) if bs.get("order_code") else None
    is_paid = bs["status"] in ("paid", "capturing", "capture_ended", "completed") or (
        bool(ord_row) and ord_row.get("status") == "paid"
    )
    if is_paid and bs["status"] == "package_selected":
        bs = confirm_booth_session_payment(token, bs.get("order_code") or "") or bs
    return JSONResponse(
        {
            "ok": True,
            "session_token": token,
            "status": bs["status"],
            "paid": is_paid,
            "order_code": bs.get("order_code") or "",
            "order_status": ord_row.get("status") if ord_row else ("paid" if is_paid else "pending"),
            "amount": int(ord_row["amount"]) if ord_row else int((bs.get("shoot_price") or 0) + (bs.get("print_price") or 0)),
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/api/sessions/{token}/confirm-payment")
async def api_confirm_booth_session_payment(token: str, request: Request):
    """Idempotently unlock session to `paid` / `cash_confirmed`: Admin cash confirmation OR verified paid order / Free Mode."""
    admin = _get_session_admin(request)
    user = _get_session_user(request)
    if not admin and not user:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập.")

    already_paid = False
    with _payment_settlement_lock:
        bs = get_booth_session(token)
        if not bs:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")

        if not admin and not _can_access_booth_session(bs, user, None):
            raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập phiên chụp này.")

        # Idempotency guard: if session is ALREADY paid (e.g. admin double-clicked cash button), return 200 OK cleanly!
        if bs.get("status") in ("paid", "capturing", "capture_ended", "completed") and bs.get("paid_at"):
            already_paid = True
            updated = bs
        elif admin:
            if bs.get("order_code"):
                ord_row = get_order_by_code(bs["order_code"])
                if ord_row and ord_row.get("status") != "paid":
                    mark_order_paid(
                        order_code=ord_row["order_code"],
                        received_amount=int(ord_row["amount"] or 0),
                        provider="admin_cash",
                        provider_tx_id=f"cash_{uuid.uuid4().hex[:8]}",
                    )
            updated = confirm_booth_session_payment(token, bs.get("order_code") or "")
        else:
            pricing_on = get_pricing_enabled()
            ord_row = get_order_by_code(bs["order_code"]) if bs.get("order_code") else None
            if pricing_on and not (bs["status"] in ("paid", "capturing") or (ord_row and ord_row["status"] == "paid")):
                raise HTTPException(status_code=402, detail="Chưa ghi nhận thanh toán cho phiên chụp này.")
            updated = confirm_booth_session_payment(token, bs.get("order_code") or "")

    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    if not already_paid:
        _broadcast_event("booth_sessions_updated", {"session_token": token})
        if updated and updated.get("order_code"):
            _broadcast_event("order_paid", {"order_code": updated["order_code"], "session_token": token})
    return {
        "ok": True,
        "already_paid": already_paid,
        "cash_confirmed": True,
        "session": _enrich_booth_session(updated, base_url),
    }


@app.post("/api/sessions/{token}/finish-capture")
async def api_finish_booth_session_capture(token: str, request: Request):
    """Student clicks 'Chọn khung' -> locks capture (`capture_ended`), rejects further photo intake with 409."""
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thao tác trên phiên chụp này.")
    if get_pricing_enabled() and bs.get("status") in ("created", "package_selected"):
        raise HTTPException(
            status_code=402,
            detail="Vui lòng hoàn tất thanh toán gói chụp trước khi chuyển sang chọn khung!",
        )

    updated = finish_booth_session_capture(token)
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    _broadcast_event("booth_sessions_updated", {"session_token": token})
    return {"ok": True, "session": _enrich_booth_session(updated, base_url)}


def _archive_session_to_drive_bg(
    session_token: str,
    customer_class: str,
    customer_name: str,
    lossless_png_bytes: bytes,
    paired_strip_png_bytes: Optional[bytes],
    process_video_path: Optional[Path],
    original_photo_paths: List[Path],
) -> None:
    """Background task: upload composite PNG, MP4 video & remaining originals to GOOGLE_DRIVE_FOLDER_ID (3x retry) & persist status."""
    drv_log = logging.getLogger("photobooth.google_drive")
    if not is_google_drive_configured():
        return
    bs = get_booth_session(session_token)
    existing_comp_id = ((bs.get("drive_composite_file_id") or bs.get("drive_file_id")) if bs else "") or ""
    try:
        if not existing_comp_id:
            set_booth_session_drive(session_token=session_token, drive_upload_status="pending")
        existing_folder_id = (bs.get("drive_folder_id") if bs else "") or ""
        already_local = [
            str(item.get("local_filename") or "")
            for item in ((bs.get("drive_original_files") if bs else None) or [])
            if isinstance(item, dict) and item.get("local_filename")
        ]
        res = upload_session_to_google_drive(
            session_token=session_token,
            customer_class=customer_class,
            customer_name=customer_name,
            composed_png_bytes=lossless_png_bytes,
            paired_strip_png_bytes=paired_strip_png_bytes,
            process_video_path=process_video_path,
            original_photo_paths=original_photo_paths,
            existing_folder_id=existing_folder_id,
            already_uploaded_originals=already_local,
        )
        if res and res.get("folder_id") and (res.get("composite_file_id") or existing_comp_id):
            set_booth_session_drive(
                session_token=session_token,
                drive_folder_id=res["folder_id"],
                drive_folder_url=res["folder_url"],
                drive_composite_file_id=res.get("composite_file_id") or existing_comp_id or None,
                drive_composite_filename=res.get("composite_file_name") or None,
                drive_video_file_id=res.get("video_file_id") or None,
                drive_video_filename=res.get("video_file_name") or None,
                append_original_files=res.get("original_files") or None,
                drive_upload_status="uploaded",
            )
            _broadcast_event("booth_sessions_updated", {"session_token": session_token})
            _broadcast_event("print_queue_updated")
        elif not existing_comp_id:
            set_booth_session_drive(session_token=session_token, drive_upload_status="failed")
            _broadcast_event("print_queue_updated")
            drv_log.warning("Google Drive upload returned incomplete result for session %s; marked failed.", session_token)
    except Exception as exc:
        if not existing_comp_id:
            try:
                set_booth_session_drive(session_token=session_token, drive_upload_status="failed")
            except Exception:
                pass
        drv_log.warning("Background session Drive archive failed (%s): %s", session_token, exc)


# Global single-slot semaphore protecting Render Free 512MB RAM:
# Ensures AT MOST ONE heavy background media job (video encode/upload OR raw photo upload) runs at a time!
_HEAVY_MEDIA_SEMAPHORE = threading.Semaphore(1)


def _upload_session_video_to_drive_bg(
    session_token: str,
    video_path: Path,
    ext: str,
    mime_type: str,
) -> None:
    """
    Serialized background upload of MediaRecorder video (`> 0 bytes`):
    1. PRIMARY: Cloudinary (`photobooth/exports/{token}/video`, `resource_type='video'`, NO eager) -> commit `cloudinary_video_url`.
    2. FALLBACK ONLY (if Cloudinary unconfigured/failed): Google Drive -> commit `drive_video_file_id`.
    Runs under `_HEAVY_MEDIA_SEMAPHORE`, deletes local temp file after Cloudinary upload, and calls gc.collect().
    """
    drv_log = logging.getLogger("photobooth.video_bg")
    if not video_path or not video_path.exists():
        return
    try:
        if video_path.stat().st_size <= 0:
            return
    except OSError:
        return

    uploaded_cloud = False
    with _HEAVY_MEDIA_SEMAPHORE:
        try:
            bs = get_booth_session(session_token)
            if not bs:
                return
            sess_code = format_session_code(session_token)
            raw_vid = video_path.read_bytes()
            if not raw_vid:
                return

            # 1. Primary: Cloudinary video CDN (isolated per token, overwrite=False, no eager transformations)
            if is_cloudinary_configured() and not (bs.get("cloudinary_video_url") or "").strip():
                try:
                    cv = upload_video_mp4_to_cloudinary(
                        raw_vid,
                        session_token,
                        session_code=sess_code,
                        session_token=session_token,
                    )
                    if cv and cv.get("secure_url"):
                        set_booth_session_cloudinary(
                            session_token=session_token,
                            cloudinary_video_url=cv["secure_url"],
                            cloudinary_video_public_id=cv.get("public_id") or None,
                            video_status="ready",
                        )
                        update_booth_session_media(
                            session_token=session_token,
                            process_video_url=cv["secure_url"],
                            video_status="ready",
                        )
                        uploaded_cloud = True
                        _broadcast_event("booth_sessions_updated", {"session_token": session_token, "media_ready": True})
                except Exception as exc:
                    drv_log.warning("Background Cloudinary video upload failed (%s), falling back to Drive: %s", session_token, exc)

            # 2. Secondary / Fallback ONLY when Cloudinary did not succeed (prevents RAM/IO duplication on 512MB Render Free)
            if not uploaded_cloud and is_google_drive_configured():
                grp = f"{bs.get('customer_class') or ''} {bs.get('customer_name') or ''}".strip() or "Khach"
                res = upload_single_file_to_drive(
                    session_code=sess_code,
                    group_name=grp,
                    file_type="video",
                    file_bytes=raw_vid,
                    ext=ext,
                    mime_type=mime_type,
                    customer_class=bs.get("customer_class") or "",
                    existing_folder_id=bs.get("drive_folder_id") or "",
                    share_public=True,
                )
                if res and res.get("file_id"):
                    set_booth_session_drive(
                        session_token=session_token,
                        drive_folder_id=res.get("folder_id") or None,
                        drive_folder_url=res.get("folder_url") or None,
                        drive_video_file_id=res["file_id"],
                        drive_video_filename=res.get("filename") or f"{sess_code}_video.{ext}",
                    )
        except Exception as exc:
            drv_log.warning("Background MediaRecorder video upload failed (%s): %s", session_token, exc)
        finally:
            if uploaded_cloud:
                try:
                    video_path.unlink(missing_ok=True)
                except Exception:
                    pass
            gc.collect()


MAX_SESSION_VIDEO_UPLOAD_BYTES = 35 * 1024 * 1024  # 35 MB safety cap


@app.post("/api/sessions/{token}/upload-video")
async def api_upload_session_video(
    token: str,
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(None),
    no_video: bool = Form(False),
):
    """
    Receive client MediaRecorder video (MP4 preferred for iOS Safari, WebM fallback).
    Streams chunks to disk (never buffers full video in RAM), verifies size > 0 bytes,
    persists video_status='ready' (or 'no_video'), and archives to Google Drive in background.
    """
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thao tác trên phiên chụp này.")

    if no_video or file is None:
        # Only mark no_video if session does not already have a valid video
        if not bs.get("drive_video_file_id") and not _is_valid_video_local_file(bs.get("process_video_filename") or ""):
            update_booth_session_media(session_token=token, video_status="no_video")
        return {"ok": True, "video_status": "no_video"}

    raw_ctype = (file.content_type or "").split(";")[0].strip().lower()
    raw_name = (file.filename or "").lower()
    if "mp4" in raw_ctype or raw_name.endswith(".mp4"):
        ext, mime = "mp4", "video/mp4"
    elif "webm" in raw_ctype or raw_name.endswith(".webm"):
        ext, mime = "webm", "video/webm"
    else:
        ext, mime = "mp4", "video/mp4"

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_tok = re.sub(r"[^a-zA-Z0-9_-]", "", token)[:32] or uuid.uuid4().hex[:10]
    fname = f"session_video_{safe_tok}.{ext}"
    dest = (EXPORTS_DIR / fname).resolve()
    if dest.parent != EXPORTS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Tên file video không hợp lệ.")

    total_written = 0
    try:
        with dest.open("wb") as out_f:
            while True:
                chunk = await file.read(262144)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > MAX_SESSION_VIDEO_UPLOAD_BYTES:
                    out_f.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="File video vượt quá giới hạn 35MB.")
                out_f.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Lỗi lưu video: {exc}")

    if total_written <= 0:
        dest.unlink(missing_ok=True)
        update_booth_session_media(session_token=token, video_status="no_video")
        return {"ok": False, "video_status": "no_video", "detail": "File video rỗng (0 byte)."}

    has_ffmpeg = bool(resolve_ffmpeg_exe())
    is_already_completed = (bs.get("status") or "").strip().lower() == "completed"

    if has_ffmpeg and not is_already_completed:
        # Keep the recorded MediaRecorder video on disk so `_finalize_session_media_bg` Phase 2
        # transforms it into a Mall PTB standard .mp4 (2.5x timelapse + vertical 720x960 + flash + 1.45s composite outro)
        # AFTER Phase 1 raw photos finish uploading! Avoids premature raw .webm upload & semaphore contention.
        update_booth_session_media(
            session_token=token,
            process_video_filename=fname,
            video_status="processing",
        )
        return {
            "ok": True,
            "video_status": "processing",
            "filename": fname,
            "size_bytes": total_written,
            "mime_type": mime,
            "deferred_ptb_transcode": True,
            "video_stream_url": f"/api/exports/{token}/video",
            "video_download_url": f"/api/exports/{token}/video?download=1",
        }

    update_booth_session_media(
        session_token=token,
        process_video_url=f"/api/exports/{token}/video",
        process_video_filename=fname,
        video_status="ready",
    )
    background_tasks.add_task(_upload_session_video_to_drive_bg, token, dest, ext, mime)
    return {
        "ok": True,
        "video_status": "ready",
        "filename": fname,
        "size_bytes": total_written,
        "mime_type": mime,
        "video_stream_url": f"/api/exports/{token}/video",
        "video_download_url": f"/api/exports/{token}/video?download=1",
    }


def _finalize_session_media_bg(
    *,
    session_token: str,
    export_id: str,
    output_path: Path,
    print_sheet_path: Optional[Path],
    photo_paths: List[Path],
    frame_name: str,
    photo_filter: str,
    footer_text: str,
    customer_class: str,
    customer_name: str,
    lossless_png_bytes: bytes,
    paired_strip_png_bytes: Optional[bytes],
) -> None:
    """
    Memory-safe, strictly serialized background media finalizer (Render Free 512MB):
    Uses `_HEAVY_MEDIA_SEMAPHORE` so AT MOST ONE heavy task runs at a time (never overlaps raw uploads + FFmpeg!).
    - PHASE 1 (HIGHEST PRIORITY): Upload ALL N raw photos sequentially (`max_workers=1`) and commit
      `raw_image_urls` progressively to PostgreSQL after EACH photo (`1/N, 2/N, ...`), ending with `raw_upload_status="done"`.
      Guaranteed to complete & persist even if Phase 2 video encoding fails!
    - PHASE 2 (ISOLATED): Encode Mall PTB standard `.mp4` (`2.5x` timelapse or crisp flash slideshow + `1.45s` final framed composite outro,
      `libx264 -preset veryfast -pix_fmt yuv420p -movflags +faststart`, `< 10MB`) -> upload to Cloudinary -> commit DB -> delete temp files -> `gc.collect()`.
    """
    bg_log = logging.getLogger("photobooth.media_bg")
    sess_code_bg = format_session_code(session_token)
    lossless_png_path = EXPORTS_DIR / f"photobooth_{export_id}.png"
    composite_outro_path = lossless_png_path if lossless_png_path.exists() else output_path

    with _HEAVY_MEDIA_SEMAPHORE:
        bs_cur = get_booth_session(session_token)
        existing_rec_vid = _is_valid_video_local_file((bs_cur.get("process_video_filename") if bs_cur else "") or "")
        existing_drive_vid = (bs_cur.get("drive_video_file_id") if bs_cur else "") or ""

        cloud_img_url = (bs_cur.get("cloudinary_image_url") if bs_cur else "") or ""
        cloud_img_pid = (bs_cur.get("cloudinary_image_public_id") if bs_cur else "") or ""
        cloud_ps_url = ""
        cloud_gif_url = ""
        cloud_mp4_url = (bs_cur.get("cloudinary_video_url") if bs_cur else "") or ""
        cloud_mp4_pid = (bs_cur.get("cloudinary_video_public_id") if bs_cur else "") or ""

        # =====================================================================
        # PHASE 1 (FIRST PRIORITY): Composite fallback + ALL N Raw Photos (progressive DB commit per photo!)
        # =====================================================================
        try:
            if is_cloudinary_configured():
                if not cloud_img_url:
                    try:
                        if lossless_png_bytes and len(lossless_png_bytes) > MIN_VALID_IMAGE_BYTES:
                            ci = upload_export_image_to_cloudinary(
                                lossless_png_bytes, export_id, session_code=sess_code_bg, session_token=session_token
                            )
                        elif output_path and output_path.exists() and output_path.stat().st_size > MIN_VALID_IMAGE_BYTES:
                            ci = upload_export_image_to_cloudinary(
                                output_path.read_bytes(), export_id, session_code=sess_code_bg, session_token=session_token
                            )
                        else:
                            ci = None
                        if ci and ci.get("secure_url"):
                            cloud_img_url = ci["secure_url"]
                            cloud_img_pid = ci.get("public_id", "")
                            set_booth_session_cloudinary(
                                session_token=session_token,
                                cloudinary_image_url=cloud_img_url,
                                cloudinary_image_public_id=cloud_img_pid or None,
                            )
                            update_db_export_media(
                                export_id=export_id,
                                image_url=cloud_img_url,
                                cloudinary_public_id=cloud_img_pid or None,
                            )
                    except Exception as exc:
                        bg_log.warning("Fallback Cloudinary composite upload failed (%s): %s", session_token, exc)

                try:
                    if print_sheet_path and print_sheet_path.exists() and print_sheet_path.stat().st_size > MIN_VALID_IMAGE_BYTES:
                        cp = upload_export_image_to_cloudinary(
                            print_sheet_path.read_bytes(),
                            f"print2x_{export_id}",
                            session_code=f"{sess_code_bg}_print2x",
                            session_token=session_token,
                        )
                        if cp and cp.get("secure_url"):
                            cloud_ps_url = cp["secure_url"]
                            update_db_export_media(export_id=export_id, print_sheet_url=cloud_ps_url)
                except Exception:
                    pass

                # Upload ALL N raw session photos sequentially (`max_workers=1`) with progressive DB commit after EACH photo!
                existing_raw_list = (bs_cur.get("raw_image_urls") if bs_cur else None) or []
                valid_raw_paths = [p for p in (photo_paths or []) if p and p.exists()]
                if valid_raw_paths and len(existing_raw_list) < len(valid_raw_paths):
                    total_raw = len(valid_raw_paths)
                    set_booth_session_cloudinary(
                        session_token=session_token,
                        raw_upload_status="uploading",
                        raw_total_count=total_raw,
                    )

                    def _on_raw_photo_committed(
                        snapshot: List[Dict[str, Any]], done_count: int, total_count: int
                    ) -> None:
                        set_booth_session_cloudinary(
                            session_token=session_token,
                            raw_image_urls=snapshot,
                            raw_upload_status="uploading" if done_count < total_count else "done",
                            raw_total_count=total_count,
                        )
                        update_db_export_media(
                            export_id=export_id,
                            raw_image_urls=snapshot,
                        )

                    raw_uploaded_bg = upload_raw_photos_batch_to_cloudinary(
                        valid_raw_paths,
                        sess_code_bg,
                        max_workers=1,
                        session_token=session_token,
                        on_item_uploaded=_on_raw_photo_committed,
                    )
                    if raw_uploaded_bg:
                        set_booth_session_cloudinary(
                            session_token=session_token,
                            raw_image_urls=raw_uploaded_bg,
                            raw_upload_status="done",
                            raw_total_count=total_raw,
                        )
                        update_db_export_media(
                            export_id=export_id,
                            raw_image_urls=raw_uploaded_bg,
                        )
                    else:
                        set_booth_session_cloudinary(
                            session_token=session_token,
                            raw_upload_status="done",
                            raw_total_count=total_raw,
                        )
                else:
                    set_booth_session_cloudinary(session_token=session_token, raw_upload_status="done")
            else:
                # Non-Cloudinary local fallback: expose validated local raw photos cleanly via `/api/exports/{token}/raw/{i}`
                valid_raw_paths = [p for p in (photo_paths or []) if p and p.exists()]
                if valid_raw_paths:
                    safe_c = re.sub(r"[^A-Za-z0-9_-]", "", sess_code_bg)[:32] or "PB"
                    local_raw_items = [
                        {
                            "index": idx,
                            "secure_url": f"/api/exports/{session_token}/raw/{idx}",
                            "public_id": "",
                            "filename": f"{safe_c}_raw_{idx}.jpg",
                            "local_name": p.name,
                        }
                        for idx, p in enumerate(valid_raw_paths, start=1)
                    ]
                    set_booth_session_cloudinary(
                        session_token=session_token,
                        raw_image_urls=local_raw_items,
                        raw_upload_status="done",
                        raw_total_count=len(local_raw_items),
                    )
                    update_db_export_media(
                        export_id=export_id,
                        raw_image_urls=local_raw_items,
                    )
                else:
                    set_booth_session_cloudinary(session_token=session_token, raw_upload_status="done")
        except Exception as exc:
            bg_log.warning("Phase 1 raw photos background upload failed (%s): %s", session_token, exc)
            try:
                set_booth_session_cloudinary(session_token=session_token, raw_upload_status="done")
            except Exception:
                pass
        finally:
            try:
                bs_p1 = get_booth_session(session_token)
                if bs_p1 and (bs_p1.get("raw_upload_status") or "").lower() != "done":
                    set_booth_session_cloudinary(session_token=session_token, raw_upload_status="done")
            except Exception:
                pass
            gc.collect()

        # =====================================================================
        # PHASE 2 (ISOLATED): Mall PTB Standard Process Video (.mp4) + Cloudinary upload
        # Any FFmpeg / video failure sets `video_status="failed"` ONLY and NEVER affects raw photos!
        # =====================================================================
        generated_mp4_path: Optional[Path] = None
        generated_gif_path: Optional[Path] = None
        mp4_path: Optional[Path] = None
        gif_path: Optional[Path] = None
        # Refresh existing_rec_vid in case client MediaRecorder finished uploading while Phase 1 ran
        bs_before_vid = get_booth_session(session_token)
        if bs_before_vid:
            cloud_mp4_url = (bs_before_vid.get("cloudinary_video_url") or "") or cloud_mp4_url
            cloud_mp4_pid = (bs_before_vid.get("cloudinary_video_public_id") or "") or cloud_mp4_pid
            latest_rec = _is_valid_video_local_file(bs_before_vid.get("process_video_filename") or "")
            if latest_rec:
                existing_rec_vid = latest_rec

        try:
            if not cloud_mp4_url:
                try:
                    mp4_cand = compose_ptb_process_video_mp4(
                        photo_paths=photo_paths,
                        export_id=export_id,
                        composite_path=composite_outro_path if (composite_outro_path and composite_outro_path.exists()) else None,
                        source_video_path=existing_rec_vid if (existing_rec_vid and existing_rec_vid.suffix.lower() in (".mp4", ".webm")) else None,
                        photo_filter=photo_filter,
                        footer_text=footer_text,
                    )
                    if mp4_cand and mp4_cand.exists() and mp4_cand.stat().st_size > 0:
                        mp4_path = mp4_cand
                        generated_mp4_path = mp4_cand
                except Exception as exc:
                    bg_log.warning("Background Mall PTB MP4 generation failed (%s): %s", session_token, exc)

                # Fallback 1: If FFmpeg unavailable/failed, keep valid pre-recorded client video as-is
                if not mp4_path and existing_rec_vid and existing_rec_vid.exists() and existing_rec_vid.stat().st_size > 0:
                    if existing_rec_vid.suffix.lower() in (".mp4", ".webm"):
                        mp4_path = existing_rec_vid

                # Fallback 2: Compact Boomerang GIF ONLY when no MP4/WebM is available
                if not mp4_path:
                    try:
                        gif_cand = compose_boomerang_gif(
                            photo_paths=photo_paths,
                            export_id=export_id,
                            photo_filter=photo_filter,
                            footer_text=footer_text,
                            frame_name=frame_name or "PHOTOBOOTH",
                        )
                        if gif_cand and gif_cand.exists() and gif_cand.stat().st_size > 0:
                            gif_path = gif_cand
                            generated_gif_path = gif_cand
                    except Exception as exc:
                        bg_log.warning("Background GIF fallback failed (%s): %s", session_token, exc)

            if is_cloudinary_configured():
                if not cloud_mp4_url and mp4_path and mp4_path.exists() and mp4_path.stat().st_size > 0 and mp4_path.suffix.lower() in (".mp4", ".webm"):
                    try:
                        cm = upload_video_mp4_to_cloudinary(
                            mp4_path.read_bytes(), f"exp_{export_id}", session_code=sess_code_bg, session_token=session_token
                        )
                        if cm and cm.get("secure_url"):
                            cloud_mp4_url = cm["secure_url"]
                            cloud_mp4_pid = cm.get("public_id", "")
                    except Exception as exc:
                        bg_log.warning("Cloudinary MP4 upload failed (%s): %s", session_token, exc)
                if not cloud_mp4_url and gif_path and gif_path.exists() and gif_path.stat().st_size > 0:
                    try:
                        cg = upload_export_gif_to_cloudinary(
                            gif_path.read_bytes(), export_id, session_code=sess_code_bg, session_token=session_token
                        )
                        if cg and cg.get("secure_url"):
                            cloud_gif_url = cg["secure_url"]
                    except Exception as exc:
                        bg_log.warning("Cloudinary GIF upload failed (%s): %s", session_token, exc)

            has_valid_mp4_or_webm = bool(cloud_mp4_url or (mp4_path and mp4_path.exists() and mp4_path.stat().st_size > 0))
            has_valid_gif = bool(cloud_gif_url or (gif_path and gif_path.exists() and gif_path.stat().st_size > 0))
            final_mp4_url = cloud_mp4_url or (f"/api/exports/{session_token}/video" if (mp4_path and mp4_path.exists() and mp4_path.stat().st_size > 0) else "")
            final_gif_url = cloud_gif_url or (f"/exports/{gif_path.name}" if (gif_path and gif_path.exists() and gif_path.stat().st_size > 0) else "")
            process_video_url = final_mp4_url or final_gif_url
            process_video_fname = (
                mp4_path.name if (mp4_path and mp4_path.exists() and mp4_path.stat().st_size > 0)
                else (gif_path.name if (gif_path and gif_path.exists() and gif_path.stat().st_size > 0) else "")
            )
            resolved_vid_status = "ready" if (has_valid_mp4_or_webm or has_valid_gif or existing_drive_vid) else "failed"

            try:
                set_booth_session_cloudinary(
                    session_token=session_token,
                    cloudinary_image_url=cloud_img_url or None,
                    cloudinary_image_public_id=cloud_img_pid or None,
                    cloudinary_video_url=(cloud_mp4_url or cloud_gif_url) or None,
                    cloudinary_video_public_id=cloud_mp4_pid or None,
                    video_status=resolved_vid_status,
                )
                update_db_export_media(
                    export_id=export_id,
                    image_url=cloud_img_url or None,
                    cloudinary_public_id=cloud_img_pid or None,
                    print_sheet_url=cloud_ps_url or None,
                    gif_filename=gif_path.name if (gif_path and gif_path.exists() and gif_path.stat().st_size > 0) else None,
                    gif_url=cloud_gif_url or None,
                    mp4_filename=mp4_path.name if (mp4_path and mp4_path.exists() and mp4_path.stat().st_size > 0) else None,
                    mp4_url=cloud_mp4_url or None,
                )
                update_booth_session_media(
                    session_token=session_token,
                    result_image_url=cloud_img_url or None,
                    process_video_url=process_video_url or None,
                    process_video_filename=process_video_fname or None,
                    video_status=resolved_vid_status,
                )
                _broadcast_event("booth_sessions_updated", {"session_token": session_token, "media_ready": True})
            except Exception as exc:
                bg_log.warning("Background video DB update failed (%s): %s", session_token, exc)
        except Exception as exc:
            bg_log.warning("Phase 2 video pipeline crashed cleanly (%s): %s", session_token, exc)
            try:
                set_booth_session_cloudinary(session_token=session_token, video_status="failed")
            except Exception:
                pass
        finally:
            # Clean up temporary generated video/GIF/raw-recording files once safely persisted to Cloudinary
            if cloud_mp4_url:
                for p_clean in (generated_mp4_path, existing_rec_vid):
                    if p_clean and p_clean.exists():
                        try:
                            p_clean.unlink(missing_ok=True)
                        except Exception:
                            pass
            elif generated_mp4_path and generated_mp4_path.exists() and existing_rec_vid and existing_rec_vid != generated_mp4_path:
                # Local mode: remove superseded raw MediaRecorder source once Mall PTB .mp4 is ready
                try:
                    existing_rec_vid.unlink(missing_ok=True)
                except Exception:
                    pass
            if cloud_gif_url and generated_gif_path and generated_gif_path.exists():
                try:
                    generated_gif_path.unlink(missing_ok=True)
                except Exception:
                    pass
            gc.collect()

        # Detach Google Drive completely when Cloudinary already holds the composite image (keeps Render 512MB fast!)
        if not cloud_img_url and is_google_drive_configured():
            video_bg_path = None
            if not existing_drive_vid:
                video_bg_path = mp4_path if (mp4_path and mp4_path.exists()) else (gif_path if (gif_path and gif_path.exists()) else None)
            _archive_session_to_drive_bg(
                session_token=session_token,
                customer_class=customer_class,
                customer_name=customer_name,
                lossless_png_bytes=lossless_png_bytes,
                paired_strip_png_bytes=paired_strip_png_bytes,
                process_video_path=video_bg_path,
                original_photo_paths=photo_paths,
            )
        gc.collect()


@app.post("/api/sessions/{token}/complete")
async def api_complete_booth_session(
    token: str,
    payload: CompleteSessionPayload,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Compose 300 DPI framed photo (strict ImageOps.fit cover crop + Korean filter) + process video + 24h QR."""
    user = _get_session_user(request)
    admin = _get_session_admin(request)
    if not user and not admin:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập.")
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp này.")
    if not _can_access_booth_session(bs, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thao tác trên phiên chụp này.")

    frame = get_db_frame(payload.frame_id)
    if not frame:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khung đã chọn.")

    pricing_on = get_pricing_enabled()
    watermark_on = get_free_watermark_enabled()
    orig_frame_price = max(0, int(frame.get("price") or 0))
    effective_frame_price = orig_frame_price if pricing_on else 0
    actor = user or admin
    actor_uid = str(actor["id"])
    # STRICT TOKEN ISOLATION: Always prefer the folder bound to THIS session token (`bs["photo_folder_id"]`)
    # so a stale client `session_id` from a previous customer can NEVER hijack this session's photos!
    bound_folder = (bs.get("photo_folder_id") or "").strip()
    cand_payload_folder = (payload.session_id or "").strip()
    if bound_folder and (HOT_FOLDER_DIR / bound_folder).exists() and any((HOT_FOLDER_DIR / bound_folder).iterdir()):
        source_folder = bound_folder
    else:
        source_folder = (cand_payload_folder or bound_folder or f"Booth_{token}").strip()

    if not _can_read_session(source_folder, user, admin):
        raise HTTPException(status_code=403, detail="Bạn không có quyền xuất ảnh từ thư mục chụp này.")

    # Strict Anti-Bypass Guards when Paid Mode is ON:
    # 1. Shoot session MUST be paid before completing/exporting (cannot bypass Screen 5 by calling /complete directly).
    if pricing_on and (bs.get("status") in ("created", "package_selected") or not bs.get("paid_at")):
        raise HTTPException(
            status_code=402,
            detail="Phiên chụp chưa được thanh toán. Vui lòng hoàn tất thanh toán gói chụp trước khi xuất ảnh!",
        )
    # 2. If chosen frame has price > 0, a verified paid FR... order MUST exist!
    if pricing_on and effective_frame_price > 0:
        paid = has_paid_order(actor_uid, frame["id"], source_folder, payload.order_code)
        if not paid:
            raise HTTPException(
                status_code=402,
                detail="Khung trả phí này chưa được thanh toán. Vui lòng quét mã VietQR để mở khóa khung!",
            )

    add_watermark = bool(watermark_on and effective_frame_price == 0)

    needed = len(frame.get("slots", []))
    # HARD PACKAGE <-> FRAME SLOT BINDING: Block mismatched slot counts (e.g. 3-shot package cannot use a 4-slot frame!)
    if bs.get("package_id"):
        pkg_meta = get_db_package(bs["package_id"])
        req_slots = int((pkg_meta or {}).get("shot_count") or 0)
        if req_slots > 0 and needed != req_slots:
            raise HTTPException(
                status_code=400,
                detail=f"Gói chụp của bạn yêu cầu đúng {req_slots} ảnh, không thể ghép vào khung {needed} ô! Vui lòng chọn đúng khung {req_slots} ô hoặc đổi gói chụp.",
            )

    chosen_photo_names = _resolve_selected_slot_photo_names(
        needed=needed,
        photos=payload.photos,
        selected_photo_ids=payload.selected_photo_ids,
        selected_photo_indices=payload.selected_photo_indices,
        all_photos=payload.all_photos,
    )

    existing_raw_items = bs.get("raw_image_urls") if isinstance(bs.get("raw_image_urls"), list) else None
    photo_paths: List[Path] = []
    for fname in chosen_photo_names:
        resolved = await asyncio.to_thread(
            _resolve_or_materialize_photo_path,
            source_folder,
            fname,
            payload.photo_data_urls,
            payload.photo_urls,
            existing_raw_items,
        )
        if not resolved:
            raise HTTPException(
                status_code=410,
                detail=f"Ảnh tạm ({fname}) đã hết hạn trên máy chủ do hệ thống vừa khởi động lại — vui lòng chụp hoặc tải ảnh lại giúp mình nhé!",
                headers={"X-Photo-Fallback-Needed": "1"},
            )
        photo_paths.append(resolved)

    target_w = int(frame.get("width") or frame.get("output_width") or 1200)
    target_h = int(frame.get("height") or frame.get("output_height") or 1800)
    is_strip = frame.get("format_type") == "strip_2x6" or target_w <= 700
    fmt_type = "strip_2x6" if is_strip else "sheet_4x6"

    rendered = await asyncio.to_thread(
        _render_and_upload_export_sync,
        photo_paths=photo_paths,
        frame=frame,
        photo_filter=payload.filter,
        footer_text=payload.footer_text,
        footer_color=payload.footer_color,
        footer_bg_mode=payload.footer_bg_mode,
        footer_x=payload.footer_x,
        footer_y=payload.footer_y,
        footer_scale=payload.footer_scale,
        footer_rotation=payload.footer_rotation,
        stickers=[s.model_dump() for s in payload.stickers],
        slot_crops=[c.model_dump() for c in payload.slot_crops],
        add_watermark=add_watermark,
        target_w=target_w,
        target_h=target_h,
        is_strip=is_strip,
        always_mp4=True,
        defer_heavy_media=True,
    )
    export_id = rendered["export_id"]
    output_path = rendered["output_path"]
    print_sheet_path = rendered["print_sheet_path"]
    gif_path = rendered["gif_path"]
    mp4_path = rendered["mp4_path"]
    cloud_img_url = rendered["cloud_img_url"]
    cloud_img_pid = rendered["cloud_img_pid"]
    cloud_ps_url = rendered["cloud_ps_url"]
    cloud_gif_url = rendered["cloud_gif_url"]
    cloud_mp4_url = rendered["cloud_mp4_url"]

    final_img_url = cloud_img_url or f"/exports/{output_path.name}"
    proxy_img_url = f"/api/exports/{token}/image"
    final_mp4_url = cloud_mp4_url or (f"/exports/{mp4_path.name}" if (mp4_path and mp4_path.exists()) else "")
    final_gif_url = cloud_gif_url or (f"/exports/{gif_path.name}" if (gif_path and gif_path.exists()) else "")
    process_video_url = final_mp4_url or final_gif_url
    process_video_fname = (
        mp4_path.name if (mp4_path and mp4_path.exists()) else (gif_path.name if (gif_path and gif_path.exists()) else "")
    )

    register_export(
        export_id=export_id,
        filename=output_path.name,
        gif_filename=gif_path.name if gif_path else None,
        mp4_filename=mp4_path.name if mp4_path else None,
        frame_name=frame["name"],
        session_id=source_folder,
        user_id=actor_uid,
        user_email=actor.get("email") or actor.get("identifier", ""),
        user_name=actor.get("name", ""),
        footer_text=payload.footer_text,
    )
    save_db_export(
        export_id=export_id,
        filename=output_path.name,
        image_url=final_img_url,
        cloudinary_public_id=cloud_img_pid,
        gif_filename=gif_path.name if gif_path else "",
        gif_url=cloud_gif_url,
        mp4_filename=mp4_path.name if mp4_path else "",
        mp4_url=cloud_mp4_url,
        print_sheet_filename=print_sheet_path.name if print_sheet_path else "",
        print_sheet_url=cloud_ps_url,
        frame_id=frame["id"],
        frame_name=frame["name"],
        session_id=source_folder,
        user_id=actor_uid,
        user_email=actor.get("email") or actor.get("identifier", ""),
        user_name=actor.get("name", ""),
        footer_text=payload.footer_text,
    )

    # Preserve any MediaRecorder video already uploaded during Screen 6 camera capture
    if not process_video_fname and bs.get("process_video_filename"):
        existing_vid_p = _is_valid_video_local_file(bs.get("process_video_filename") or "")
        if existing_vid_p:
            process_video_fname = existing_vid_p.name
            process_video_url = f"/api/exports/{token}/video"
    elif not process_video_url and bs.get("drive_video_file_id"):
        process_video_url = f"/api/exports/{token}/video"

    completed_bs = complete_booth_session(
        session_token=token,
        frame_id=frame["id"],
        filter_preset=payload.filter,
        export_id=export_id,
        result_image_url=final_img_url,
        result_filename=output_path.name,
        process_video_url=process_video_url,
        process_video_filename=process_video_fname,
        format_type=fmt_type,
        result_width=target_w,
        result_height=target_h,
        footer_text=payload.footer_text,
        expires_hours=24,
    )

    # Prepare & validate lossless 300 DPI PNG bytes (PIL + magic bytes + > 1024B) BEFORE persisting!
    lossless_png_path = EXPORTS_DIR / f"photobooth_{export_id}.png"
    lossless_png_bytes = (
        lossless_png_path.read_bytes()
        if lossless_png_path.exists()
        else render_lossless_300dpi_png_bytes(output_path.read_bytes(), dpi=300)
    )
    if not _validate_image_bytes_strict(lossless_png_bytes):
        raise HTTPException(status_code=500, detail="Ảnh ghép xuất ra không hợp lệ (file rỗng hoặc sai định dạng PNG).")

    # Collect ALL raw photos of this session (e.g. all 10 captured shots even for an 8-slot frame)
    all_raw_paths = await asyncio.to_thread(
        _collect_all_session_raw_paths,
        source_folder,
        photo_paths,
        payload.all_photos,
        payload.photo_data_urls,
        payload.photo_urls,
    )

    # PRIMARY STORE (HOT PATH): Upload ONLY the composite `_final.png` to Cloudinary (`photobooth/exports/{token}/final`, overwrite=False)
    # & commit to PostgreSQL so `/complete` returns QR in < 10s!
    # Raw photos (Phase 1) + Mall PTB Video (Phase 2) run sequentially in BackgroundTasks (non-blocking).
    sess_code_now = format_session_code(token)
    raw_expected_total = len(all_raw_paths or photo_paths)
    init_raw_status = "uploading" if raw_expected_total > 0 else "done"
    has_final_cloud_vid = bool((completed_bs.get("cloudinary_video_url") or "").strip())
    init_vid_status = "ready" if has_final_cloud_vid else "uploading"

    primary_cloud_img_url = ""
    primary_cloud_img_pid = ""
    if is_cloudinary_configured():
        try:
            cl_up = await asyncio.wait_for(
                asyncio.to_thread(
                    upload_export_image_to_cloudinary,
                    lossless_png_bytes,
                    export_id,
                    sess_code_now,
                    token,
                ),
                timeout=25.0,
            )
            if cl_up and cl_up.get("secure_url"):
                primary_cloud_img_url = cl_up["secure_url"]
                primary_cloud_img_pid = cl_up.get("public_id") or ""
                updated_after_cl = set_booth_session_cloudinary(
                    session_token=token,
                    cloudinary_image_url=primary_cloud_img_url,
                    cloudinary_image_public_id=primary_cloud_img_pid or None,
                    raw_upload_status=init_raw_status,
                    raw_total_count=raw_expected_total,
                    video_status=init_vid_status,
                )
                if updated_after_cl:
                    completed_bs = updated_after_cl
                update_db_export_media(
                    export_id=export_id,
                    image_url=primary_cloud_img_url,
                    cloudinary_public_id=primary_cloud_img_pid or None,
                )
        except Exception as exc:
            logging.getLogger("photobooth.cloudinary").warning(
                "Primary Cloudinary composite upload failed (%s), falling back to Google Drive: %s", token, exc
            )

    if not primary_cloud_img_url:
        # Ensure `raw_upload_status`, `raw_total_count`, and `video_status` are always persisted before returning QR!
        updated_init = set_booth_session_cloudinary(
            session_token=token,
            raw_upload_status=init_raw_status,
            raw_total_count=raw_expected_total,
            video_status=init_vid_status,
        )
        if updated_init:
            completed_bs = updated_init

    # FALLBACK STORE (ONLY when Cloudinary is unconfigured or failed): persist composite PNG to Google Drive!
    if not primary_cloud_img_url and is_google_drive_configured():
        try:
            grp_now = f"{completed_bs.get('customer_class') or ''} {completed_bs.get('customer_name') or (actor.get('name') or '')}".strip() or "Khach"
            drv_up = await asyncio.wait_for(
                asyncio.to_thread(
                    upload_single_file_to_drive,
                    session_code=sess_code_now,
                    group_name=grp_now,
                    file_type="final",
                    file_bytes=lossless_png_bytes,
                    ext="png",
                    mime_type="image/png",
                    customer_class=completed_bs.get("customer_class") or "",
                    existing_folder_id=completed_bs.get("drive_folder_id") or "",
                    share_public=True,
                ),
                timeout=12.0,
            )
            if drv_up and drv_up.get("file_id"):
                updated_after_drv = set_booth_session_drive(
                    session_token=token,
                    drive_folder_id=drv_up.get("folder_id") or None,
                    drive_folder_url=drv_up.get("folder_url") or None,
                    drive_composite_file_id=drv_up["file_id"],
                    drive_composite_filename=drv_up.get("filename") or f"{sess_code_now}_final.png",
                    drive_upload_status="uploaded",
                )
                if updated_after_drv:
                    completed_bs = updated_after_drv
        except Exception as exc:
            logging.getLogger("photobooth.google_drive").warning(
                "Immediate Drive composite fallback deferred to background retry (%s): %s", token, exc
            )

    _maybe_schedule_cloudinary_cleanup(background_tasks)

    has_upfront_print = bool(
        completed_bs.get("print_package_id")
        and (completed_bs.get("print_paid") or not pricing_on)
    )
    paired_strip_bytes = (
        render_paired_strip_png_bytes(lossless_png_bytes, dpi=300)
        if (is_strip and has_upfront_print)
        else None
    )
    # Only re-upload composite PNG in background if immediate upload above didn't finish yet
    bg_composite_bytes = b"" if completed_bs.get("drive_composite_file_id") else lossless_png_bytes
    background_tasks.add_task(
        _finalize_session_media_bg,
        session_token=token,
        export_id=export_id,
        output_path=output_path,
        print_sheet_path=print_sheet_path,
        photo_paths=all_raw_paths or photo_paths,
        frame_name=frame.get("name", "PHOTOBOOTH"),
        photo_filter=payload.filter,
        footer_text=payload.footer_text,
        customer_class=completed_bs.get("customer_class") or "",
        customer_name=completed_bs.get("customer_name") or (actor.get("name") or ""),
        lossless_png_bytes=bg_composite_bytes,
        paired_strip_png_bytes=paired_strip_bytes,
    )

    # Auto-enqueue into Admin Print Queue immediately if customer pre-selected & paid (or Free/Bypass Mode)
    auto_print_job = get_pending_print_job_for_session(token, ready_only=True)
    if has_upfront_print and not auto_print_job:
        upfront_pp = get_db_print_package(completed_bs["print_package_id"])
        copies_up = max(1, min(20, int((upfront_pp or {}).get("copies") or 1)))
        auto_print_job = create_print_job(
            session_token=token,
            image_url=primary_cloud_img_url or proxy_img_url,
            filename=lossless_png_path.name if lossless_png_path.exists() else output_path.name,
            format_type=fmt_type,
            copies=copies_up,
            print_package_id=completed_bs["print_package_id"],
            price=int(completed_bs.get("print_price") or 0) if pricing_on else 0,
            order_code=completed_bs.get("order_code") or "",
            payment_status="paid" if pricing_on else "free_mode",
        )
        enriched_auto_pj = _enrich_print_job(auto_print_job)
        _broadcast_event(
            "print_queue_updated",
            {
                "notify": True,
                "job_id": auto_print_job["id"],
                "print_code": auto_print_job["print_code"],
                "session_code": enriched_auto_pj["session_code"],
                "order_code": enriched_auto_pj.get("order_code") or "",
                "copies": enriched_auto_pj["copies"],
                "customer_label": enriched_auto_pj["customer_label"],
                "drive_file_name": enriched_auto_pj["drive_file_name"],
                "payment_status": enriched_auto_pj["payment_status"],
            },
        )

    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    qr_page_url = f"{base_url}/d/{token}"
    _broadcast_event("booth_sessions_updated", {"session_token": token})

    resp_img_url = primary_cloud_img_url or proxy_img_url
    resp_dl_url = (
        build_cloudinary_attachment_url(primary_cloud_img_url, sess_code_now)
        if primary_cloud_img_url
        else f"/api/exports/{token}/download"
    )
    resp_vid_stream = (completed_bs.get("cloudinary_video_url") or "") or (process_video_url or None)
    resp_vid_dl = (
        build_cloudinary_attachment_url(completed_bs["cloudinary_video_url"], f"{sess_code_now}_video")
        if completed_bs.get("cloudinary_video_url")
        else (f"/api/exports/{token}/video?download=1" if final_mp4_url else (f"/api/exports/{token}/gif?download=1" if final_gif_url else None))
    )

    return {
        "ok": True,
        "session_token": token,
        "session_code": sess_code_now,
        "session": _enrich_booth_session(completed_bs, base_url),
        "print_job": auto_print_job,
        "export_id": token,
        "frame_name": frame["name"],
        "footer_text": payload.footer_text,
        "created_at": completed_bs.get("completed_at", ""),
        "expires_at": completed_bs.get("expires_at", ""),
        "cloudinary_image_url": primary_cloud_img_url,
        "cloudinary_video_url": completed_bs.get("cloudinary_video_url") or "",
        "raw_image_urls": _format_raw_image_urls_for_client(
            completed_bs.get("raw_image_urls") or [],
            sess_code_now,
        ),
        "raw_upload_status": completed_bs.get("raw_upload_status") or ("uploading" if (all_raw_paths and is_cloudinary_configured()) else "done"),
        "raw_photos_processing": (completed_bs.get("raw_upload_status") == "uploading"),
        "image_url": resp_img_url,
        "download_url": resp_dl_url,
        "download_filename": f"{sess_code_now}.png",
        "print_sheet_url": cloud_ps_url or (f"/exports/{print_sheet_path.name}" if print_sheet_path else None),
        "print_sheet_download_url": f"/api/exports/{token}/print-sheet" if print_sheet_path else None,
        "gif_url": final_gif_url or None,
        "gif_download_url": f"/api/exports/{token}/gif?download=1" if final_gif_url else None,
        "mp4_url": resp_vid_stream if (completed_bs.get("cloudinary_video_url") or final_mp4_url) else None,
        "mp4_download_url": resp_vid_dl if (completed_bs.get("cloudinary_video_url") or final_mp4_url) else None,
        "process_video_url": resp_vid_stream,
        "video_processing": not bool(resp_vid_stream),
        "process_video_download_url": resp_vid_dl,
        "qr_url": qr_page_url,
        "qr_data_uri": generate_qr_data_uri(qr_page_url),
        "width": target_w,
        "height": target_h,
        "format_type": fmt_type,
        "dpi": 300,
    }


# ---------- Batch Print Queue & Pay-to-Print (`print_jobs`) ----------

def _strip_cloudinary_transforms(url: str) -> str:
    """Ensure Cloudinary download fetches the ORIGINAL lossless asset (strip q_auto / f_auto transforms)."""
    if not url or "res.cloudinary.com" not in url or "/upload/" not in url:
        return url
    prefix, rest = url.split("/upload/", 1)
    parts = rest.split("/")
    if parts and any(k in parts[0] for k in ("q_", "f_", "w_", "h_", "c_", "fl_")):
        rest = "/".join(parts[1:])
    return f"{prefix}/upload/{rest}"


def _build_cloudinary_thumb_url(url: str, width: int = 360) -> str:
    """Build lightweight Cloudinary CDN thumbnail (`w_360,f_auto,q_auto`) without touching Render RAM."""
    u = (url or "").strip()
    if not _is_cloudinary_cdn_url(u) or "/upload/" not in u:
        return u
    clean = _strip_cloudinary_transforms(u)
    return clean.replace("/upload/", f"/upload/w_{int(width)},f_auto,q_auto/", 1)


async def _fetch_print_job_image_bytes(job: Dict[str, Any]) -> bytes:
    """
    Fetch validated lossless image bytes for Batch Print Queue (single PNG & batch ZIP):
    Priority: (1) Local PNG/JPG > 1024B -> (2) Cloudinary `secure_url` (PRIMARY) -> (3) Google Drive fallback.
    Validates PNG/JPEG magic bytes so corrupt/HTML/0-byte payloads NEVER enter print PNG/ZIP!
    """
    # 1. Prefer 100% lossless local PNG master if still on local disk
    fname = (job.get("filename") or "").strip()
    if fname:
        base_name = Path(fname).name
        for cand_name in (Path(base_name).with_suffix(".png").name, base_name):
            p = (EXPORTS_DIR / cand_name).resolve()
            if p.parent == EXPORTS_DIR.resolve() and p.exists():
                raw = p.read_bytes()
                if detect_valid_image_magic(raw):
                    return raw

    url = (job.get("image_url") or "").strip()
    if url.startswith("/exports/"):
        base_name = Path(url).name
        for cand_name in (Path(base_name).with_suffix(".png").name, base_name):
            p = (EXPORTS_DIR / cand_name).resolve()
            if p.parent == EXPORTS_DIR.resolve() and p.exists():
                raw = p.read_bytes()
                if detect_valid_image_magic(raw):
                    return raw

    bs = get_booth_session(job.get("session_token") or "")
    rec = get_db_export(bs["export_id"]) if (bs and bs.get("export_id")) else None

    # 2. PRIMARY: Direct Cloudinary CDN original lossless URL (zero Drive dependency!)
    cloud_url = ""
    for cand_url in (
        (bs.get("cloudinary_image_url") if bs else ""),
        url,
        (rec.get("image_url") if rec else ""),
        (bs.get("result_image_url") if bs else ""),
    ):
        if _is_cloudinary_cdn_url(cand_url):
            cloud_url = cand_url.strip()
            break
    if cloud_url:
        clean_url = _strip_cloudinary_transforms(cloud_url)
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(clean_url)
            resp.raise_for_status()
            if detect_valid_image_magic(resp.content):
                return resp.content

    # 3. FALLBACK: Google Drive Service Account (for legacy print jobs saved before Cloudinary)
    drive_fid = (job.get("drive_file_id") or "").strip()
    if not drive_fid and bs:
        drive_fid = (bs.get("drive_composite_file_id") or bs.get("drive_file_id") or "").strip()
    if drive_fid:
        dl = await asyncio.to_thread(download_drive_file_bytes, drive_fid)
        if dl and dl[0] and detect_valid_image_magic(dl[0]):
            return dl[0]

    raise FileNotFoundError(f"Ảnh cũ mất file hoặc đã hết hạn lưu trữ (đơn #{job.get('print_code')}).")


def _enrich_print_job(
    job: Dict[str, Any],
    session_map: Optional[Dict[str, Dict[str, Any]]] = None,
    print_pkg_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    tok = (job.get("session_token") or "").strip()
    if session_map is not None:
        bs = session_map.get(tok)
    else:
        bs = get_booth_session(tok)
    pp_id = job.get("print_package_id")
    if print_pkg_map is not None:
        pp = print_pkg_map.get(pp_id) if pp_id else None
    else:
        pp = get_db_print_package(pp_id) if pp_id else None
    cls_str = (bs.get("customer_class") if bs else "") or ""
    name_str = (bs.get("customer_name") if bs else "") or ""
    session_code = format_session_code(tok)
    customer_label = " - ".join([x for x in (cls_str, name_str) if x]) or f"Phiên {session_code}"

    # Check Cloudinary primary URL first, then local file, then legacy Google Drive
    cloud_url = ""
    for cand_u in (
        (bs.get("cloudinary_image_url") if bs else ""),
        job.get("image_url") or "",
        (bs.get("result_image_url") if bs else ""),
    ):
        if _is_cloudinary_cdn_url(cand_u):
            cloud_url = cand_u.strip()
            break
    cloud_pid = (bs.get("cloudinary_image_public_id") if bs else "") or ""

    fname = (job.get("filename") or (bs.get("result_filename") if bs else "") or "").strip()
    has_local = bool(_is_valid_composite_local_file(fname))
    drive_fid = (job.get("drive_file_id") or "") or ((bs.get("drive_composite_file_id") if bs else "") or "")
    drive_fname = (job.get("drive_file_name") or "") or ((bs.get("drive_composite_filename") if bs else "") or f"{session_code}_final.png")

    if cloud_url:
        storage_mode = "cloudinary"
        storage_status = "ready"
        storage_label = "☁️ Cloudinary • Sẵn sàng"
        file_available = True
    elif has_local:
        storage_mode = "local"
        storage_status = "ready"
        storage_label = "💾 Local • Sẵn sàng"
        file_available = True
    elif drive_fid:
        storage_mode = "drive"
        storage_status = "ready"
        storage_label = "☁️ Google Drive"
        file_available = True
    else:
        storage_mode = "missing"
        storage_status = "missing"
        storage_label = "⚠️ Ảnh cũ mất file"
        file_available = False

    ord_code = (job.get("order_code") or "").strip().upper()
    source_kind = "print_later" if ord_code.startswith("PR") else "bundled"
    # Direct Cloudinary lightweight thumb when available (zero Render RAM proxy load!), else safe backend proxy
    thumb_url = _build_cloudinary_thumb_url(cloud_url, width=320) if cloud_url else f"/api/admin/print-queue/{job['id']}/preview"
    proxy_download_url = f"/api/admin/print-queue/{job['id']}/download"
    return {
        **job,
        "session_code": session_code,
        "customer_class": cls_str,
        "customer_name": name_str,
        "customer_label": customer_label,
        "final_image_url": cloud_url,
        "final_public_id": cloud_pid,
        "cloudinary_image_url": cloud_url,
        "storage_mode": storage_mode,
        "storage_status": storage_status,
        "storage_label": storage_label,
        "file_available": file_available,
        "drive_folder_url": (bs.get("drive_folder_url") if bs else "") or "",
        "drive_file_id": drive_fid,
        "drive_file_name": drive_fname,
        "drive_upload_status": "cloudinary" if cloud_url else (storage_status if storage_mode != "drive" else "uploaded"),
        "image_url": thumb_url,
        "thumb_url": thumb_url,
        "direct_download_url": proxy_download_url,
        "source_kind": source_kind,
        "print_package_name": pp["name"] if pp else f"In {job.get('copies', 1)} bản",
    }


@app.post("/api/sessions/{token}/request-print")
async def api_request_print_job(token: str, payload: RequestPrintPayload, request: Request):
    """
    Pay-to-Print flow on `/d/{session_token}`:
    - If customer already pre-paid print upfront OR Free Mode is ON -> push directly into Admin Print Queue (`#Pxx`).
    - If Paid Mode is ON & customer selected 'Không in' initially -> create `print_jobs(payment_status='awaiting_payment')`
      + VietQR order calculated from real-time DB `print_packages` price. Job enters Print Queue ONLY after payment!
    """
    bs = get_booth_session(token)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp để gửi yêu cầu in.")
    if bs.get("is_expired"):
        raise HTTPException(status_code=410, detail="Mã QR / Link đã hết hạn (sau 24 giờ).")
    if bs.get("status") != "completed" or not bs.get("result_image_url"):
        raise HTTPException(status_code=400, detail="Phiên chụp chưa hoàn tất ghép ảnh.")

    existing_ready = get_pending_print_job_for_session(token, ready_only=True)
    if existing_ready:
        raise HTTPException(
            status_code=409,
            detail=f"Phiên này đã có đơn in #{existing_ready['print_code']} đang chờ xử lý.",
        )

    pricing_on = get_pricing_enabled()
    print_pkg = None
    if payload.print_package_id:
        print_pkg = get_db_print_package(payload.print_package_id)
        if not print_pkg or not print_pkg.get("is_active", True):
            raise HTTPException(status_code=404, detail="Không tìm thấy gói in ảnh hợp lệ.")
    elif bs.get("print_package_id"):
        print_pkg = get_db_print_package(bs["print_package_id"])

    copies = max(1, min(20, int((print_pkg or {}).get("copies") or payload.copies or 1)))
    chosen_pp_id = print_pkg["id"] if print_pkg else (bs.get("print_package_id") or "")
    prepaid_same = bool(
        bs.get("print_paid")
        and bs.get("print_package_id")
        and (not chosen_pp_id or chosen_pp_id == bs["print_package_id"])
    )
    raw_print_price = max(0, int((print_pkg or {}).get("price") or 0))
    need_pay_now = bool(pricing_on and not prepaid_same and raw_print_price > 0)

    # Prefer lossless PNG filename when stored locally
    res_fname = bs.get("result_filename") or ""
    if res_fname:
        png_alt = Path(res_fname).with_suffix(".png").name
        if (EXPORTS_DIR / png_alt).exists():
            res_fname = png_alt

    if not need_pay_now:
        pay_st = "paid" if prepaid_same else "free_mode"
        job = create_print_job(
            session_token=token,
            image_url=bs["result_image_url"],
            filename=res_fname,
            format_type=bs.get("format_type") or "sheet_4x6",
            copies=copies,
            print_package_id=chosen_pp_id,
            price=0 if not pricing_on else (int(bs.get("print_price") or 0) if prepaid_same else 0),
            order_code=bs.get("order_code") or "",
            payment_status=pay_st,
        )
        _broadcast_event("print_queue_updated", {"print_code": job["print_code"]})
        return {
            "ok": True,
            "requires_payment": False,
            "print_code": job["print_code"],
            "print_job": _enrich_print_job(job),
            "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
        }

    # Paid Mode & customer chose "Không in" upfront -> cancel any superseded unpaid print jobs first
    cancel_awaiting_print_jobs_for_session(token)
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    owner_uid = bs.get("user_id") or f"guest_{token}"
    order = create_payment_order(
        user_id=owner_uid,
        frame_id=f"print:{chosen_pp_id or 'custom'}",
        package_id=chosen_pp_id or None,
        session_id=bs.get("photo_folder_id") or token,
        amount=raw_print_price,
        prefix="PR",
    )
    qr_info = build_vietqr_payment_info(order["order_code"], order["amount"], base_url=base_url)

    job = create_print_job(
        session_token=token,
        image_url=bs["result_image_url"],
        filename=res_fname,
        format_type=bs.get("format_type") or "sheet_4x6",
        copies=copies,
        print_package_id=chosen_pp_id,
        price=raw_print_price,
        order_code=order["order_code"],
        payment_status="awaiting_payment",
    )
    _broadcast_event("print_queue_updated", {"job_id": job["id"], "payment_status": "awaiting_payment"})
    return {
        "ok": True,
        "requires_payment": True,
        "print_code": job["print_code"],
        "print_job": _enrich_print_job(job),
        "order": order,
        "payment": qr_info,
        "print_package": _decorate_packages([print_pkg], pricing_on)[0] if print_pkg else None,
    }


@app.get("/api/print-jobs/{job_id}/status")
async def api_public_print_job_status(job_id: str):
    """Polled every 3s by Screen 8 & `/d/{session_token}` during Pay-to-Print VietQR payment."""
    job = get_print_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn in.")
    unlocked = job["payment_status"] in ("paid", "free_mode")
    return JSONResponse(
        {
            "ok": True,
            "print_job": _enrich_print_job(job),
            "payment_status": job["payment_status"],
            "print_code": job["print_code"],
            "status": job["status"],
            "unlocked": unlocked,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/api/admin/print-queue/{job_id}/confirm-payment")
async def api_admin_confirm_print_job_payment(
    job_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Idempotently confirm cash payment at counter for an `awaiting_payment` print job -> assigns `#Pxx` once & moves to main queue."""
    already_paid = False
    with _payment_settlement_lock:
        job = get_print_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn in.")
        if job.get("payment_status") == "paid" and re.match(r"^P\d+$", (job.get("print_code") or "").strip().upper()):
            already_paid = True
            confirmed = job
        else:
            if job.get("order_code"):
                ord_row = get_order_by_code(job["order_code"])
                if ord_row and ord_row.get("status") != "paid":
                    mark_order_paid(
                        order_code=ord_row["order_code"],
                        received_amount=int(ord_row["amount"] or 0),
                        provider="admin_cash",
                        provider_tx_id=f"pcash_{uuid.uuid4().hex[:8]}",
                    )
            confirmed = confirm_print_job_payment(job_id)
            if not confirmed:
                raise HTTPException(status_code=404, detail="Không thể xác nhận thanh toán cho đơn in.")

    enriched_conf = _enrich_print_job(confirmed)
    if not already_paid:
        _broadcast_event(
            "print_queue_updated",
            {
                "notify": True,
                "print_code": confirmed["print_code"],
                "session_code": enriched_conf["session_code"],
                "order_code": enriched_conf.get("order_code") or "",
                "copies": enriched_conf["copies"],
                "customer_label": enriched_conf["customer_label"],
                "drive_file_name": enriched_conf["drive_file_name"],
                "payment_status": enriched_conf["payment_status"],
            },
        )
        _broadcast_event("booth_sessions_updated", {"session_token": confirmed["session_token"]})
    return {
        "ok": True,
        "already_paid": already_paid,
        "cash_confirmed": True,
        "print_job": enriched_conf,
        "pending_count": count_pending_print_jobs(),
        "awaiting_payment_count": count_awaiting_payment_print_jobs(),
        "revenue_stats": get_revenue_stats(),
    }


@app.get("/api/admin/print-queue")
def api_admin_list_print_queue(
    status: str = "pending",
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """
    Main Admin Print Queue (batch-loaded in O(1) DB queries, threadpool-safe for 512MB Render Free):
    - `jobs`: ONLY paid / free_mode jobs ready to print.
    - `awaiting_payment_jobs`: separate list of Pay-to-Print orders waiting for VietQR / cash confirmation.
    - `revenue_stats`: separated shoot_revenue vs print_revenue.
    """
    raw_ready = list_print_jobs(status_filter=status, payment_filter="ready", limit=100)
    raw_awaiting = list_print_jobs(status_filter="pending", payment_filter="awaiting_payment", limit=60)
    all_tokens = [j.get("session_token") or "" for j in raw_ready] + [j.get("session_token") or "" for j in raw_awaiting]
    session_map = get_booth_sessions_by_tokens(all_tokens)
    print_pkg_map = {p["id"]: p for p in list_db_print_packages(include_inactive=True)}

    ready_jobs = [_enrich_print_job(j, session_map=session_map, print_pkg_map=print_pkg_map) for j in raw_ready]
    awaiting_jobs = [_enrich_print_job(j, session_map=session_map, print_pkg_map=print_pkg_map) for j in raw_awaiting]
    return JSONResponse(
        {
            "ok": True,
            "jobs": ready_jobs,
            "awaiting_payment_jobs": awaiting_jobs,
            "pending_count": count_pending_print_jobs(),
            "awaiting_payment_count": count_awaiting_payment_print_jobs(),
            "revenue_stats": get_revenue_stats(),
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.post("/api/admin/print-queue/export-zip")
async def api_admin_export_print_queue_zip(
    payload: PrintQueueIdsPayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """
    Memory-safe Batch Print Queue ZIP exporter (512MB Render Free friendly):
    - Pulls one photo at a time directly from Cloudinary (or local/Drive fallback) and writes to a spooled disk temp file.
    - Cleanly skips legacy/missing-file jobs (e.g. PB_33CF0C / PB_576EA7) without failing the whole batch.
    - All PNGs strictly RGB/sRGB, 1200×1800px, 300 DPI (`strip_2x6` paired side-by-side).
    """
    jobs = get_print_jobs_by_ids(payload.job_ids)
    if not jobs:
        raise HTTPException(status_code=400, detail="Không có đơn in nào trong hàng chờ để xuất file ZIP.")

    # Spool ZIP to temp file on disk (> 2MB) so 512MB RAM NEVER spikes on multi-photo batches!
    tmp_zip = tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024)
    added = 0
    skipped_codes: List[str] = []
    readme_lines = [
        "======================================================================================",
        "                     DANH SACH IN ANH PHOTOBOOTH STUDIO (300 DPI)                     ",
        f"                     Xuat luc: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}                                ",
        "======================================================================================",
        "Ma don | Lop - Ten nhom            | Ten file                     | Kho giay        | So ban | Thanh toan  | Gio dat",
        "-------+---------------------------+------------------------------+-----------------+--------+-------------+-------------------",
    ]
    pay_labels = {"paid": "Da thanh toan", "free_mode": "Free Mode", "awaiting_payment": "Cho thanh toan"}

    try:
        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_STORED) as zf:
            for job in jobs:
                enriched = _enrich_print_job(job)
                code = enriched["print_code"]
                try:
                    raw_bytes = await _fetch_print_job_image_bytes(job)
                except Exception:
                    skipped_codes.append(f"#{code} ({enriched.get('session_code', '')})")
                    continue
                copies = max(1, min(20, int(enriched.get("copies") or 1)))
                if enriched.get("format_type") == "strip_2x6":
                    png_bytes = await asyncio.to_thread(render_paired_strip_png_bytes, raw_bytes, 300)
                    entry_name = f"{code}_{enriched['session_code']}_strip_paired_x{copies}.png"
                    fmt_txt = "Strip ghep doi"
                else:
                    png_bytes = await asyncio.to_thread(render_sheet_4x6_png_bytes, raw_bytes, 300)
                    entry_name = f"{code}_{enriched['session_code']}_4x6_x{copies}.png"
                    fmt_txt = "4x6 (1200x1800)"
                zf.writestr(entry_name, png_bytes)
                del raw_bytes
                del png_bytes
                gc.collect()
                added += 1

                cust = (enriched.get("customer_label") or "-")[:25]
                pstat = pay_labels.get(enriched.get("payment_status", "paid"), "Da thanh toan")
                ctime = (enriched.get("created_at") or "").replace("T", " ")[:19]
                readme_lines.append(
                    f"#{code:<5} | {cust:<25} | {entry_name:<28} | {fmt_txt:<15} | x{copies:<5} | {pstat:<11} | {ctime}"
                )

            if added > 0:
                readme_lines.append("--------------------------------------------------------------------------------------")
                readme_lines.append(f"Tong so file in: {added} file PNG lossless 300 DPI (1200x1800px, he mau RGB/sRGB).")
                if skipped_codes:
                    readme_lines.append(f"Da bo qua {len(skipped_codes)} don cu mat file: {', '.join(skipped_codes)}")
                zf.writestr("README_DANH_SACH_IN.txt", ("\n".join(readme_lines) + "\n").encode("utf-8"))
    except Exception:
        tmp_zip.close()
        raise

    if added == 0:
        tmp_zip.close()
        raise HTTPException(
            status_code=404,
            detail="Các đơn in đã chọn đều bị mất file ảnh cũ (hoặc đã hết hạn lưu trữ), không có ảnh hợp lệ để nén ZIP.",
        )

    tmp_zip.seek(0)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"Photobooth_PrintBatch_300DPI_{stamp}.zip"

    def _stream_zip_and_close():
        try:
            while True:
                chunk = tmp_zip.read(262144)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                tmp_zip.close()
            except Exception:
                pass

    return StreamingResponse(
        _stream_zip_and_close(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{zip_name}"',
            "Cache-Control": "no-store, max-age=0",
            "X-Print-Added": str(added),
            "X-Print-Skipped": str(len(skipped_codes)),
        },
    )


@app.get("/api/admin/print-queue/{job_id}/preview")
async def api_admin_preview_print_job(
    job_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Restart-proof Admin thumbnail/preview endpoint: Local -> Google Drive -> Cloudinary."""
    job = get_print_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn in.")
    try:
        raw_bytes = await _fetch_print_job_image_bytes(job)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Không thể tải ảnh xem trước: {exc}")
    media_type = "image/png" if raw_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    return StreamingResponse(
        BytesIO(raw_bytes),
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@app.get("/api/admin/print-queue/{job_id}/download")
async def api_admin_download_single_print_job(
    job_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    job = get_print_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn in.")
    try:
        raw_bytes = await _fetch_print_job_image_bytes(job)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Không thể tải ảnh gốc của đơn in: {exc}")

    sess_code = format_session_code(job.get("session_token") or "")
    copies = max(1, min(20, int(job.get("copies") or 1)))
    if job.get("format_type") == "strip_2x6":
        png_bytes = await asyncio.to_thread(render_paired_strip_png_bytes, raw_bytes, 300)
        fname = f"{sess_code}_print_paired_x{copies}.png"
    else:
        png_bytes = await asyncio.to_thread(render_sheet_4x6_png_bytes, raw_bytes, 300)
        fname = f"{sess_code}_final.png"

    return StreamingResponse(
        BytesIO(png_bytes),
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/admin/print-queue/mark-printed")
async def api_admin_mark_print_jobs_printed(
    payload: PrintQueueIdsPayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    with _payment_settlement_lock:
        ids = payload.job_ids
        if not ids:
            ids = [j["id"] for j in list_print_jobs(status_filter="pending", payment_filter="ready", limit=200)]
        updated = mark_print_jobs_status(ids, "printed")
    if updated > 0:
        _broadcast_event("print_queue_updated")
    return {
        "ok": True,
        "updated": updated,
        "idempotent": updated == 0,
        "pending_count": count_pending_print_jobs(),
        "awaiting_payment_count": count_awaiting_payment_print_jobs(),
    }


@app.post("/api/admin/print-queue/{job_id}/cancel")
async def api_admin_cancel_print_job(
    job_id: str,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    with _payment_settlement_lock:
        job = get_print_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Không tìm thấy đơn in.")
        if job.get("status") == "printed":
            raise HTTPException(
                status_code=409,
                detail="Đơn in này đã được nhân viên khác đánh dấu Đã in trước đó!",
            )
        already_cancelled = job.get("status") == "cancelled"
        if not already_cancelled:
            mark_print_jobs_status([job_id], "cancelled")
    if not already_cancelled:
        _broadcast_event("print_queue_updated")
    return {
        "ok": True,
        "already_cancelled": already_cancelled,
        "pending_count": count_pending_print_jobs(),
    }


# ---------- Public QR Download Landing Data (/d/{export_id_or_session_token}) ----------

def _resolve_session_or_export(
    identifier: str,
    *,
    enforce_qr_expiry: bool = True,
) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """
    Resolve `/d/{identifier}` or `/api/exports/{identifier}/...`:
    - Checks `BoothSession` by `session_token` or `export_id` (enforces 24h expiration on public QR page).
    - Falls back to legacy `ExportRecord` by `export_id`.
    """
    bs = get_booth_session(identifier) or get_booth_session_by_export_id(identifier)
    if bs:
        if enforce_qr_expiry and bs.get("is_expired"):
            raise HTTPException(status_code=410, detail="Mã QR / Link đã hết hạn (sau 24 giờ).")
        linked = _resolve_export_record(bs["export_id"]) if bs.get("export_id") else None
        return bs, linked
    return None, _resolve_export_record(identifier)


def _is_valid_video_local_file(fname: str) -> Optional[Path]:
    """Return local video Path inside EXPORTS_DIR ONLY if it exists and is strictly > 0 bytes."""
    clean = (fname or "").strip()
    if not clean:
        return None
    base = Path(clean).name
    if base != clean or base.startswith("."):
        return None
    fp = (EXPORTS_DIR / base).resolve()
    if fp.parent == EXPORTS_DIR.resolve() and fp.is_file():
        try:
            if fp.stat().st_size > 0:
                return fp
        except OSError:
            pass
    return None


def _guess_video_mime(filename: str, fallback: str = "video/mp4") -> str:
    low = (filename or "").lower()
    if low.endswith(".mp4"):
        return "video/mp4"
    if low.endswith(".webm"):
        return "video/webm"
    if low.endswith(".gif"):
        return "image/gif"
    return fallback


def _parse_http_range(range_header: Optional[str], file_size: int) -> Optional[tuple[int, int]]:
    """Parse single HTTP Range header `bytes=start-end` safely for iOS Safari `<video>` playback."""
    if not range_header or file_size <= 0:
        return None
    m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not m:
        return None
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        return None
    if start_s:
        start = int(start_s)
        end = int(end_s) if end_s else (file_size - 1)
    else:
        suffix = int(end_s)
        start = max(0, file_size - suffix)
        end = file_size - 1
    if start >= file_size or start > end:
        return None
    end = min(end, file_size - 1)
    return start, end


def _validate_image_bytes_strict(raw: bytes) -> Optional[str]:
    """Verify bytes are > 1024B, start with PNG/JPEG magic bytes, and decode cleanly via PIL."""
    if not raw or len(raw) <= MIN_VALID_IMAGE_BYTES:
        return None
    mt = detect_valid_image_magic(raw[:16])
    if not mt:
        return None
    try:
        with Image.open(BytesIO(raw)) as im:
            im.verify()
        return mt
    except Exception:
        return None


def _decode_base64_image_safe(data_str: str) -> bytes:
    """Safely strip optional `data:image/...;base64,` prefix before base64 decoding."""
    raw = (data_str or "").strip()
    if not raw:
        return b""
    if raw.lower().startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1].strip()
    try:
        return base64.b64decode(raw, validate=False)
    except Exception:
        return b""


def _verify_local_image_file(file_path: Path) -> Optional[tuple[Path, str, int, str]]:
    """
    Verify a local composite image file is strictly > 1024 bytes and starts with PNG/JPEG magic bytes.
    Returns `(path, media_type, file_size, etag)` or `None` if missing, truncated, or corrupt.
    """
    try:
        st = file_path.stat()
        if st.st_size <= MIN_VALID_IMAGE_BYTES:
            return None
        with file_path.open("rb") as f:
            head = f.read(16)
        mt = detect_valid_image_magic(head)
        if not mt:
            return None
        etag = f'"{st.st_size}-{st.st_mtime_ns}"'
        return file_path, mt, st.st_size, etag
    except OSError:
        return None


def _is_media_bg_recently_active(bs: Optional[Dict[str, Any]], max_age_sec: int = 120) -> bool:
    """Return True if a completed session's background media finalizer (raw photos / video) is within active window (< 120s)."""
    if not bs:
        return False
    ts_str = (bs.get("updated_at") or bs.get("completed_at") or bs.get("created_at") or "").strip()
    if not ts_str:
        return False
    try:
        from datetime import timezone as _tz
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_tz.utc)
        age = (datetime.now(_tz.utc) - dt).total_seconds()
        return -5 <= age <= max_age_sec
    except Exception:
        return False


def _is_session_recently_processing(bs: Optional[Dict[str, Any]], max_age_sec: int = 90) -> bool:
    """Return True if a completed session's Drive upload is still actively in progress (< 90s old)."""
    if not bs:
        return False
    if (bs.get("drive_upload_status") or "").lower() != "pending":
        return False
    if bs.get("drive_composite_file_id") or bs.get("drive_file_id"):
        return False
    ts_str = (bs.get("completed_at") or bs.get("created_at") or "").strip()
    if not ts_str:
        return False
    try:
        from datetime import timezone as _tz
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_tz.utc)
        age = (datetime.now(_tz.utc) - dt).total_seconds()
        return 0 <= age <= max_age_sec
    except Exception:
        return False


def _no_store_json_error(status_code: int, detail: str, status_tag: str = "error") -> JSONResponse:
    return JSONResponse(
        {"ok": False, "status": status_tag, "detail": detail},
        status_code=status_code,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


def _stream_local_file_response(
    file_path: Path,
    media_type: str,
    *,
    request: Optional[Request] = None,
    attachment_filename: Optional[str] = None,
    cache_control: str = "private, max-age=300",
    etag: Optional[str] = None,
    chunk_size: int = 131072,
) -> StreamingResponse:
    """Memory-safe chunked StreamingResponse for local files with HTTP Range (`206 Partial Content`) support."""
    file_size = file_path.stat().st_size
    if file_size <= 0:
        raise HTTPException(status_code=404, detail="File rỗng (0 byte) hoặc đã hết hạn lưu trữ")

    range_header = request.headers.get("range") if request else None
    byte_range = _parse_http_range(range_header, file_size)
    headers: Dict[str, str] = {
        "Accept-Ranges": "bytes",
        "Cache-Control": cache_control,
    }
    if etag:
        headers["ETag"] = etag
    if attachment_filename:
        headers["Content-Disposition"] = f'attachment; filename="{attachment_filename}"'

    if byte_range is not None:
        start, end = byte_range
        length = end - start + 1
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        headers["Content-Length"] = str(length)
        status_code = 206
    else:
        start, end = 0, file_size - 1
        headers["Content-Length"] = str(file_size)
        status_code = 200

    def _iter_file():
        remaining = end - start + 1
        f = file_path.open("rb")
        try:
            if start > 0:
                f.seek(start)
            while remaining > 0:
                chunk = f.read(min(chunk_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            f.close()

    return StreamingResponse(_iter_file(), status_code=status_code, media_type=media_type, headers=headers)


async def _stream_drive_file_response(
    drive_file_id: str,
    *,
    request: Optional[Request] = None,
    default_media_type: str = "application/octet-stream",
    attachment_filename: Optional[str] = None,
    cache_control: str = "private, max-age=300",
    require_image_magic: bool = False,
) -> Optional[StreamingResponse]:
    """
    True chunked streaming directly from Google Drive API v3 (`files().get_media` / `alt=media`) via Service Account.
    NEVER fetches public `uc?export=download` URLs; verifies PNG/JPEG magic bytes + > 1024B when `require_image_magic=True`.
    """
    fid = (drive_file_id or "").strip()
    if not fid:
        return None

    range_header = request.headers.get("range") if request else None
    byte_range: Optional[tuple[int, int]] = None
    total_size = 0
    meta_mime = default_media_type

    meta = await asyncio.to_thread(get_drive_file_metadata, fid)
    if meta:
        total_size = int(meta.get("size") or 0)
        min_req = MIN_VALID_IMAGE_BYTES if require_image_magic else 0
        if total_size <= min_req:
            return None
        raw_mt = (meta.get("mimeType") or "").split(";")[0].strip().lower()
        if raw_mt and raw_mt != "application/octet-stream":
            meta_mime = raw_mt
        if range_header:
            byte_range = _parse_http_range(range_header, total_size)

    opened = await asyncio.to_thread(open_drive_file_stream, fid, byte_range, 262144, require_image_magic)
    if opened is not None:
        chunk_gen, st_code, resp_ctype, clen, crange = opened
        final_mt = resp_ctype if (resp_ctype and resp_ctype != "application/octet-stream") else meta_mime
        if require_image_magic and final_mt not in ("image/png", "image/jpeg"):
            try:
                chunk_gen.close()
            except Exception:
                pass
            return None
        headers: Dict[str, str] = {
            "Accept-Ranges": "bytes",
            "Cache-Control": cache_control,
            "ETag": f'"drv-{fid}"',
        }
        if clen:
            headers["Content-Length"] = str(clen)
        if crange:
            headers["Content-Range"] = str(crange)
        if attachment_filename:
            headers["Content-Disposition"] = f'attachment; filename="{attachment_filename}"'
        return StreamingResponse(chunk_gen, status_code=st_code, media_type=final_mt, headers=headers)

    # Fallback via official Drive API `files().get_media()` (also used in unit tests mocking download_drive_file_bytes)
    dl = await asyncio.to_thread(download_drive_file_bytes, fid)
    if not dl or not dl[0] or len(dl[0]) <= (MIN_VALID_IMAGE_BYTES if require_image_magic else 0):
        return None
    raw_bytes = dl[0]
    if require_image_magic:
        detected = detect_valid_image_magic(raw_bytes[:16])
        if not detected:
            return None
        mt = detected
    else:
        mt = (dl[1] or default_media_type).split(";")[0].strip().lower() or default_media_type
    size = len(raw_bytes)
    b_range = _parse_http_range(range_header, size)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": cache_control, "ETag": f'"drv-{fid}"'}
    if attachment_filename:
        headers["Content-Disposition"] = f'attachment; filename="{attachment_filename}"'
    if b_range is not None:
        s0, e0 = b_range
        view = raw_bytes[s0:e0 + 1]
        headers["Content-Range"] = f"bytes {s0}-{e0}/{size}"
        headers["Content-Length"] = str(len(view))
        return StreamingResponse(BytesIO(view), status_code=206, media_type=mt, headers=headers)
    headers["Content-Length"] = str(size)
    return StreamingResponse(BytesIO(raw_bytes), status_code=200, media_type=mt, headers=headers)


async def _stream_remote_url_response(
    remote_url: str,
    *,
    expected_prefix: str = "",
    attachment_filename: Optional[str] = None,
    cache_control: str = "private, max-age=300",
    require_image_magic: bool = False,
) -> Optional[StreamingResponse]:
    """Chunked async proxy stream for Cloudinary HTTPS fallback (verifies magic bytes + > 1024B before 200 OK)."""
    url = (remote_url or "").strip()
    if not url.startswith(("http://", "https://")) or "drive.google.com" in url.lower():
        return None
    client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    resp = None
    try:
        req = client.build_request("GET", url, headers={"Accept-Encoding": "identity"})
        resp = await client.send(req, stream=True)
        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        cenc = (resp.headers.get("content-encoding") or "").strip().lower()
        clen_raw = resp.headers.get("content-length")
        min_req = MIN_VALID_IMAGE_BYTES if require_image_magic else 0
        clen_ok = (clen_raw is None) or (clen_raw.isdigit() and int(clen_raw) > min_req)
        if resp.status_code != 200 or not clen_ok or (expected_prefix and not ctype.startswith(expected_prefix)):
            await resp.aclose()
            await client.aclose()
            return None

        aiter = resp.aiter_bytes(chunk_size=131072)
        first_chunk = b""
        async for ch in aiter:
            if ch:
                first_chunk = ch
                break
        if not first_chunk:
            await resp.aclose()
            await client.aclose()
            return None

        extra_chunks: List[bytes] = []
        if require_image_magic:
            detected = detect_valid_image_magic(first_chunk)
            acc = len(first_chunk)
            while detected and acc <= MIN_VALID_IMAGE_BYTES:
                try:
                    nxt = await aiter.__anext__()
                except StopAsyncIteration:
                    break
                if nxt:
                    extra_chunks.append(nxt)
                    acc += len(nxt)
            declared = int(clen_raw) if (clen_raw and clen_raw.isdigit()) else 0
            if not detected or max(declared, acc) <= MIN_VALID_IMAGE_BYTES:
                await resp.aclose()
                await client.aclose()
                return None
            ctype = detected

        headers: Dict[str, str] = {
            "Accept-Ranges": "bytes",
            "Cache-Control": cache_control,
        }
        if clen_raw and clen_raw.isdigit() and int(clen_raw) > 0 and cenc in ("", "identity"):
            headers["Content-Length"] = clen_raw
        if attachment_filename:
            headers["Content-Disposition"] = f'attachment; filename="{attachment_filename}"'

        async def _aiter():
            try:
                yield first_chunk
                for ec in extra_chunks:
                    yield ec
                async for chunk in aiter:
                    if chunk:
                        yield chunk
            finally:
                await resp.aclose()
                await client.aclose()

        return StreamingResponse(_aiter(), status_code=200, media_type=ctype or "application/octet-stream", headers=headers)
    except Exception:
        if resp is not None:
            try:
                await resp.aclose()
            except Exception:
                pass
        await client.aclose()
        return None


@app.post("/api/admin/cleanup-expired-media")
def api_admin_cleanup_expired_media(
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    """Admin-only manual trigger to destroy expired (>24h) Cloudinary images & videos immediately."""
    stats = _cleanup_expired_cloudinary_assets(limit=50)
    return JSONResponse(
        {"ok": True, **stats},
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/exports/{export_id}")
def api_get_export(export_id: str, background_tasks: BackgroundTasks):
    _maybe_schedule_cloudinary_cleanup(background_tasks)
    bs, rec = _resolve_session_or_export(export_id)
    if bs:
        if (
            bs.get("status") != "completed"
            and not bs.get("cloudinary_image_url")
            and not bs.get("result_filename")
            and not bs.get("drive_composite_file_id")
        ):
            raise HTTPException(status_code=404, detail="Ảnh phiên chụp chưa sẵn sàng.")

        tok = bs["session_token"]
        sess_code = bs.get("session_code") or format_session_code(tok)
        drive_comp_id = (bs.get("drive_composite_file_id") or bs.get("drive_file_id") or "").strip()
        drive_vid_id = (bs.get("drive_video_file_id") or "").strip()
        drive_vid_fname = (bs.get("drive_video_filename") or "").strip()

        local_img_raw = _is_valid_composite_local_file((bs.get("result_filename") or (rec.get("filename") if rec else "") or ""))
        local_img_verified = _verify_local_image_file(local_img_raw) if local_img_raw else None
        raw_cloud_img = (
            (bs.get("cloudinary_image_url") or "")
            or (rec.get("image_url") if rec else "")
            or bs.get("result_image_url")
            or ""
        ).strip()
        has_cloud_img = bool(
            _is_cloudinary_cdn_url(raw_cloud_img)
            and not _is_blocked_demo_or_frame_url(raw_cloud_img)
        )
        image_ready = bool(has_cloud_img or local_img_verified or drive_comp_id)
        image_storage = (
            "cloudinary"
            if has_cloud_img
            else ("local" if local_img_verified else ("drive" if drive_comp_id else "expired"))
        )
        image_status = (
            "ready"
            if image_ready
            else ("processing" if _is_session_recently_processing(bs) else "expired")
        )
        image_version = (
            (bs.get("cloudinary_image_public_id") or "")[-12:]
            or (drive_comp_id[:12] if drive_comp_id else "")
            or (local_img_verified[3].strip('"') if local_img_verified else (bs.get("updated_at") or "1"))
        )

        # Direct Cloudinary CDN URL when available (zero 512MB Render proxy load!), else safe local/Drive chunked proxy
        resolved_img_url = raw_cloud_img if has_cloud_img else f"/api/exports/{tok}/image"
        resolved_dl_url = (
            build_cloudinary_attachment_url(raw_cloud_img, sess_code)
            if has_cloud_img
            else f"/api/exports/{tok}/download"
        )

        # Resolve video strictly: Cloudinary direct CDN -> local >0B -> Drive video_drive_file_id
        local_vid_fname = (bs.get("process_video_filename") or (rec.get("mp4_filename") if rec else "") or "").strip()
        local_vid_path = _is_valid_video_local_file(local_vid_fname)
        local_gif_path = _is_valid_video_local_file((rec.get("gif_filename") if rec else "") or "")
        cloud_vid = (bs.get("cloudinary_video_url") or (rec.get("mp4_url") if rec else "") or "").strip()
        cloud_gif = ((rec.get("gif_url") if rec else "") or "").strip()
        if not _is_cloudinary_cdn_url(cloud_vid):
            cand_pv = (bs.get("process_video_url") or "").strip()
            cloud_vid = cand_pv if _is_cloudinary_cdn_url(cand_pv) else ""
        has_cloud_vid = _is_cloudinary_cdn_url(cloud_vid)
        has_cloud_gif = _is_cloudinary_cdn_url(cloud_gif)

        has_video_file = bool(
            has_cloud_vid
            or (local_vid_path and local_vid_path.suffix.lower() in (".mp4", ".webm"))
            or (drive_vid_id and not drive_vid_fname.lower().endswith(".gif"))
        )
        has_gif_file = bool(
            has_cloud_gif
            or local_gif_path
            or (local_vid_path and local_vid_path.suffix.lower() == ".gif")
            or (drive_vid_id and drive_vid_fname.lower().endswith(".gif"))
        )

        video_mime_type = ""
        video_stream_url = None
        video_download_url = None
        gif_url = None
        mp4_url = None
        if has_video_file:
            v_name_hint = cloud_vid or (local_vid_path.name if local_vid_path else "") or drive_vid_fname
            video_mime_type = _guess_video_mime(v_name_hint, fallback="video/mp4")
            if has_cloud_vid:
                video_stream_url = cloud_vid
                video_download_url = build_cloudinary_attachment_url(cloud_vid, f"{sess_code}_video")
                mp4_url = cloud_vid
            else:
                video_stream_url = f"/api/exports/{tok}/video"
                video_download_url = f"/api/exports/{tok}/video?download=1"
                mp4_url = f"/api/exports/{tok}/mp4"
        elif has_gif_file:
            video_mime_type = "image/gif"
            if has_cloud_gif:
                gif_url = cloud_gif
                video_stream_url = cloud_gif
                video_download_url = build_cloudinary_attachment_url(cloud_gif, f"{sess_code}_boomerang")
            else:
                gif_url = f"/api/exports/{tok}/gif"
                video_stream_url = gif_url
                video_download_url = f"/api/exports/{tok}/gif?download=1"

        if has_gif_file and not gif_url:
            gif_url = cloud_gif if has_cloud_gif else f"/api/exports/{tok}/gif"

        stored_vstatus = (bs.get("video_status") or "").strip().lower()
        is_ptb_video_still_building = (
            stored_vstatus in ("processing", "uploading")
            and not has_cloud_vid
            and _is_media_bg_recently_active(bs, max_age_sec=120)
        )
        if is_ptb_video_still_building:
            # While Phase 2 is transcoding raw MediaRecorder recording into Mall PTB .mp4, keep `/d/{token}` polling cleanly
            video_status = "processing"
            video_upload_status = "uploading"
            video_stream_url = None
            video_download_url = None
            mp4_url = None
        elif has_video_file or has_gif_file:
            video_status = "ready"
            video_upload_status = "done"
        elif stored_vstatus in ("failed", "no_video"):
            video_status = "failed" if stored_vstatus == "failed" else "no_video"
            video_upload_status = "failed"
        elif _is_media_bg_recently_active(bs, max_age_sec=120):
            video_status = "processing"
            video_upload_status = "uploading"
        else:
            video_status = "failed"
            video_upload_status = "failed"

        ps_url = _resolve_export_print_sheet_url(rec) if rec else None
        fr_meta = get_db_frame(bs["frame_id"]) if bs.get("frame_id") else None
        out_w = int(bs.get("result_width") or (fr_meta.get("width") if fr_meta else 1200) or 1200)
        out_h = int(bs.get("result_height") or (fr_meta.get("height") if fr_meta else 1800) or 1800)
        pricing_on = get_pricing_enabled()
        prepaid_pp = get_db_print_package(bs["print_package_id"]) if bs.get("print_package_id") else None
        latest_pj = get_latest_print_job_for_session(tok)
        formatted_raw_items = _format_raw_image_urls_for_client(
            bs.get("raw_image_urls") or (rec.get("raw_image_urls") if rec else []) or [],
            sess_code,
        )
        stored_raw_status = (bs.get("raw_upload_status") or "done").strip().lower()
        raw_total_count = max(len(formatted_raw_items), int(bs.get("raw_total_count") or 0))
        # Stay "uploading" across progressive per-photo commits (1/N, 2/N, ...) until Phase 1 commits "done" (capped by 120s window)
        effective_raw_status = (
            "uploading"
            if (stored_raw_status == "uploading" and _is_media_bg_recently_active(bs, max_age_sec=120))
            else "done"
        )
        return JSONResponse(
            {
                "ok": True,
                "export_id": tok,
                "session_token": tok,
                "session_code": sess_code,
                "customer_name": bs.get("customer_name") or "",
                "customer_class": bs.get("customer_class") or "",
                "print_paid": bool(bs.get("print_paid")),
                "cloudinary_image_url": raw_cloud_img if has_cloud_img else "",
                "cloudinary_video_url": cloud_vid if has_cloud_vid else "",
                "raw_image_urls": formatted_raw_items,
                "raw_upload_status": effective_raw_status,
                "raw_total_count": raw_total_count,
                "image_storage": image_storage,
                "drive_upload_status": bs.get("drive_upload_status") or "pending",
                "drive_file_id": drive_comp_id,
                "drive_composite_file_id": drive_comp_id,
                "drive_video_file_id": drive_vid_id,
                "video_drive_file_id": drive_vid_id,
                "image_ready": image_ready,
                "image_status": image_status,
                "image_version": image_version,
                "frame_name": (fr_meta.get("name") if fr_meta else (rec.get("frame_name") if rec else "Photobooth Studio")),
                "footer_text": bs.get("footer_text") or (rec.get("footer_text") if rec else ""),
                "created_at": bs.get("completed_at") or bs.get("created_at") or "",
                "expires_at": bs.get("expires_at") or "",
                "is_expired": False,
                "width": out_w,
                "height": out_h,
                "format_type": bs.get("format_type") or ("strip_2x6" if out_w <= 700 else "sheet_4x6"),
                "image_url": resolved_img_url,
                "download_url": resolved_dl_url,
                "download_filename": f"{sess_code}.png",
                "print_sheet_url": ps_url,
                "print_sheet_download_url": f"/api/exports/{tok}/print-sheet" if ps_url else None,
                "gif_url": gif_url,
                "gif_download_url": (
                    build_cloudinary_attachment_url(cloud_gif, f"{sess_code}_boomerang")
                    if cloud_gif.startswith(("http://", "https://"))
                    else (f"/api/exports/{tok}/gif?download=1" if gif_url else None)
                ),
                "mp4_url": mp4_url,
                "mp4_download_url": video_download_url if has_video_file else None,
                "video_status": video_status,
                "video_upload_status": video_upload_status,
                "video_url": video_stream_url or "",
                "video_mime_type": video_mime_type,
                "video_stream_url": video_stream_url,
                "video_download_url": video_download_url,
                "process_video_url": video_stream_url,
                "process_video_download_url": video_download_url,
                "video_processing": video_upload_status == "uploading",
                "print_job": latest_pj,
                "prepaid_print_package": _decorate_packages([prepaid_pp], pricing_on)[0] if (prepaid_pp and bs.get("print_paid")) else None,
                "pricing_enabled": pricing_on,
                "can_request_print": True,
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    if not rec:
        raise HTTPException(status_code=404, detail="Ảnh không tồn tại hoặc đã hết hạn")
    gif_url = _resolve_export_gif_url(rec)
    mp4_url = _resolve_export_mp4_url(rec)
    ps_url = _resolve_export_print_sheet_url(rec)
    out_w = 600 if ps_url else 1200
    out_h = 1800
    if rec.get("frame_id"):
        fr_meta = get_db_frame(rec["frame_id"])
        if fr_meta:
            out_w = int(fr_meta.get("width") or out_w)
            out_h = int(fr_meta.get("height") or out_h)
    v_ready = bool(mp4_url or gif_url)
    return JSONResponse(
        {
            "ok": True,
            "export_id": rec["id"],
            "session_code": f"PB_{rec['id'][:6].upper()}",
            "frame_name": rec["frame_name"],
            "footer_text": rec.get("footer_text", ""),
            "created_at": rec["created_at"],
            "width": out_w,
            "height": out_h,
            "format_type": "strip_2x6" if out_w <= 700 else "sheet_4x6",
            "image_ready": True,
            "raw_image_urls": _format_raw_image_urls_for_client(
                rec.get("raw_image_urls") or [],
                f"PB_{rec['id'][:6].upper()}",
            ),
            "raw_upload_status": "done",
            "image_url": f"/api/exports/{rec['id']}/image",
            "download_url": f"/api/exports/{rec['id']}/download",
            "download_filename": f"PB_{rec['id'][:6].upper()}.png",
            "print_sheet_url": ps_url,
            "print_sheet_download_url": f"/api/exports/{rec['id']}/print-sheet" if ps_url else None,
            "gif_url": gif_url,
            "gif_download_url": f"/api/exports/{rec['id']}/gif?download=1" if gif_url else None,
            "mp4_url": mp4_url,
            "mp4_download_url": f"/api/exports/{rec['id']}/video?download=1" if mp4_url else None,
            "video_upload_status": "done" if v_ready else "failed",
            "video_url": (mp4_url or gif_url or ""),
            "video_status": "ready" if v_ready else "no_video",
            "video_mime_type": "video/mp4" if mp4_url else ("image/gif" if gif_url else ""),
            "video_stream_url": f"/api/exports/{rec['id']}/video" if mp4_url else gif_url,
            "video_download_url": (
                f"/api/exports/{rec['id']}/video?download=1" if mp4_url else (f"/api/exports/{rec['id']}/gif?download=1" if gif_url else None)
            ),
            "process_video_url": f"/api/exports/{rec['id']}/video" if mp4_url else gif_url,
            "process_video_download_url": (
                f"/api/exports/{rec['id']}/video?download=1" if mp4_url else (f"/api/exports/{rec['id']}/gif?download=1" if gif_url else None)
            ),
            "video_processing": False,
            "can_request_print": False,
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/api/exports/{export_id}/print-sheet")
async def api_download_export_print_sheet(export_id: str, request: Request):
    _, rec = _resolve_session_or_export(export_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản in ghép đôi")
    ps_name = rec.get("print_sheet_filename") or ""
    ps_path = _is_valid_composite_local_file(ps_name)
    if ps_path:
        return _stream_local_file_response(
            ps_path,
            "image/jpeg",
            request=request,
            attachment_filename=f"Photobooth_Print2x_1200x1800_{export_id}.jpg",
        )
    remote = (rec.get("print_sheet_url") or "").strip()
    if remote.startswith(("http://", "https://")):
        return RedirectResponse(url=_cloudinary_attachment_url(remote), status_code=302)
    raise HTTPException(status_code=404, detail="Bản in ghép đôi 1200×1800 chỉ áp dụng cho khung dải strip 600×1800")


async def _stream_verified_export_image(
    bs: Optional[Dict[str, Any]],
    rec: Optional[Dict[str, Any]],
    *,
    request: Request,
    as_attachment: bool,
    export_id: str,
):
    """
    Memory-safe chunked image stream with STRICT magic-bytes (PNG/JPEG) + > 1024B verification:
    (1) Local file (> 1024B + valid magic bytes) -> (2) Google Drive Service Account -> (3) Cloudinary HTTPS.
    NEVER returns 200 OK with corrupt/HTML/JSON/0-byte data; errors always include `Cache-Control: no-store, max-age=0`.
    """
    sess_code = format_session_code(bs["session_token"]) if bs else f"PB_{export_id[:6].upper()}"

    fname = (bs.get("result_filename") if bs else "") or (rec.get("filename") if rec else "")
    local_fp = _is_valid_composite_local_file(fname)
    if local_fp:
        verified = _verify_local_image_file(local_fp)
        if verified:
            v_path, mt, _, etag = verified
            ext = ".png" if mt == "image/png" else ".jpg"
            return _stream_local_file_response(
                v_path,
                mt,
                request=request,
                attachment_filename=f"{sess_code}{ext}" if as_attachment else None,
                cache_control="private, max-age=300",
                etag=etag,
            )

    drive_fid = (
        (bs.get("drive_composite_file_id") if bs else "")
        or (bs.get("drive_file_id") if bs else "")
        or ""
    ).strip()
    if drive_fid:
        drive_fname = (bs.get("drive_composite_filename") if bs else "") or f"{sess_code}.png"
        ext = ".jpg" if drive_fname.lower().endswith((".jpg", ".jpeg")) else ".png"
        def_mt = "image/jpeg" if ext == ".jpg" else "image/png"
        resp = await _stream_drive_file_response(
            drive_fid,
            request=request,
            default_media_type=def_mt,
            attachment_filename=f"{sess_code}{ext}" if as_attachment else None,
            cache_control="private, max-age=300",
            require_image_magic=True,
        )
        if resp is not None:
            return resp

    remote = (
        (bs.get("cloudinary_image_url") if bs else "")
        or (rec.get("image_url") if rec else "")
        or (bs.get("result_image_url") if bs else "")
        or ""
    ).strip()
    if _is_cloudinary_cdn_url(remote) and not _is_blocked_demo_or_frame_url(remote):
        ext = ".jpg" if remote.lower().endswith((".jpg", ".jpeg")) else ".png"
        resp = await _stream_remote_url_response(
            remote,
            expected_prefix="image/",
            attachment_filename=f"{sess_code}{ext}" if as_attachment else None,
            cache_control="private, max-age=300",
            require_image_magic=True,
        )
        if resp is not None:
            return resp

    if _is_session_recently_processing(bs):
        return _no_store_json_error(
            503,
            "Ảnh đang hoàn tất và đồng bộ lên Google Drive, vui lòng thử lại sau vài giây.",
            status_tag="processing",
        )
    return _no_store_json_error(
        404,
        "Ảnh đã hết hạn lưu trữ hoặc chưa đồng bộ kịp.",
        status_tag="expired",
    )


@app.get("/api/exports/{export_id}/raw/{index}")
async def api_get_export_raw_photo(export_id: str, index: int, request: Request, download: int = 0):
    """
    Serve an individual raw photo (`1..N`) for a session when Cloudinary is unconfigured (local fallback).
    Enforces strict token isolation (`WHERE session_token = :export_id`), path-traversal guard, and magic-byte validation.
    """
    if index < 1 or index > 50:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh lẻ này.")
    bs, rec = _resolve_session_or_export(export_id)
    if not bs:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên chụp.")
    tok = bs["session_token"]
    sess_code = bs.get("session_code") or format_session_code(tok)
    raw_items = bs.get("raw_image_urls") or []
    target_item = next((it for it in raw_items if isinstance(it, dict) and int(it.get("index") or 0) == index), None)

    # If item has a Cloudinary URL, redirect cleanly to CDN
    if target_item and _is_cloudinary_cdn_url(str(target_item.get("secure_url") or "")):
        url = str(target_item["secure_url"]).strip()
        if download:
            url = build_cloudinary_attachment_url(url, f"{sess_code}_raw_{index}")
        return RedirectResponse(url=url, status_code=302)

    folder_id = (bs.get("photo_folder_id") or "").strip()
    if not folder_id:
        raise HTTPException(status_code=404, detail="Ảnh lẻ đã hết hạn lưu trữ.")
    folder_dir = (HOT_FOLDER_DIR / folder_id).resolve()
    if folder_dir.parent != HOT_FOLDER_DIR.resolve() or not folder_dir.is_dir():
        raise HTTPException(status_code=404, detail="Ảnh lẻ đã hết hạn lưu trữ.")

    chosen_path: Optional[Path] = None
    if target_item and target_item.get("local_name"):
        cand = (folder_dir / Path(str(target_item["local_name"])).name).resolve()
        if cand.parent == folder_dir and cand.is_file():
            chosen_path = cand
    if chosen_path is None:
        imgs = [
            p for p in folder_dir.iterdir()
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        ]
        imgs.sort(key=lambda p: (p.stat().st_mtime, p.name))
        if 1 <= index <= len(imgs):
            chosen_path = imgs[index - 1]
    if chosen_path is None:
        raise HTTPException(status_code=404, detail="Ảnh lẻ không còn trên máy chủ.")

    verified = _verify_local_image_file(chosen_path)
    if not verified:
        raise HTTPException(status_code=404, detail="Ảnh lẻ không hợp lệ hoặc đã hết hạn.")
    vpath, mt, _, etag = verified
    ext = ".png" if mt == "image/png" else ".jpg"
    return _stream_local_file_response(
        vpath,
        mt,
        request=request,
        attachment_filename=f"{sess_code}_raw_{index}{ext}" if download else None,
        cache_control="private, max-age=300",
        etag=etag,
    )


@app.get("/api/exports/{export_id}/image")
async def api_view_export_image(export_id: str, request: Request):
    """Inline chunked preview proxy: Local (>0B) -> Google Drive Service Account -> Cloudinary (zero RAM bloat)."""
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    return await _stream_verified_export_image(bs, rec, request=request, as_attachment=False, export_id=export_id)


@app.get("/api/exports/{export_id}/download")
async def api_download_export(export_id: str, request: Request):
    """Chunked download proxy returning `{session_code}.png` with strict Content-Type & >0 bytes."""
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    return await _stream_verified_export_image(bs, rec, request=request, as_attachment=True, export_id=export_id)


async def _stream_verified_export_video(
    bs: Optional[Dict[str, Any]],
    rec: Optional[Dict[str, Any]],
    *,
    request: Request,
    as_attachment: bool,
    export_id: str,
) -> StreamingResponse:
    """
    Memory-safe chunked video stream with HTTP Range (`206 Partial Content`, `Accept-Ranges: bytes`) for iOS Safari:
    Priority: (1) Local video file (>0B) -> (2) Google Drive `drive_video_file_id` -> (3) Cloudinary HTTPS.
    """
    sess_code = format_session_code(bs["session_token"]) if bs else f"PB_{export_id[:6].upper()}"

    # 1. Local video (> 0 bytes): .mp4, .webm, or .gif
    cand_names = [
        (bs.get("process_video_filename") if bs else "") or "",
        (rec.get("mp4_filename") if rec else "") or "",
        (rec.get("gif_filename") if rec else "") or "",
    ]
    for cname in cand_names:
        local_vp = _is_valid_video_local_file(cname)
        if local_vp:
            ext = local_vp.suffix.lower() or ".mp4"
            mt = _guess_video_mime(local_vp.name, fallback="video/mp4")
            return _stream_local_file_response(
                local_vp,
                mt,
                request=request,
                attachment_filename=f"{sess_code}_video{ext}" if as_attachment else None,
                cache_control="private, max-age=300",
            )

    # 2. Google Drive Service Account chunked Range stream
    drive_vid_id = (bs.get("drive_video_file_id") if bs else "") or ""
    if drive_vid_id:
        drive_vname = (bs.get("drive_video_filename") if bs else "") or f"{sess_code}_video.mp4"
        mt = _guess_video_mime(drive_vname, fallback="video/mp4")
        ext = ".webm" if mt == "video/webm" else (".gif" if mt == "image/gif" else ".mp4")
        resp = await _stream_drive_file_response(
            drive_vid_id,
            request=request,
            default_media_type=mt,
            attachment_filename=f"{sess_code}_video{ext}" if as_attachment else None,
            cache_control="private, max-age=300",
        )
        if resp is not None:
            return resp

    # 3. Cloudinary HTTPS chunked stream fallback
    remote = (
        (bs.get("cloudinary_video_url") if bs else "")
        or (rec.get("mp4_url") if rec else "")
        or (bs.get("process_video_url") if bs else "")
        or ""
    ).strip()
    if _is_cloudinary_cdn_url(remote):
        ext = ".webm" if remote.lower().endswith(".webm") else (".gif" if remote.lower().endswith(".gif") else ".mp4")
        resp = await _stream_remote_url_response(
            remote,
            attachment_filename=f"{sess_code}_video{ext}" if as_attachment else None,
            cache_control="private, max-age=300",
        )
        if resp is not None:
            return resp

    raise HTTPException(status_code=404, detail="Video không tồn tại hoặc đã hết hạn lưu trữ")


@app.get("/api/exports/{export_id}/video")
async def api_stream_export_video(export_id: str, request: Request, download: int = 0):
    """Inline iOS-Safari-compatible chunked video stream (`Accept-Ranges: bytes`), or attachment with `?download=1`."""
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    return await _stream_verified_export_video(
        bs,
        rec,
        request=request,
        as_attachment=bool(download),
        export_id=export_id,
    )


@app.get("/api/exports/{export_id}/gif")
async def api_download_export_gif(export_id: str, request: Request, download: int = 0):
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    sess_code = format_session_code(bs["session_token"]) if bs else f"PB_{export_id[:6].upper()}"
    gif_name = (rec.get("gif_filename") if rec else "") or ""
    if not gif_name and bs and (bs.get("process_video_filename") or "").lower().endswith(".gif"):
        gif_name = bs["process_video_filename"]
    gif_path = _is_valid_video_local_file(gif_name)
    if gif_path:
        return _stream_local_file_response(
            gif_path,
            "image/gif",
            request=request,
            attachment_filename=f"{sess_code}_boomerang.gif" if download else None,
        )
    drive_vid_id = (bs.get("drive_video_file_id") if bs else "") or ""
    drive_vname = (bs.get("drive_video_filename") if bs else "") or ""
    if drive_vid_id and drive_vname.lower().endswith(".gif"):
        resp = await _stream_drive_file_response(
            drive_vid_id,
            request=request,
            default_media_type="image/gif",
            attachment_filename=f"{sess_code}_boomerang.gif" if download else None,
        )
        if resp is not None:
            return resp
    remote = ((rec.get("gif_url") if rec else "") or "").strip()
    if remote.startswith(("http://", "https://")):
        resp = await _stream_remote_url_response(
            remote,
            expected_prefix="image/",
            attachment_filename=f"{sess_code}_boomerang.gif" if download else None,
        )
        if resp is not None:
            return resp
    raise HTTPException(status_code=404, detail="File Boomerang GIF không tồn tại")


@app.get("/api/exports/{export_id}/mp4")
async def api_download_export_mp4(export_id: str, request: Request, inline: int = 0):
    """Chunked MP4/WebM video endpoint (attachment by default, or inline with `?inline=1`, full HTTP Range support)."""
    bs, rec = _resolve_session_or_export(export_id, enforce_qr_expiry=False)
    return await _stream_verified_export_video(
        bs,
        rec,
        request=request,
        as_attachment=not bool(inline),
        export_id=export_id,
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app:app", host="0.0.0.0", port=port)
