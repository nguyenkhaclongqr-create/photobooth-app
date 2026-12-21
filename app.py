import asyncio
import json
import os
import secrets
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from authlib.integrations.starlette_client import OAuth
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from services.cloudinary_storage import (
    delete_frame_asset,
    is_cloudinary_configured,
    upload_frame_png,
)
from services.compositor import (
    compose_boomerang_gif,
    compose_photobooth_image,
    generate_qr_data_uri,
)
from services.database import (
    IS_SQLITE,
    authenticate_admin_user,
    authenticate_local_user,
    create_db_frame,
    delete_db_frame,
    get_db_frame,
    init_db,
    is_admin_env_configured,
    list_db_frames,
    register_local_user,
    seed_admin_from_env,
    update_db_frame,
    upsert_google_user,
)
from services.mock_camera import ensure_default_frames, generate_mock_session
from services.storage import (
    BASE_DIR,
    EXPORTS_DIR,
    FRAMES_DIR,
    HOT_FOLDER_DIR,
    delete_user_export,
    ensure_directories,
    get_export,
    get_lan_ip,
    get_settings,
    list_user_exports,
    register_export,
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
IS_HTTPS_ENV = bool(
    os.environ.get("RENDER")
    or ENV_BASE_URL.startswith("https://")
    or os.environ.get("RENDER_EXTERNAL_URL", "").startswith("https://")
)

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _event_loop
    _event_loop = asyncio.get_running_loop()
    ensure_directories()
    init_db()
    seed_admin_from_env()
    ensure_default_frames()
    if not scan_sessions():
        generate_mock_session(photo_count=6)
    try:
        _watcher.start()
    except Exception:
        pass
    try:
        yield
    finally:
        _watcher.stop()


app = FastAPI(title="Photobooth Studio Web App", lifespan=lifespan)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="pb_session",
    same_site="lax",
    https_only=IS_HTTPS_ENV,
    max_age=60 * 60 * 24 * 7,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ensure_directories()
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/frames", StaticFiles(directory=str(FRAMES_DIR)), name="frames")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")


# ---------- URL Resolution Helpers ----------

