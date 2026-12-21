import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import bcrypt
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, create_engine, inspect, or_, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .storage import DATA_DIR, FRAMES_DIR

Base = declarative_base()


def _build_database_url() -> str:
    env_url = os.environ.get("DATABASE_URL", "").strip()
    if env_url:
        # Normalize bare postgres:// or postgresql:// to explicit postgresql+psycopg2://
        # so SQLAlchemy 2.1+ uses installed psycopg2-binary instead of looking for psycopg v3
        if env_url.startswith("postgres://"):
            env_url = env_url.replace("postgres://", "postgresql+psycopg2://", 1)
        elif env_url.startswith("postgresql://"):
            env_url = env_url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return env_url
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    sqlite_path = (DATA_DIR / "photobooth.db").resolve()
    return f"sqlite:///{sqlite_path.as_posix()}"


DATABASE_URL = _build_database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite:///")

engine_kwargs: Dict[str, Any] = {"pool_pre_ping": True}
if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# ---------- Models ----------

class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True)
    full_name = Column(String(150), nullable=False)
    identifier = Column(String(200), unique=True, index=True, nullable=False)
    email = Column(String(200), index=True, nullable=True)
    mssv = Column(String(64), index=True, nullable=True)
    password_hash = Column(String(255), nullable=True)
    google_id = Column(String(128), unique=True, index=True, nullable=True)
    avatar_url = Column(String(500), nullable=True)
    role = Column(String(32), default="user", nullable=False)  # "user" or "admin"
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class Frame(Base):
    __tablename__ = "frames"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    image_url = Column(String(1000), nullable=False)
    cloudinary_public_id = Column(String(255), nullable=True)
    filename = Column(String(255), nullable=True)
    bg_color = Column(String(32), default="#ffffff", nullable=False)
    width = Column(Integer, default=1200, nullable=False)
    height = Column(Integer, default=1800, nullable=False)
    slots_json = Column(Text, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class AppSetting(Base):
    __tablename__ = "settings"

    key = Column(String(64), primary_key=True)
    value = Column(Text, nullable=False, default="")
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class TetherSession(Base):
    __tablename__ = "tether_sessions"

    id = Column(String(64), primary_key=True)
    label = Column(String(160), nullable=False)
    photo_limit = Column(Integer, default=6, nullable=False)
    video_filename = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)

    # Safe forward migration for existing PostgreSQL / SQLite `users` table missing `role`
    try:
        insp = inspect(engine)
        if insp.has_table("users"):
            cols = {c["name"] for c in insp.get_columns("users")}
            if "role" not in cols:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'user'"))
    except Exception:
        pass


# ---------- Password Hashing (bcrypt) ----------

