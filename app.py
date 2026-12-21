import asyncio
import json
import os
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel

from services.compositor import compose_photobooth_image, generate_qr_data_uri
from services.mock_camera import ensure_default_frames, generate_mock_session
from services.storage import (
    BASE_DIR,
    EXPORTS_DIR,
    FRAMES_DIR,
    HOT_FOLDER_DIR,
    create_frame,
    delete_frame,
    ensure_directories,
    get_export,
    get_frame,
    get_lan_ip,
    get_settings,
    list_frames,
    register_export,
    save_settings,
    update_frame,
)
from services.watcher import (
    HotFolderWatcher,
    ROOT_SESSION_ID,
    get_or_create_thumbnail,
    resolve_photo_path,
    scan_sessions,
)

STATIC_DIR = BASE_DIR / "static"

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
    ensure_default_frames()
    # If hot_folder is completely empty on first launch, create 1 starter mock session so user can test immediately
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
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ensure_directories()
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/frames", StaticFiles(directory=str(FRAMES_DIR)), name="frames")
app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")


# ---------- Pages ----------

@app.get("/", response_class=HTMLResponse)
async def page_customer():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin", response_class=HTMLResponse)
async def page_admin():
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/health")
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


# ---------- System Info & Settings ----------

class SettingsPayload(BaseModel):
    public_base_url: Optional[str] = None
    studio_name: Optional[str] = None


def _resolve_auto_base_url(request: Request) -> str:
    """
    Auto-detect the best public URL for QR codes:
    1. When deployed behind a proxy (Render, Railway, Nginx, Cloudflare): use X-Forwarded-Proto + X-Forwarded-Host / Host.
    2. Fallback to RENDER_EXTERNAL_URL env var if set.
    3. When running locally on Windows (localhost / 127.0.0.1): use LAN IP so phones on same Wi-Fi can scan.
    """
    raw_proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    proto = raw_proto.split(",")[0].strip().lower()

    raw_host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or ""
    host = raw_host.split(",")[0].strip()

    hostname = host.split(":")[0].strip().lower() if host else ""
    local_hosts = {"", "localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "testserver"}

    if hostname and hostname not in local_hosts:
        return f"{proto}://{host}".rstrip("/")

    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        return render_url

    lan_ip = get_lan_ip()
    port = request.url.port or int(os.environ.get("PORT", 8000))
    return f"http://{lan_ip}:{port}"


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
async def api_save_settings(payload: SettingsPayload):
    updated = save_settings(payload.model_dump(exclude_none=True))
    _broadcast_event("settings_updated")
    return {"ok": True, "settings": updated}


# ---------- Sessions & Photos ----------

@app.get("/api/sessions")
async def api_list_sessions():
    return {"sessions": scan_sessions(), "hot_folder": str(HOT_FOLDER_DIR)}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    if session_id == ROOT_SESSION_ID:
        # Delete loose images directly inside hot_folder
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


# ---------- Mock Camera ----------

class MockShootPayload(BaseModel):
    photo_count: int = 6


@app.post("/api/mock-shoot")
async def api_mock_shoot(payload: Optional[MockShootPayload] = None):
    count = payload.photo_count if payload else 6
    result = generate_mock_session(photo_count=count)
    _broadcast_event("sessions_updated", {"session_id": result["session_id"]})
    return {"ok": True, **result}


@app.post("/api/upload-photos")
async def api_upload_photos(files: List[UploadFile] = File(...)):
    """Allow users/testers to upload photos directly from their phone or PC into a new session."""
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 ảnh để tải lên")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="Tối đa 20 ảnh mỗi lượt tải lên")

    HOT_FOLDER_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_name = f"Upload_{ts}"
    session_dir = HOT_FOLDER_DIR / session_name
    suffix = 1
    while session_dir.exists():
        session_name = f"Upload_{ts}_{suffix}"
        session_dir = HOT_FOLDER_DIR / session_name
        suffix += 1
    session_dir.mkdir(parents=True, exist_ok=True)

    saved_files: List[str] = []
    for idx, up in enumerate(files, start=1):
        raw = await up.read()
        if not raw or len(raw) > 25 * 1024 * 1024:
            continue
        try:
            with Image.open(BytesIO(raw)) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                # Cap extreme phone camera dimensions slightly to keep Render RAM/disk happy while staying super crisp
                img.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                fname = f"PHOTO_{idx:02d}.jpg"
                img.save(session_dir / fname, "JPEG", quality=92, optimize=True)
                saved_files.append(fname)
        except Exception:
            continue

    if not saved_files:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="Không có file ảnh hợp lệ nào (hãy chọn JPG, PNG hoặc WEBP)")

    _broadcast_event("sessions_updated", {"session_id": session_name})
    return {
        "ok": True,
        "session_id": session_name,
        "photo_count": len(saved_files),
        "files": saved_files,
    }


