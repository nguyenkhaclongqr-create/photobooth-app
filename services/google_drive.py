import io
import json
import logging
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

T = TypeVar("T")

DRIVE_MAX_RETRIES = 3
DRIVE_RETRY_BASE_DELAY_SEC = 1.2


def _is_retryable_drive_error(exc: Exception) -> bool:
    """Detect transient network, timeout, or Google API 429/5xx errors eligible for retry."""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    status = None
    resp = getattr(exc, "resp", None)
    if resp is not None:
        try:
            status = int(getattr(resp, "status", None) or (resp.get("status") if isinstance(resp, dict) else 0) or 0)
        except (TypeError, ValueError):
            status = None
    if status is None:
        status = getattr(exc, "status_code", None)
    if status in (408, 429, 500, 502, 503, 504):
        return True
    msg = str(exc).lower()
    transient_tokens = ("429", "rate limit", "user rate limit", "quota", "timeout", "timed out", "temporarily unavailable", "502", "503", "504", "500", "reset by peer", "broken pipe", "ssl")
    return any(tok in msg for tok in transient_tokens)


def _execute_with_retry(
    fn: Callable[[], T],
    label: str,
    max_attempts: int = DRIVE_MAX_RETRIES,
    base_delay: float = DRIVE_RETRY_BASE_DELAY_SEC,
) -> T:
    """Execute a Google Drive API call with up to `max_attempts` retries and exponential backoff."""
    attempts = max(1, int(max_attempts))
    last_exc: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt >= attempts or not _is_retryable_drive_error(exc):
                logger.warning("Google Drive %s failed on attempt %d/%d: %s", label, attempt, attempts, exc)
                raise
            delay = base_delay * (2 ** (attempt - 1))
            logger.warning(
                "Google Drive %s transient error on attempt %d/%d (%s) — retrying in %.1fs...",
                label,
                attempt,
                attempts,
                exc,
                delay,
            )
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc

logger = logging.getLogger("photobooth.google_drive")

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]