def hash_password(password: str) -> str:
    pw_bytes = password.encode("utf-8")
    if len(pw_bytes) > 72:
        raise ValueError("Mật khẩu tối đa 64 ký tự.")
    hashed = bcrypt.hashpw(pw_bytes, bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    if not password or not password_hash:
        return False
    try:
        pw_bytes = password.encode("utf-8")
        if len(pw_bytes) > 72:
            return False
        return bcrypt.checkpw(pw_bytes, password_hash.encode("utf-8"))
    except Exception:
        return False


# ---------- Helpers ----------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_identifier(raw: str) -> str:
    return re.sub(r"\s+", "", (raw or "").strip()).lower()


def _is_email(val: str) -> bool:
    return bool(_EMAIL_RE.match(val))


def to_session_user(user: User, provider: str = "local") -> Dict[str, Any]:
    return {
        "id": user.id,
        "google_id": user.google_id or "",
        "identifier": user.identifier,
        "email": user.email or user.identifier,
        "mssv": user.mssv or "",
        "name": user.full_name,
        "picture": user.avatar_url or "",
        "role": user.role or "user",
        "provider": provider,
    }


# ---------- Admin Seeding & Auth (Strict RBAC) ----------

def is_admin_env_configured() -> bool:
    u = os.environ.get("ADMIN_USERNAME", "").strip()
    p = os.environ.get("ADMIN_PASSWORD", "").strip()
    return bool(u and p)


def seed_admin_from_env() -> Optional[Dict[str, Any]]:
    """
    Seed or sync the single Admin account strictly from environment variables
    (ADMIN_USERNAME and ADMIN_PASSWORD). Never hardcodes plaintext credentials.
    """
    raw_user = os.environ.get("ADMIN_USERNAME", "").strip()
    raw_pass = os.environ.get("ADMIN_PASSWORD", "").strip()
    if not raw_user or not raw_pass:
        return None

    ident = _normalize_identifier(raw_user)
    is_mail = _is_email(ident)

    with SessionLocal() as db:
        admin = (
            db.query(User)
            .filter(or_(User.identifier == ident, User.email == ident))
            .first()
        )
        if admin:
            changed = False
            if admin.role != "admin":
                admin.role = "admin"
                changed = True
            if not verify_password(raw_pass, admin.password_hash):
                admin.password_hash = hash_password(raw_pass)
                changed = True
            if changed:
                admin.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(admin)
            return to_session_user(admin, provider="admin")

        admin = User(
            id=f"adm_{uuid.uuid4().hex[:12]}",
            full_name="Quản trị viên (Admin)",
            identifier=ident,
            email=ident if is_mail else None,
            mssv=None,
            password_hash=hash_password(raw_pass),
            google_id=None,
            avatar_url="",
            role="admin",
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        return to_session_user(admin, provider="admin")


def authenticate_admin_user(username: str, password: str) -> Dict[str, Any]:
    ident_clean = _normalize_identifier(username)
    if not ident_clean or not password:
        raise ValueError("Vui lòng nhập đầy đủ Tên đăng nhập Admin và mật khẩu.")

    with SessionLocal() as db:
        user = (
            db.query(User)
            .filter(or_(User.identifier == ident_clean, User.email == ident_clean))
            .first()
        )
        if not user or not verify_password(password, user.password_hash):
            raise ValueError("Sai tài khoản hoặc mật khẩu Quản trị viên.")
        if user.role != "admin":
            raise PermissionError("Tài khoản này không có quyền Quản trị viên (Admin).")
        return to_session_user(user, provider="admin")


# ---------- Student / User Operations (Always hardcoded role = "user") ----------

def register_local_user(full_name: str, identifier: str, password: str) -> Dict[str, Any]:
    name_clean = re.sub(r"\s+", " ", (full_name or "").strip())
    ident_clean = _normalize_identifier(identifier)

    if len(name_clean) < 2 or len(name_clean) > 100:
        raise ValueError("Họ và tên cần từ 2 đến 100 ký tự.")
    if len(ident_clean) < 3 or len(ident_clean) > 120:
        raise ValueError("Vui lòng nhập Email hoặc Mã số sinh viên hợp lệ (tối thiểu 3 ký tự).")
    if len(password or "") < 6:
        raise ValueError("Mật khẩu cần ít nhất 6 ký tự.")
    if len((password or "").encode("utf-8")) > 72:
        raise ValueError("Mật khẩu tối đa 64 ký tự.")

    pw_hash = hash_password(password)
    is_mail = _is_email(ident_clean)

    with SessionLocal() as db:
        existing = (
            db.query(User)
            .filter(or_(User.identifier == ident_clean, User.email == ident_clean))
            .first()
        )
        if existing:
            if existing.google_id and not existing.password_hash:
                raise ValueError(
                    "Email này đã đăng nhập bằng Google trước đó. Vui lòng bấm 'Đăng nhập bằng Google'."
                )
            raise ValueError("Email hoặc Mã số sinh viên này đã được đăng ký. Vui lòng chuyển sang tab Đăng nhập!")

        # Hardcode role="user" — NEVER allow self-registration as admin
        user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            full_name=name_clean,
            identifier=ident_clean,
            email=ident_clean if is_mail else None,
            mssv=None if is_mail else ident_clean.upper(),
            password_hash=pw_hash,
            google_id=None,
            avatar_url="",
            role="user",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return to_session_user(user, provider="local")


def authenticate_local_user(identifier: str, password: str) -> Dict[str, Any]:
    ident_clean = _normalize_identifier(identifier)
    if not ident_clean or not password:
        raise ValueError("Vui lòng nhập đầy đủ Email/MSSV và mật khẩu.")

    with SessionLocal() as db:
        # Prefer exact local account (identifier match with a local password)
        user = (
            db.query(User)
            .filter(User.identifier == ident_clean, User.password_hash.isnot(None))
            .first()
        )
        if not user:
            # Check if only a Google account exists for this email
            g_only = (
                db.query(User)
                .filter(or_(User.identifier == ident_clean, User.email == ident_clean), User.google_id.isnot(None))
                .first()
            )
            if g_only:
                raise ValueError(
                    "Tài khoản này được tạo qua Google. Vui lòng bấm nút 'Đăng nhập bằng Google'."
                )
            raise ValueError("Tài khoản không tồn tại hoặc sai mật khẩu.")

        if not verify_password(password, user.password_hash):
            raise ValueError("Tài khoản không tồn tại hoặc sai mật khẩu.")
        return to_session_user(user, provider="local")


def upsert_google_user(
    google_id: str,
    email: str,
    full_name: str,
    avatar_url: str = "",
    email_verified: bool = True,
) -> Dict[str, Any]:
    """
    Create or update a Google OAuth user WITHOUT auto-linking onto an unverified local
    password account (prevents account pre-hijacking attacks).
    """
    gid = str(google_id or "").strip()
    if not gid:
        raise ValueError("Thiếu Google User ID.")
    if not email_verified:
        raise ValueError("Email Google chưa được xác minh.")

    mail = _normalize_identifier(email)
    name_clean = (full_name or "").strip() or (mail.split("@")[0] if mail else "Google User")
    avatar = (avatar_url or "").strip()

    with SessionLocal() as db:
        # 1. Always look up strictly by cryptographic Google `sub` (google_id)
        user = db.query(User).filter(User.google_id == gid).first()
        if user:
            if mail and not user.email:
                user.email = mail
            if name_clean:
                user.full_name = name_clean
            if avatar:
                user.avatar_url = avatar
            user.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(user)
            sess = to_session_user(user, provider="google")
            sess["role"] = "user"
            return sess

        # 2. Check whether an unverified local password account pre-registered this email.
        #    NEVER attach google_id onto that local password account!
        #    Give the Google account a distinct unique identifier ("google:<gid>") so the
        #    attacker's local password can NEVER access this Google user's sessions or album.
        identifier_value = mail or f"google:{gid}"
        conflict = db.query(User).filter(User.identifier == identifier_value).first()
        if conflict is not None:
            identifier_value = f"google:{gid}"

        # Hardcode role="user" for Google sign-in
        user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            full_name=name_clean,
            identifier=identifier_value,
            email=mail or None,
            mssv=None,
            password_hash=None,
            google_id=gid,
            avatar_url=avatar,
            role="user",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return to_session_user(user, provider="google")


# ---------- Persistent Frames CRUD (PostgreSQL / SQLite) ----------

def _normalize_slots(slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized = []
    for idx, s in enumerate(slots):
        x = max(0.0, min(1.0, float(s.get("x", 0))))
        y = max(0.0, min(1.0, float(s.get("y", 0))))
        w = max(0.02, min(1.0 - x, float(s.get("w", 0.4))))
        h = max(0.02, min(1.0 - y, float(s.get("h", 0.3))))
        normalized.append({
            "index": idx + 1,
            "x": round(x, 6),
            "y": round(y, 6),
            "w": round(w, 6),
            "h": round(h, 6),
            "border_radius": max(0, min(100, int(s.get("border_radius", 0)))),
        })
    return normalized


def _frame_to_dict(fr: Frame) -> Dict[str, Any]:
    try:
        slots = json.loads(fr.slots_json) if fr.slots_json else []
    except Exception:
        slots = []

    updated_iso = fr.updated_at.isoformat(timespec="seconds") if fr.updated_at else ""
    created_iso = fr.created_at.isoformat(timespec="seconds") if fr.created_at else ""

    raw_url = fr.image_url or ""
    if raw_url.startswith("/frames/"):
        display_url = f"{raw_url}?v={updated_iso}"
    else:
        display_url = raw_url

    return {
        "id": fr.id,
        "name": fr.name,
        "image_url": display_url,
        "raw_image_url": raw_url,
        "cloudinary_public_id": fr.cloudinary_public_id or "",
        "filename": fr.filename or "",
        "bg_color": fr.bg_color or "#ffffff",
        "width": fr.width or 1200,
        "height": fr.height or 1800,
        "output_width": fr.width or 1200,
        "output_height": fr.height or 1800,
        "slots": slots,
        "is_default": bool(fr.is_default),
        "storage": "cloudinary" if raw_url.startswith("http") else "local",
        "created_at": created_iso,
        "updated_at": updated_iso,
    }


def list_db_frames() -> List[Dict[str, Any]]:
    """Return all frames stored in DB (custom frames first by newest, then default starter frames)."""
    with SessionLocal() as db:
        rows = (
            db.query(Frame)
            .order_by(Frame.is_default.asc(), Frame.created_at.desc())
            .all()
        )
        valid = []
        for fr in rows:
            # If local frame (non-HTTP), verify file exists on disk
            if not (fr.image_url or "").startswith("http") and fr.filename:
                if not (FRAMES_DIR / fr.filename).exists():
                    continue
            valid.append(_frame_to_dict(fr))
        return valid


def get_db_frame(frame_id: str) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        fr = db.query(Frame).filter(Frame.id == frame_id).first()
        if not fr:
            return None
        return _frame_to_dict(fr)


def upsert_default_frame(
    frame_id: str,
    name: str,
    filename: str,
    slots: List[Dict[str, Any]],
    bg_color: str = "#ffffff",
    width: int = 1200,
    height: int = 1800,
) -> Dict[str, Any]:
    """Ensure a built-in default starter frame exists in the database without clobbering edits."""
    with SessionLocal() as db:
        existing = db.query(Frame).filter(Frame.id == frame_id).first()
        if existing:
            return _frame_to_dict(existing)

        fr = Frame(
            id=frame_id,
            name=name,
            image_url=f"/frames/{filename}",
            cloudinary_public_id=None,
            filename=filename,
            bg_color=bg_color,
            width=width,
            height=height,
            slots_json=json.dumps(_normalize_slots(slots), ensure_ascii=False),
            is_default=True,
        )
        db.add(fr)
        db.commit()
        db.refresh(fr)
        return _frame_to_dict(fr)


def create_db_frame(
    name: str,
    image_url: str,
    slots: List[Dict[str, Any]],
    bg_color: str = "#ffffff",
    width: int = 1200,
    height: int = 1800,
    cloudinary_public_id: Optional[str] = None,
    filename: Optional[str] = None,
    frame_id: Optional[str] = None,
    is_default: bool = False,
) -> Dict[str, Any]:
    with SessionLocal() as db:
        fid = frame_id or f"frame_{uuid.uuid4().hex[:10]}"
        fr = Frame(
            id=fid,
            name=(name or "").strip() or "Khung chưa đặt tên",
            image_url=image_url,
            cloudinary_public_id=cloudinary_public_id,
            filename=filename,
            bg_color=bg_color or "#ffffff",
            width=int(width) or 1200,
            height=int(height) or 1800,
            slots_json=json.dumps(_normalize_slots(slots), ensure_ascii=False),
            is_default=is_default,
        )
        db.add(fr)
        db.commit()
        db.refresh(fr)
        return _frame_to_dict(fr)


def update_db_frame(
    frame_id: str,
    name: Optional[str] = None,
    slots: Optional[List[Dict[str, Any]]] = None,
    bg_color: Optional[str] = None,
    image_url: Optional[str] = None,
    cloudinary_public_id: Optional[str] = None,
    filename: Optional[str] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        fr = db.query(Frame).filter(Frame.id == frame_id).first()
        if not fr:
            return None
        if name is not None:
            fr.name = name.strip() or fr.name
        if slots is not None:
            fr.slots_json = json.dumps(_normalize_slots(slots), ensure_ascii=False)
        if bg_color is not None:
            fr.bg_color = bg_color
        if image_url is not None:
            fr.image_url = image_url
            fr.cloudinary_public_id = cloudinary_public_id
            fr.filename = filename
        if width is not None:
            fr.width = int(width)
        if height is not None:
            fr.height = int(height)
        fr.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(fr)
        return _frame_to_dict(fr)


def delete_db_frame(frame_id: str) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        fr = db.query(Frame).filter(Frame.id == frame_id).first()
        if not fr:
            return None
        snapshot = _frame_to_dict(fr)
        db.delete(fr)
        db.commit()
        return snapshot


# ---------- Persistent Settings & Camera Tether Mode (PostgreSQL / SQLite) ----------

def get_db_setting(key: str, default: str = "") -> str:
    with SessionLocal() as db:
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        return row.value if row is not None else default


def set_db_setting(key: str, value: str) -> str:
    val_str = str(value)
    with SessionLocal() as db:
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        if row:
            row.value = val_str
            row.updated_at = datetime.now(timezone.utc)
        else:
            row = AppSetting(key=key, value=val_str)
            db.add(row)
        db.commit()
        return val_str


def get_camera_tether_mode() -> bool:
    return get_db_setting("camera_tether_mode", "false").strip().lower() == "true"


def set_camera_tether_mode(enabled: bool) -> bool:
    set_db_setting("camera_tether_mode", "true" if enabled else "false")
    return bool(enabled)


def get_tether_photo_limit() -> int:
    try:
        v = int(get_db_setting("tether_photo_limit", "6"))
        return max(2, min(20, v))
    except ValueError:
        return 6


def set_tether_photo_limit(limit: int) -> int:
    clamped = max(2, min(20, int(limit)))
    set_db_setting("tether_photo_limit", str(clamped))
    return clamped


def get_active_tether_session_id() -> str:
    return get_db_setting("active_session_id", "").strip()


def set_active_tether_session_id(session_id: str) -> str:
    return set_db_setting("active_session_id", (session_id or "").strip())


def get_or_create_tether_token() -> str:
    """
    Return the active Tether API token:
    - If TETHER_API_KEY env var is set on Render, always use it.
    - Otherwise auto-generate and persist a strong random token in DB `settings` table.
    """
    env_key = os.environ.get("TETHER_API_KEY", "").strip()
    if env_key:
        return env_key
    existing = get_db_setting("tether_api_token", "").strip()
    if existing:
        return existing
    import secrets as _secrets
    token = f"pb_tether_{_secrets.token_urlsafe(24)}"
    set_db_setting("tether_api_token", token)
    return token


def rotate_tether_token() -> str:
    env_key = os.environ.get("TETHER_API_KEY", "").strip()
    if env_key:
        return env_key
    import secrets as _secrets
    token = f"pb_tether_{_secrets.token_urlsafe(24)}"
    set_db_setting("tether_api_token", token)
    return token


def _tether_session_to_dict(ts: TetherSession) -> Dict[str, Any]:
    return {
        "id": ts.id,
        "label": ts.label,
        "photo_limit": ts.photo_limit or 6,
        "video_filename": ts.video_filename or "",
        "created_at": ts.created_at.isoformat(timespec="seconds") if ts.created_at else "",
        "updated_at": ts.updated_at.isoformat(timespec="seconds") if ts.updated_at else "",
    }


def create_tether_session(label: str = "", photo_limit: int = 6) -> Dict[str, Any]:
    now_local = datetime.now()
    sid = f"Tether_{now_local.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    clean_label = (label or "").strip()[:120] or f"Lượt chụp máy ảnh • {now_local.strftime('%H:%M:%S')}"
    clamped_limit = max(2, min(20, int(photo_limit or 6)))
    with SessionLocal() as db:
        row = TetherSession(
            id=sid,
            label=clean_label,
            photo_limit=clamped_limit,
            video_filename=None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        set_active_tether_session_id(sid)
        return _tether_session_to_dict(row)


def get_tether_session(session_id: str) -> Optional[Dict[str, Any]]:
    if not session_id:
        return None
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        return _tether_session_to_dict(row) if row else None


def set_tether_session_video(session_id: str, video_filename: str) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        if not row:
            return None
        row.video_filename = video_filename
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _tether_session_to_dict(row)


def list_tether_sessions(limit: int = 20) -> List[Dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.query(TetherSession).order_by(TetherSession.created_at.desc()).limit(limit).all()
        return [_tether_session_to_dict(r) for r in rows]