def _resolve_request_origin(request: Request) -> str:
    """Resolve scheme + host respecting Render/reverse-proxy X-Forwarded-* headers."""
    raw_proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    proto = raw_proto.split(",")[0].strip().lower()
    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or ""
    host = raw_host.split(",")[0].strip()
    if host:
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
    Resolve best URL for QR codes:
    1. ENV BASE_URL if set.
    2. Reverse proxy HTTPS/public host (e.g. https://xxx.onrender.com).
    3. RENDER_EXTERNAL_URL if set.
    4. Local Windows LAN IP (http://<LAN_IP>:<port>) so phones on same Wi-Fi can scan.
    """
    if ENV_BASE_URL:
        return ENV_BASE_URL

    origin = _resolve_request_origin(request)
    hostname = origin.split("://", 1)[-1].split(":")[0].lower()
    local_hosts = {"", "localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "testserver"}

    if hostname and hostname not in local_hosts:
        return origin

    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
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


class AdminLoginPayload(BaseModel):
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
    try:
        admin_user = authenticate_admin_user(payload.username, payload.password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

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
    full_name: str
    identifier: str  # Email or MSSV
    password: str


class LocalLoginPayload(BaseModel):
    identifier: str  # Email or MSSV
    password: str


@app.post("/auth/register")
async def auth_register(payload: RegisterPayload, request: Request):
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
    try:
        session_user = authenticate_local_user(
            identifier=payload.identifier,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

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

        session_user = upsert_google_user(
            google_id=str(userinfo.get("sub") or userinfo.get("email")),
            email=str(userinfo.get("email")).lower(),
            full_name=str(userinfo.get("name") or userinfo.get("email").split("@")[0]),
            avatar_url=str(userinfo.get("picture") or ""),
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
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin", response_class=HTMLResponse)
async def page_admin():
    return FileResponse(STATIC_DIR / "admin.html")


@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    return {"status": "ok"}


@app.get("/d/{export_id}", response_class=HTMLResponse)
async def page_download(export_id: str):
    return FileResponse(STATIC_DIR / "download.html")


# ---------- Live SSE Stream ----------

@app.get("/api/events")
async def sse_events(request: Request):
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
    public_base_url: Optional[str] = None
    studio_name: Optional[str] = None


@app.get("/api/info")
async def api_info(request: Request):
    lan_ip = get_lan_ip()
    port = request.url.port or int(os.environ.get("PORT", 8000))
    settings = get_settings()
    auto_url = _resolve_auto_base_url(request)
    is_public = not auto_url.startswith(f"http://{lan_ip}:") and "localhost" not in auto_url and "127.0.0.1" not in auto_url
    return {
        "lan_ip": lan_ip,
        "port": port,
        "is_public": is_public,
        "auto_base_url": auto_url,
        "effective_base_url": settings["public_base_url"] or auto_url,
        "hot_folder": str(HOT_FOLDER_DIR),
        "settings": settings,
    }


@app.post("/api/settings")
async def api_save_settings(
    payload: SettingsPayload,
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    updated = save_settings(payload.model_dump(exclude_none=True))
    _broadcast_event("settings_updated")
    return {"ok": True, "settings": updated}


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
    _broadcast_event("sessions_updated")
    return {"ok": True}


@app.get("/api/photo/{session_id}/{filename}")
async def api_get_photo(session_id: str, filename: str):
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/thumb/{session_id}/{filename}")
async def api_get_thumb(session_id: str, filename: str):
    path = resolve_photo_path(session_id, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    thumb = get_or_create_thumbnail(path, max_size=480)
    return FileResponse(thumb, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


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
async def api_user_sessions(user: Dict[str, Any] = Depends(require_google_user)):
    return {"sessions": scan_sessions(), "user": user}


@app.post("/api/upload-photos")
async def api_upload_photos(
    files: List[UploadFile] = File(...),
    session_id: Optional[str] = Form(None),
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Upload multiple JPG/PNG/WEBP photos from phone or computer (requires Google login)."""
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 ảnh để tải lên")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="Tối đa 20 ảnh mỗi lượt tải lên")

    session_dir = _make_safe_session_dir("Upload", session_id)
    saved_items: List[Dict[str, str]] = []

    for up in files:
        raw = await up.read()
        if not raw or len(raw) > 25 * 1024 * 1024:
            continue
        try:
            with Image.open(BytesIO(raw)) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                fname = f"UP_{uuid.uuid4().hex[:8]}.jpg"
                img.save(session_dir / fname, "JPEG", quality=92, optimize=True)
                saved_items.append({
                    "filename": fname,
                    "url": f"/api/photo/{quote(session_dir.name)}/{quote(fname)}",
                    "thumb_url": f"/api/thumb/{quote(session_dir.name)}/{quote(fname)}",
                })
        except Exception:
            continue

    if not saved_items:
        if not list(session_dir.iterdir()):
            shutil.rmtree(session_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="Không có file ảnh hợp lệ nào (hãy chọn JPG, PNG hoặc WEBP)")

    _broadcast_event("sessions_updated", {"session_id": session_dir.name})
    return {
        "ok": True,
        "session_id": session_dir.name,
        "photo_count": len(saved_items),
        "files": [item["filename"] for item in saved_items],
        "photos": saved_items,
    }


@app.post("/api/camera-capture")
async def api_camera_capture(
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    user: Dict[str, Any] = Depends(require_google_user),
):
    """Save a single live webcam/selfie capture (already filtered on client canvas) into the active camera tray."""
    raw = await file.read()
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Ảnh chụp không hợp lệ")

    session_dir = _make_safe_session_dir("Camera", session_id)
    try:
        with Image.open(BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
            fname = f"CAM_{uuid.uuid4().hex[:8]}.jpg"
            img.save(session_dir / fname, "JPEG", quality=93, optimize=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể xử lý ảnh chụp: {exc}")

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
    """Allow logged-in student to delete a shot from their tray and retake it."""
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

async def _upload_frame_asset(upload: UploadFile) -> Dict[str, Any]:
    content = await upload.read()
    try:
        return upload_frame_png(content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể tải khung ảnh lên hệ thống lưu trữ: {exc}")


def _parse_slots_json(slots_str: str) -> List[Dict[str, Any]]:
    try:
        data = json.loads(slots_str)
        if not isinstance(data, list) or len(data) == 0:
            raise ValueError("Cần ít nhất 1 ô ảnh trên khung")
        return data
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Cấu hình ô ảnh không hợp lệ: {exc}")


@app.get("/api/frames")
async def api_list_frames():
    return {"frames": list_db_frames()}


@app.post("/api/frames")
async def api_create_frame(
    name: str = Form(...),
    slots: str = Form(...),
    bg_color: str = Form("#ffffff"),
    file: UploadFile = File(...),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    parsed_slots = _parse_slots_json(slots)
    uploaded = await _upload_frame_asset(file)
    record = create_db_frame(
        name=name,
        image_url=uploaded["image_url"],
        cloudinary_public_id=uploaded["cloudinary_public_id"],
        filename=uploaded["filename"],
        slots=parsed_slots,
        bg_color=bg_color,
        width=1200,
        height=1800,
    )
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": record}


async def _handle_update_frame(
    frame_id: str,
    name: str,
    slots: str,
    bg_color: str,
    file: Optional[UploadFile],
):
    existing = get_db_frame(frame_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")

    parsed_slots = _parse_slots_json(slots)
    new_url = None
    new_pub_id = None
    new_filename = None
    if file is not None and file.filename:
        uploaded = await _upload_frame_asset(file)
        new_url = uploaded["image_url"]
        new_pub_id = uploaded["cloudinary_public_id"]
        new_filename = uploaded["filename"]
        # Clean up replaced asset
        delete_frame_asset(
            cloudinary_public_id=existing.get("cloudinary_public_id"),
            filename=existing.get("filename"),
            is_default=existing.get("is_default", False),
        )

    updated = update_db_frame(
        frame_id=frame_id,
        name=name,
        slots=parsed_slots,
        bg_color=bg_color,
        image_url=new_url,
        cloudinary_public_id=new_pub_id,
        filename=new_filename,
    )
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": updated}


@app.put("/api/frames/{frame_id}")
async def api_update_frame_put(
    frame_id: str,
    name: str = Form(...),
    slots: str = Form(...),
    bg_color: str = Form("#ffffff"),
    file: Optional[UploadFile] = File(None),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    return await _handle_update_frame(frame_id, name, slots, bg_color, file)


@app.patch("/api/frames/{frame_id}")
async def api_update_frame_patch(
    frame_id: str,
    name: str = Form(...),
    slots: str = Form(...),
    bg_color: str = Form("#ffffff"),
    file: Optional[UploadFile] = File(None),
    admin: Dict[str, Any] = Depends(require_admin_user),
):
    return await _handle_update_frame(frame_id, name, slots, bg_color, file)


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
    _broadcast_event("frames_updated")
    return {"ok": True}


# ---------- Export 300 DPI + Boomerang GIF + QR (Requires Google Login -> 401) ----------

class StickerItem(BaseModel):
    type: str
    x: float
    y: float
    size: float = 0.11


class ExportPayload(BaseModel):
    session_id: str
    frame_id: str
    photos: List[str]
    filter: str = "original"
    footer_text: str = ""
    footer_color: str = "auto"
    stickers: List[StickerItem] = []


def _format_export_response(rec: Dict[str, Any], request: Request) -> Dict[str, Any]:
    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    eid = rec["id"]
    download_page_url = f"{base_url}/d/{eid}"
    gif_name = rec.get("gif_filename") or ""
    has_gif = bool(gif_name and (EXPORTS_DIR / gif_name).exists())
    return {
        "export_id": eid,
        "frame_name": rec.get("frame_name", ""),
        "footer_text": rec.get("footer_text", ""),
        "created_at": rec.get("created_at", ""),
        "image_url": f"/exports/{rec['filename']}",
        "download_url": f"/api/exports/{eid}/download",
        "gif_url": f"/exports/{gif_name}" if has_gif else None,
        "gif_download_url": f"/api/exports/{eid}/gif" if has_gif else None,
        "qr_url": download_page_url,
        "qr_data_uri": generate_qr_data_uri(download_page_url),
        "width": 1200,
        "height": 1800,
        "dpi": 300,
    }


@app.post("/api/export")
async def api_export(
    payload: ExportPayload,
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    frame = get_db_frame(payload.frame_id)
    if not frame:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khung đã chọn")

    needed = len(frame.get("slots", []))
    if len(payload.photos) < needed:
        raise HTTPException(
            status_code=400,
            detail=f"Khung này cần {needed} ảnh (bạn mới chọn {len(payload.photos)})",
        )

    photo_paths: List[Path] = []
    for fname in payload.photos[:needed]:
        resolved = resolve_photo_path(payload.session_id, fname)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy ảnh: {fname}")
        photo_paths.append(resolved)

    export_id = uuid.uuid4().hex[:10]
    export_id, output_path = compose_photobooth_image(
        photo_paths=photo_paths,
        frame=frame,
        photo_filter=payload.filter,
        footer_text=payload.footer_text,
        footer_color=payload.footer_color,
        stickers=[s.model_dump() for s in payload.stickers],
        target_width=1200,
        target_height=1800,
        dpi=300,
        export_id=export_id,
    )

    gif_path = compose_boomerang_gif(
        photo_paths=photo_paths,
        export_id=export_id,
        photo_filter=payload.filter,
        footer_text=payload.footer_text,
        frame_name=frame.get("name", "PHOTOBOOTH"),
    )

    rec = register_export(
        export_id=export_id,
        filename=output_path.name,
        gif_filename=gif_path.name if gif_path else None,
        frame_name=frame["name"],
        session_id=payload.session_id,
        user_id=user["id"],
        user_email=user.get("email") or user.get("identifier", ""),
        user_name=user.get("name", ""),
        footer_text=payload.footer_text,
    )

    return {"ok": True, **_format_export_response(rec, request)}


# ---------- Personal Album ("Album của tôi", Requires Google Login -> 401) ----------

@app.get("/api/album")
async def api_user_album(
    request: Request,
    user: Dict[str, Any] = Depends(require_google_user),
):
    items = list_user_exports(
        user["id"],
        user.get("email") or user.get("identifier", ""),
        user.get("google_id", ""),
    )
    return {
        "ok": True,
        "count": len(items),
        "items": [_format_export_response(rec, request) for rec in items],
    }


@app.delete("/api/album/{export_id}")
async def api_delete_album_item(
    export_id: str,
    user: Dict[str, Any] = Depends(require_google_user),
):
    ok = delete_user_export(
        export_id,
        user["id"],
        user.get("email") or user.get("identifier", ""),
        user.get("google_id", ""),
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh trong Album của bạn")
    return {"ok": True}


# ---------- Public QR Download Landing Data (/d/{export_id}) ----------

@app.get("/api/exports/{export_id}")
async def api_get_export(export_id: str):
    rec = get_export(export_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Ảnh không tồn tại hoặc đã hết hạn")
    gif_name = rec.get("gif_filename") or ""
    has_gif = bool(gif_name and (EXPORTS_DIR / gif_name).exists())
    return {
        "ok": True,
        "export_id": rec["id"],
        "frame_name": rec["frame_name"],
        "footer_text": rec.get("footer_text", ""),
        "created_at": rec["created_at"],
        "image_url": f"/exports/{rec['filename']}",
        "download_url": f"/api/exports/{rec['id']}/download",
        "gif_url": f"/exports/{gif_name}" if has_gif else None,
        "gif_download_url": f"/api/exports/{rec['id']}/gif" if has_gif else None,
    }


@app.get("/api/exports/{export_id}/download")
async def api_download_export(export_id: str):
    rec = get_export(export_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh")
    file_path = EXPORTS_DIR / rec["filename"]
    return FileResponse(
        file_path,
        media_type="image/jpeg",
        filename=f"Photobooth_{export_id}.jpg",
        headers={"Content-Disposition": f'attachment; filename="Photobooth_{export_id}.jpg"'},
    )


@app.get("/api/exports/{export_id}/gif")
async def api_download_export_gif(export_id: str):
    rec = get_export(export_id)
    if not rec or not rec.get("gif_filename"):
        raise HTTPException(status_code=404, detail="Không tìm thấy file Boomerang GIF")
    gif_path = EXPORTS_DIR / rec["gif_filename"]
    if not gif_path.exists():
        raise HTTPException(status_code=404, detail="File Boomerang GIF không tồn tại")
    return FileResponse(
        gif_path,
        media_type="image/gif",
        filename=f"Photobooth_Boomerang_{export_id}.gif",
        headers={"Content-Disposition": f'attachment; filename="Photobooth_Boomerang_{export_id}.gif"'},
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app:app", host="0.0.0.0", port=port)