def _sanitize_segment(raw: str, fallback: str = "Khach", max_len: int = 40) -> str:
    """
    Convert Vietnamese / arbitrary strings into clean, filesystem & Drive-safe ASCII segments.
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


def get_drive_root_folder_id() -> str:
    """
    Read target Google Drive Folder ID strictly from environment variables.
    Supports both GOOGLE_DRIVE_FOLDER_ID (primary) and GOOGLE_DRIVE_ROOT_FOLDER_ID (alias).
    """
    return (
        os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
        or os.environ.get("GOOGLE_DRIVE_ROOT_FOLDER_ID", "").strip()
    )


def format_session_code(session_token: str) -> str:
    """
    Build canonical short uppercase session_code prefixed with `PB_`, e.g. `PB_A1B2C3`.
    """
    raw = (session_token or "").strip().upper()
    if raw.startswith("PB_"):
        tail = re.sub(r"[^A-Z0-9]", "", raw[3:])[:8]
        return f"PB_{tail}" if tail else "PB_SESSION"
    clean = re.sub(r"[^A-Z0-9]", "", raw)
    if not clean:
        return "PB_SESSION"
    if clean.startswith("PB") and len(clean) >= 8:
        return f"PB_{clean[2:8]}"
    return f"PB_{clean[:6]}"


def build_drive_folder_name(customer_class: str, customer_name: str, session_token: str) -> str:
    """Build clean Drive subfolder name starting with `session_code`: `{session_code}_{class}_{name}`."""
    code_part = format_session_code(session_token)
    cls_part = _sanitize_segment(customer_class, fallback="", max_len=24).upper()
    name_part = _sanitize_segment(customer_name, fallback="Khach", max_len=36)
    if cls_part:
        return f"{code_part}_{cls_part}_{name_part}"
    return f"{code_part}_{name_part}"


def build_drive_filename(
    session_code: str,
    group_name: str,
    file_type: str,
    ext: str,
) -> str:
    """
    Build canonical Google Drive filename starting strictly with `{session_code}`:
      - Original photos:  `{session_code}_raw_1.jpg`, `{session_code}_raw_2.jpg`, ...
      - Final composite:  `{session_code}_final.png`
      - Video:            `{session_code}_video.mp4`
      - Paired strip:     `{session_code}_print_paired.png`
    """
    code_part = format_session_code(session_code)
    type_part = re.sub(r"[^A-Za-z0-9_]", "", (file_type or "file").strip().lower())[:28] or "file"
    clean_ext = re.sub(r"[^A-Za-z0-9]", "", (ext or "jpg").lstrip(".").lower())[:8] or "jpg"
    if clean_ext == "jpeg":
        clean_ext = "jpg"
    return f"{code_part}_{type_part}.{clean_ext}"


def build_drive_view_url(file_id: str) -> str:
    fid = (file_id or "").strip()
    return f"https://drive.google.com/file/d/{fid}/view" if fid else ""


def build_drive_folder_url(folder_id: str) -> str:
    fid = (folder_id or "").strip()
    return f"https://drive.google.com/drive/folders/{fid}" if fid else ""


def is_google_drive_configured() -> bool:
    return bool(
        os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        and get_drive_root_folder_id()
    )


def _parse_service_account_json(raw_json: str) -> Optional[Dict[str, Any]]:
    raw = (raw_json or "").strip()
    if not raw:
        return None
    try:
        info = json.loads(raw)
        if isinstance(info, dict) and isinstance(info.get("private_key"), str):
            info["private_key"] = info["private_key"].replace("\\n", "\n")
        return info if isinstance(info, dict) else None
    except Exception as exc:
        logger.warning("Invalid GOOGLE_SERVICE_ACCOUNT_JSON format: %s", exc)
        return None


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

    info = _parse_service_account_json(raw_json)
    if not info:
        return None
    try:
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

    def _op() -> str:
        res = service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
        return str(res["id"])

    return _execute_with_retry(_op, f"create_folder({name})")


def _ensure_anyone_reader_permission(service: Any, file_id: str) -> None:
    """Optional share-by-link permission (not required since backend proxies via Service Account)."""
    try:
        service.permissions().create(
            fileId=file_id,
            body={"type": "anyone", "role": "reader"},
            supportsAllDrives=True,
        ).execute()
    except Exception as exc:
        logger.debug("Optional anyone-reader permission skipped for %s: %s", file_id, exc)


def _upload_bytes(
    service: Any,
    name: str,
    data: bytes,
    mime_type: str,
    parent_id: str,
    share_public: bool = False,
) -> str:
    def _op() -> str:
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

    file_id = _execute_with_retry(_op, f"upload_bytes({name})")
    if share_public:
        _ensure_anyone_reader_permission(service, file_id)
    return file_id


def _ensure_session_folder(
    service: Any,
    root_id: str,
    existing_folder_id: str,
    customer_class: str,
    customer_name: str,
    session_token: str,
) -> str:
    if (existing_folder_id or "").strip():
        return existing_folder_id.strip()
    folder_name = build_drive_folder_name(customer_class, customer_name, session_token)
    folder_id = _create_folder(service, folder_name, root_id)
    return folder_id


def upload_single_file_to_drive(
    *,
    session_code: str,
    group_name: str,
    file_type: str,
    file_bytes: bytes,
    ext: str,
    mime_type: str,
    customer_class: str = "",
    existing_folder_id: str = "",
    drive_service: Any = None,
    root_folder_id: Optional[str] = None,
    share_public: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Upload a single original photo, composite image, or MP4/WebM video into GOOGLE_DRIVE_FOLDER_ID
    (grouped inside the session subfolder `{session_code}_{class}_{group_name}`).
    Non-fatal: logs warning and returns None if unconfigured, empty (0 bytes), or on network failure.
    """
    root_id = (root_folder_id or get_drive_root_folder_id()).strip()
    if not root_id:
        logger.debug("GOOGLE_DRIVE_FOLDER_ID not configured; skipping Drive upload for %s.", session_code)
        return None

    service = drive_service or _build_drive_service()
    if service is None:
        logger.debug("GOOGLE_SERVICE_ACCOUNT_JSON not configured; skipping Drive upload for %s.", session_code)
        return None

    if not file_bytes or len(file_bytes) <= 0:
        logger.warning("Refusing to upload 0-byte file to Drive (%s / %s).", session_code, file_type)
        return None

    try:
        folder_id = _ensure_session_folder(
            service=service,
            root_id=root_id,
            existing_folder_id=existing_folder_id,
            customer_class=customer_class,
            customer_name=group_name,
            session_token=session_code,
        )
        filename = build_drive_filename(session_code, group_name, file_type, ext)
        file_id = _upload_bytes(service, filename, file_bytes, mime_type, folder_id, share_public=share_public)
        return {
            "folder_id": folder_id,
            "folder_url": build_drive_folder_url(folder_id),
            "file_id": file_id,
            "filename": filename,
            "view_url": build_drive_view_url(file_id),
        }
    except Exception as exc:
        logger.warning(
            "Google Drive single-file upload failed (%s / %s): %s",
            session_code,
            file_type,
            exc,
        )
        return None


