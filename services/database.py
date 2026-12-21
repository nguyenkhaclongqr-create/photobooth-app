import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import bcrypt
from sqlalchemy import Column, DateTime, String, create_engine, or_
from sqlalchemy.orm import declarative_base, sessionmaker

from .storage import DATA_DIR

Base = declarative_base()


def _build_database_url() -> str:
    env_url = os.environ.get("DATABASE_URL", "").strip()
    if env_url:
        # Render PostgreSQL sometimes provides postgres:// which SQLAlchemy 2.0 expects as postgresql://
        if env_url.startswith("postgres://"):
            env_url = env_url.replace("postgres://", "postgresql://", 1)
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
        "provider": provider,
    }


# ---------- User Operations ----------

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

        user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            full_name=name_clean,
            identifier=ident_clean,
            email=ident_clean if is_mail else None,
            mssv=None if is_mail else ident_clean.upper(),
            password_hash=pw_hash,
            google_id=None,
            avatar_url="",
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
        user = (
            db.query(User)
            .filter(or_(User.identifier == ident_clean, User.email == ident_clean))
            .first()
        )
        if not user:
            raise ValueError("Tài khoản không tồn tại hoặc sai mật khẩu.")
        if not user.password_hash and user.google_id:
            raise ValueError(
                "Tài khoản này được tạo qua Google. Vui lòng bấm nút 'Đăng nhập bằng Google'."
            )
        if not verify_password(password, user.password_hash):
            raise ValueError("Tài khoản không tồn tại hoặc sai mật khẩu.")
        return to_session_user(user, provider="local")


def upsert_google_user(
    google_id: str,
    email: str,
    full_name: str,
    avatar_url: str = "",
) -> Dict[str, Any]:
    gid = str(google_id or "").strip()
    mail = _normalize_identifier(email)
    name_clean = (full_name or "").strip() or (mail.split("@")[0] if mail else "Google User")
    avatar = (avatar_url or "").strip()

    with SessionLocal() as db:
        user = db.query(User).filter(User.google_id == gid).first()
        if not user and mail:
            user = (
                db.query(User)
                .filter(or_(User.email == mail, User.identifier == mail))
                .first()
            )

        if user:
            if not user.google_id and gid:
                user.google_id = gid
            if mail and not user.email:
                user.email = mail
            if name_clean:
                user.full_name = name_clean
            if avatar:
                user.avatar_url = avatar
            user.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(user)
            return to_session_user(user, provider="google")

        user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            full_name=name_clean,
            identifier=mail or f"google_{gid}",
            email=mail or None,
            mssv=None,
            password_hash=None,
            google_id=gid or None,
            avatar_url=avatar,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return to_session_user(user, provider="google")