# ---------- Frames CRUD ----------

def _format_frame(fr: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(fr)
    out["image_url"] = f"/frames/{fr['filename']}?v={fr.get('updated_at', '')}"
    return out


async def _save_uploaded_png(upload: UploadFile) -> str:
    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail="File ảnh trống")
    if len(content) > 30 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File ảnh quá lớn (tối đa 30MB)")

    filename = f"frame_{uuid.uuid4().hex[:10]}.png"
    dest = FRAMES_DIR / filename
    try:
        from io import BytesIO
        with Image.open(BytesIO(content)) as img:
            rgba = img.convert("RGBA")
            rgba.save(dest, format="PNG")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"File ảnh không hợp lệ (hãy chọn file PNG): {exc}")
    return filename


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
    return {"frames": [_format_frame(f) for f in list_frames()]}


@app.post("/api/frames")
async def api_create_frame(
    name: str = Form(...),
    slots: str = Form(...),
    bg_color: str = Form("#ffffff"),
    file: UploadFile = File(...),
):
    parsed_slots = _parse_slots_json(slots)
    saved_filename = await _save_uploaded_png(file)
    record = create_frame(
        name=name,
        filename=saved_filename,
        slots=parsed_slots,
        bg_color=bg_color,
        output_width=1200,
        output_height=1800,
    )
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": _format_frame(record)}


@app.put("/api/frames/{frame_id}")
async def api_update_frame(
    frame_id: str,
    name: str = Form(...),
    slots: str = Form(...),
    bg_color: str = Form("#ffffff"),
    file: Optional[UploadFile] = File(None),
):
    existing = get_frame(frame_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")

    parsed_slots = _parse_slots_json(slots)
    new_filename = None
    if file is not None and file.filename:
        new_filename = await _save_uploaded_png(file)

    updated = update_frame(
        frame_id=frame_id,
        name=name,
        filename=new_filename,
        slots=parsed_slots,
        bg_color=bg_color,
    )
    _broadcast_event("frames_updated")
    return {"ok": True, "frame": _format_frame(updated)}


@app.delete("/api/frames/{frame_id}")
async def api_delete_frame(frame_id: str):
    ok = delete_frame(frame_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy khung ảnh")
    _broadcast_event("frames_updated")
    return {"ok": True}


# ---------- Export & QR ----------

class ExportPayload(BaseModel):
    session_id: str
    frame_id: str
    photos: List[str]
    filter: str = "none"


@app.post("/api/export")
async def api_export(payload: ExportPayload, request: Request):
    frame = get_frame(payload.frame_id)
    if not frame:
        raise HTTPException(status_code=404, detail="Không tìm thấy mẫu khung đã chọn")

    needed = len(frame.get("slots", []))
    if len(payload.photos) < needed:
        raise HTTPException(status_code=400, detail=f"Khung này cần {needed} ảnh (bạn mới chọn {len(payload.photos)})")

    photo_paths: List[Path] = []
    for fname in payload.photos[:needed]:
        resolved = resolve_photo_path(payload.session_id, fname)
        if not resolved:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy ảnh: {fname}")
        photo_paths.append(resolved)

    export_id, output_path = compose_photobooth_image(
        photo_paths=photo_paths,
        frame=frame,
        photo_filter=payload.filter,
        target_width=1200,
        target_height=1800,
        dpi=300,
    )
    register_export(export_id, output_path.name, frame["name"], payload.session_id)

    settings = get_settings()
    base_url = settings["public_base_url"] or _resolve_auto_base_url(request)
    download_page_url = f"{base_url}/d/{export_id}"
    qr_data_uri = generate_qr_data_uri(download_page_url)

    return {
        "ok": True,
        "export_id": export_id,
        "image_url": f"/exports/{output_path.name}",
        "download_url": f"/api/exports/{export_id}/download",
        "qr_url": download_page_url,
        "qr_data_uri": qr_data_uri,
        "width": 1200,
        "height": 1800,
        "dpi": 300,
    }


@app.get("/api/exports/{export_id}")
async def api_get_export(export_id: str):
    rec = get_export(export_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Ảnh không tồn tại hoặc đã hết hạn")
    return {
        "ok": True,
        "export_id": rec["id"],
        "frame_name": rec["frame_name"],
        "created_at": rec["created_at"],
        "image_url": f"/exports/{rec['filename']}",
        "download_url": f"/api/exports/{rec['id']}/download",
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


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app:app", host="0.0.0.0", port=port)