def upload_session_to_google_drive(
    *,
    session_token: str,
    customer_class: str,
    customer_name: str,
    composed_png_bytes: bytes,
    paired_strip_png_bytes: Optional[bytes] = None,
    process_video_path: Optional[Path] = None,
    original_photo_paths: Optional[List[Path]] = None,
    existing_folder_id: str = "",
    already_uploaded_originals: Optional[List[str]] = None,
    drive_service: Any = None,
    root_folder_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Archive all 3 file types of a completed photobooth session into GOOGLE_DRIVE_FOLDER_ID:
      1. Composite final image: `{session_code}_{ten_nhom}_anh_ghep.png` (+ optional `_in_ghep_doi.png`)
      2. Process video:         `{session_code}_{ten_nhom}_video.mp4` (or `.gif`)
      3. Original photos:       `{session_code}_{ten_nhom}_goc_01.jpg` ... (skips any already uploaded in real time)
    Returns Drive IDs & links for persistence in PostgreSQL. Never raises on config/network errors.
    """
    root_id = (root_folder_id or get_drive_root_folder_id()).strip()
    if not root_id:
        logger.info("GOOGLE_DRIVE_FOLDER_ID not configured; skipping Drive archive.")
        return None

    service = drive_service or _build_drive_service()
    if service is None:
        logger.info("GOOGLE_SERVICE_ACCOUNT_JSON not configured; skipping Drive archive.")
        return None

    group_label = f"{customer_class} {customer_name}".strip() or customer_name or "Khach"
    already_set = {str(x) for x in (already_uploaded_originals or [])}
    try:
        session_folder_id = _ensure_session_folder(
            service=service,
            root_id=root_id,
            existing_folder_id=existing_folder_id,
            customer_class=customer_class,
            customer_name=customer_name,
            session_token=session_token,
        )
        uploaded_files: List[str] = []
        composite_file_id = ""
        composite_file_name = ""
        video_file_id = ""
        video_file_name = ""
        original_entries: List[Dict[str, str]] = []
        sess_code = format_session_code(session_token)

        # 1. Master 300 DPI Lossless Composite PNG: `{session_code}_final.png` (share anyone/reader)
        if composed_png_bytes and len(composed_png_bytes) > 0:
            cname = build_drive_filename(sess_code, group_label, "final", "png")
            composite_file_id = _upload_bytes(
                service, cname, composed_png_bytes, "image/png", session_folder_id, share_public=True
            )
            composite_file_name = cname
            uploaded_files.append(cname)

        # 2. Paired 1200x1800 strip print PNG (if strip_2x6 & printing included)
        if paired_strip_png_bytes and len(paired_strip_png_bytes) > 0:
            pname = build_drive_filename(sess_code, group_label, "print_paired", "png")
            _upload_bytes(service, pname, paired_strip_png_bytes, "image/png", session_folder_id, share_public=False)
            uploaded_files.append(pname)

        # 3. Process Video: `{session_code}_video.mp4` / `.webm` / `.gif` (strictly >0 bytes, share anyone/reader)
        if process_video_path and process_video_path.exists():
            try:
                v_size = process_video_path.stat().st_size
            except OSError:
                v_size = 0
            if v_size > 0:
                ext = process_video_path.suffix.lower().lstrip(".") or "mp4"
                vmime = (
                    "video/mp4"
                    if ext == "mp4"
                    else ("video/webm" if ext == "webm" else "image/gif")
                )
                vname = build_drive_filename(sess_code, group_label, "video", ext)
                video_file_id = _upload_bytes(
                    service, vname, process_video_path.read_bytes(), vmime, session_folder_id, share_public=True
                )
                video_file_name = vname
                uploaded_files.append(vname)

        # 4. Original photos not yet uploaded during capture: `{session_code}_raw_1.jpg`, `_raw_2.jpg`, ...
        valid_originals = [p for p in (original_photo_paths or []) if p and p.exists()]
        for idx, p in enumerate(valid_originals, start=1):
            if p.name in already_set:
                continue
            ext = p.suffix.lower().lstrip(".") or "jpg"
            mime = "image/png" if ext == "png" else ("image/webp" if ext == "webp" else "image/jpeg")
            oname = build_drive_filename(sess_code, group_label, f"raw_{idx}", ext)
            fid = _upload_bytes(service, oname, p.read_bytes(), mime, session_folder_id)
            uploaded_files.append(oname)
            original_entries.append({
                "local_filename": p.name,
                "file_name": oname,
                "drive_filename": oname,
                "file_id": fid,
                "view_url": build_drive_view_url(fid),
            })

        return {
            "session_code": sess_code,
            "folder_id": session_folder_id,
            "folder_name": build_drive_folder_name(customer_class, customer_name, session_token),
            "folder_url": build_drive_folder_url(session_folder_id),
            "composite_file_id": composite_file_id,
            "composite_file_name": composite_file_name,
            "composite_url": build_drive_view_url(composite_file_id),
            "video_file_id": video_file_id,
            "video_file_name": video_file_name,
            "video_url": build_drive_view_url(video_file_id),
            "original_files": original_entries,
            "uploaded_files": uploaded_files,
        }
    except Exception as exc:
        logger.warning("Google Drive upload failed for session %s (non-fatal fallback): %s", session_token, exc)
        return None


def _build_drive_credentials():
    raw_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_json:
        return None
    try:
        from google.oauth2 import service_account
    except ImportError:
        return None
    info = _parse_service_account_json(raw_json)
    if not info:
        return None
    try:
        return service_account.Credentials.from_service_account_info(info, scopes=DRIVE_SCOPES)
    except Exception as exc:
        logger.warning("Failed to build Google Drive credentials: %s", exc)
        return None


def get_drive_file_metadata(file_id: str, drive_service: Any = None) -> Optional[Dict[str, Any]]:
    """Fetch lightweight file metadata (`size`, `mimeType`, `name`) without loading file bytes into RAM."""
    fid = (file_id or "").strip()
    if not fid:
        return None
    service = drive_service or _build_drive_service()
    if service is None:
        return None
    try:
        def _op() -> Dict[str, Any]:
            meta = service.files().get(fileId=fid, fields="id,name,mimeType,size", supportsAllDrives=True).execute()
            return {
                "id": str(meta.get("id") or fid),
                "name": str(meta.get("name") or ""),
                "mimeType": str(meta.get("mimeType") or "application/octet-stream"),
                "size": int(meta.get("size") or 0),
            }

        return _execute_with_retry(_op, f"metadata({fid})")
    except Exception as exc:
        logger.warning("Google Drive metadata fetch failed for file_id=%s: %s", fid, exc)
        return None


MIN_VALID_IMAGE_BYTES = 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"


def detect_valid_image_magic(head: bytes) -> Optional[str]:
    """Return canonical image MIME type ONLY if header matches PNG or JPEG magic bytes."""
    if not head or len(head) < 8:
        return None
    if head.startswith(PNG_MAGIC):
        return "image/png"
    if head.startswith(JPEG_MAGIC):
        return "image/jpeg"
    return None


def open_drive_file_stream(
    file_id: str,
    byte_range: Optional[Tuple[int, int]] = None,
    chunk_size: int = 262144,
    require_image_magic: bool = False,
):
    """
    Open a true chunked HTTP stream directly from Google Drive API v3 (`alt=media`) using the Service Account.
    NEVER fetches public `uc?export=download` URLs (which can return HTML virus-scan/error pages).
    Reads & validates the first chunk BEFORE returning so corrupt/HTML/0-byte responses NEVER return 200 OK.
    Returns `(generator, status_code, content_type, content_length, content_range)` or `None`.
    """
    fid = (file_id or "").strip()
    if not fid:
        return None
    creds = _build_drive_credentials()
    if creds is None:
        return None
    try:
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        return None

    session = AuthorizedSession(creds)
    url = f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=True"
    req_headers: Dict[str, str] = {"Accept-Encoding": "identity"}
    if byte_range is not None:
        start, end = byte_range
        req_headers["Range"] = f"bytes={start}-{end}"

    resp = None
    try:
        resp = session.get(url, headers=req_headers, stream=True, timeout=30)
        if resp.status_code not in (200, 206):
            resp.close()
            session.close()
            return None

        ctype = (resp.headers.get("Content-Type") or "application/octet-stream").split(";")[0].strip().lower()
        clen = resp.headers.get("Content-Length")
        cenc = (resp.headers.get("Content-Encoding") or "").strip().lower()
        crange = resp.headers.get("Content-Range")
        status_code = resp.status_code

        # Never forward mismatched Content-Length if upstream sent compressed encoding
        safe_clen = clen if (clen and clen.isdigit() and int(clen) > 0 and cenc in ("", "identity")) else None

        raw_iter = resp.iter_content(chunk_size=chunk_size)
        first_chunk = b""
        for ch in raw_iter:
            if ch:
                first_chunk = ch
                break

        if not first_chunk:
            resp.close()
            session.close()
            return None

        if require_image_magic and byte_range is None:
            detected_mt = detect_valid_image_magic(first_chunk)
            declared_size = int(safe_clen) if safe_clen else len(first_chunk)
            # If first chunk is small (<1024) and no Content-Length, pull one more chunk to confirm size > 1024
            extra_chunks: List[bytes] = []
            acc_len = len(first_chunk)
            while detected_mt and acc_len <= MIN_VALID_IMAGE_BYTES:
                try:
                    nxt = next(raw_iter)
                except StopIteration:
                    break
                if nxt:
                    extra_chunks.append(nxt)
                    acc_len += len(nxt)
            if not detected_mt or max(declared_size, acc_len) <= MIN_VALID_IMAGE_BYTES:
                logger.warning(
                    "Rejected corrupt/non-image Drive stream file_id=%s ctype=%s head=%s len=%d",
                    fid,
                    ctype,
                    first_chunk[:16].hex(),
                    max(declared_size, acc_len),
                )
                resp.close()
                session.close()
                return None
            ctype = detected_mt
        else:
            extra_chunks = []

        def _chunk_iter():
            try:
                yield first_chunk
                for ec in extra_chunks:
                    yield ec
                for chunk in raw_iter:
                    if chunk:
                        yield chunk
            finally:
                try:
                    resp.close()
                finally:
                    session.close()

        return _chunk_iter(), status_code, ctype, safe_clen, crange
    except Exception as exc:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass
        try:
            session.close()
        except Exception:
            pass
        logger.warning("Google Drive stream open failed for file_id=%s: %s", fid, exc)
        return None


def download_drive_file_bytes(
    file_id: str,
    drive_service: Any = None,
) -> Optional[Tuple[bytes, str]]:
    """
    Download a file's raw bytes and mimeType from Google Drive using the authenticated Service Account
    (with up to 3 automatic retries on transient errors/429).
    Enables permanent backend proxy serving even when Drive files are strictly private or after Render restarts!
    """
    fid = (file_id or "").strip()
    if not fid:
        return None
    service = drive_service or _build_drive_service()
    if service is None:
        return None
    try:
        def _op() -> Optional[Tuple[bytes, str]]:
            meta = service.files().get(fileId=fid, fields="mimeType,name", supportsAllDrives=True).execute()
            mime_type = str(meta.get("mimeType") or "application/octet-stream")
            req = service.files().get_media(fileId=fid, supportsAllDrives=True)
            raw = req.execute()
            if isinstance(raw, bytes) and raw:
                return raw, mime_type
            return None

        return _execute_with_retry(_op, f"download({fid})")
    except Exception as exc:
        logger.warning("Google Drive download failed for file_id=%s: %s", fid, exc)
        return None
