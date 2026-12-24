import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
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
else:
    # Tuned for Render Free PostgreSQL max_connections safety during overlapping zero-downtime deploys
    engine_kwargs.update({
        "pool_size": 4,
        "max_overflow": 6,
        "pool_recycle": 240,
        "pool_timeout": 15,
        "connect_args": {"connect_timeout": 10},
    })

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
    format_type = Column(String(32), default="sheet_4x6", nullable=False)  # "strip_2x6" or "sheet_4x6"
    slots_json = Column(Text, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    category = Column(String(32), default="daily", index=True, nullable=False)
    price = Column(Integer, default=0, nullable=False)
    slot_count = Column(Integer, default=4, nullable=False)
    is_premium = Column(Boolean, default=False, nullable=False)
    includes_video = Column(Boolean, default=False, nullable=False)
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
    frame_id = Column(String(64), nullable=True)
    photo_limit = Column(Integer, default=6, nullable=False)
    video_filename = Column(String(255), nullable=True)
    video_url = Column(String(1000), nullable=True)
    video_public_id = Column(String(255), nullable=True)
    composed_filename = Column(String(255), nullable=True)
    composed_url = Column(String(1000), nullable=True)
    drive_folder_id = Column(String(255), nullable=True)
    drive_folder_url = Column(String(1000), nullable=True)
    drive_video_file_id = Column(String(255), nullable=True)
    drive_composed_file_id = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class Order(Base):
    __tablename__ = "orders"

    id = Column(String(64), primary_key=True)
    order_code = Column(String(32), unique=True, index=True, nullable=False)
    user_id = Column(String(64), index=True, nullable=True)
    frame_id = Column(String(64), index=True, nullable=False)
    package_id = Column(String(64), index=True, nullable=True)
    session_id = Column(String(128), index=True, nullable=False)
    amount = Column(Integer, nullable=False)
    status = Column(String(24), default="pending", index=True, nullable=False)  # pending / paid / expired
    payment_provider = Column(String(32), nullable=True)
    provider_tx_id = Column(String(128), index=True, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    paid_at = Column(DateTime, nullable=True)


class ShootPackage(Base):
    __tablename__ = "shoot_packages"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    price = Column(Integer, default=10000, nullable=False)
    shot_count = Column(Integer, default=4, nullable=False)
    countdown_per_shot_sec = Column(Integer, default=7, nullable=False)
    shoot_duration_sec = Column(Integer, default=90, nullable=False)
    description = Column(String(300), default="", nullable=False)
    sort_order = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    is_default = Column(Boolean, default=True, nullable=False)
    customized_by_admin = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ExportRecord(Base):
    __tablename__ = "exports"

    id = Column(String(64), primary_key=True)
    filename = Column(String(255), nullable=False)
    image_url = Column(String(1000), nullable=True)
    cloudinary_public_id = Column(String(255), nullable=True)
    gif_filename = Column(String(255), nullable=True)
    gif_url = Column(String(1000), nullable=True)
    mp4_filename = Column(String(255), nullable=True)
    mp4_url = Column(String(1000), nullable=True)
    print_sheet_filename = Column(String(255), nullable=True)
    print_sheet_url = Column(String(1000), nullable=True)
    frame_id = Column(String(64), nullable=True)
    frame_name = Column(String(160), nullable=False, default="")
    session_id = Column(String(128), nullable=False, default="")
    user_id = Column(String(64), index=True, nullable=True)
    user_email = Column(String(200), nullable=True)
    user_name = Column(String(150), nullable=True)
    footer_text = Column(String(200), nullable=True)
    raw_image_urls = Column(Text, nullable=True)
    hidden_in_album = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class BoothSession(Base):
    __tablename__ = "sessions"

    id = Column(String(64), primary_key=True)
    session_token = Column(String(32), unique=True, index=True, nullable=False)
    status = Column(String(32), default="created", index=True, nullable=False)
    user_id = Column(String(64), index=True, nullable=True)
    customer_name = Column(String(160), nullable=True)
    customer_class = Column(String(80), nullable=True)
    package_id = Column(String(64), nullable=True)
    shoot_price = Column(Integer, default=0, nullable=False)
    print_package_id = Column(String(64), nullable=True)
    print_price = Column(Integer, default=0, nullable=False)
    print_paid = Column(Boolean, default=False, nullable=False)
    drive_folder_id = Column(String(255), nullable=True)
    drive_folder_url = Column(String(1000), nullable=True)
    drive_file_id = Column(String(255), nullable=True)
    drive_upload_status = Column(String(24), default="pending", nullable=False)  # pending / uploaded / failed
    drive_composite_file_id = Column(String(255), nullable=True)
    drive_composite_filename = Column(String(255), nullable=True)
    drive_video_file_id = Column(String(255), nullable=True)
    drive_video_filename = Column(String(255), nullable=True)
    drive_original_files_json = Column(Text, nullable=True)
    frame_id = Column(String(64), nullable=True)
    filter_preset = Column(String(32), default="original", nullable=False)
    photo_folder_id = Column(String(128), index=True, nullable=True)
    order_code = Column(String(32), index=True, nullable=True)
    export_id = Column(String(64), nullable=True)
    result_image_url = Column(String(1000), nullable=True)
    result_filename = Column(String(255), nullable=True)
    cloudinary_image_url = Column(String(1000), nullable=True)
    cloudinary_image_public_id = Column(String(255), nullable=True)
    cloudinary_video_url = Column(String(1000), nullable=True)
    cloudinary_video_public_id = Column(String(255), nullable=True)
    raw_image_urls = Column(Text, nullable=True)
    raw_upload_status = Column(String(24), default="done", nullable=False)  # uploading / done
    raw_total_count = Column(Integer, default=0, nullable=False)
    cloudinary_cleaned_at = Column(DateTime, nullable=True)
    process_video_url = Column(String(1000), nullable=True)
    process_video_filename = Column(String(255), nullable=True)
    video_status = Column(String(24), default="processing", nullable=False)  # processing / ready / no_video
    format_type = Column(String(32), default="sheet_4x6", nullable=False)
    result_width = Column(Integer, default=1200, nullable=False)
    result_height = Column(Integer, default=1800, nullable=False)
    footer_text = Column(String(200), nullable=True)
    hidden_in_album = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    paid_at = Column(DateTime, nullable=True)
    capture_ended_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)


class PrintPackage(Base):
    __tablename__ = "print_packages"

    id = Column(String(64), primary_key=True)
    name = Column(String(160), nullable=False)
    copies = Column(Integer, default=1, nullable=False)
    price = Column(Integer, default=10000, nullable=False)
    description = Column(String(300), default="", nullable=False)
    sort_order = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)
    customized_by_admin = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class PrintJob(Base):
    __tablename__ = "print_jobs"

    id = Column(String(64), primary_key=True)
    print_code = Column(String(16), unique=True, index=True, nullable=False)
    session_token = Column(String(32), index=True, nullable=False)
    print_package_id = Column(String(64), nullable=True)
    price = Column(Integer, default=0, nullable=False)
    order_code = Column(String(32), nullable=True)
    image_url = Column(String(1000), nullable=False)
    filename = Column(String(255), nullable=True)
    drive_file_id = Column(String(255), nullable=True)
    drive_file_name = Column(String(255), nullable=True)
    drive_file_url = Column(String(1000), nullable=True)
    drive_upload_status = Column(String(24), default="pending", nullable=False)
    payment_tx_id = Column(String(128), index=True, nullable=True)
    format_type = Column(String(32), default="sheet_4x6", nullable=False)  # "strip_2x6" or "sheet_4x6"
    copies = Column(Integer, default=1, nullable=False)
    payment_status = Column(String(24), default="paid", index=True, nullable=False)  # awaiting_payment / paid / free_mode
    status = Column(String(24), default="pending", index=True, nullable=False)  # pending / printed / cancelled
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    printed_at = Column(DateTime, nullable=True)


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)

    # Safe forward migrations for existing PostgreSQL / SQLite tables
    migrations = [
        ("users", "role", "ALTER TABLE users ADD COLUMN role VARCHAR(32) NOT NULL DEFAULT 'user'"),
        ("frames", "price", "ALTER TABLE frames ADD COLUMN price INTEGER NOT NULL DEFAULT 0"),
        ("frames", "slot_count", "ALTER TABLE frames ADD COLUMN slot_count INTEGER NOT NULL DEFAULT 4"),
        ("frames", "is_premium", "ALTER TABLE frames ADD COLUMN is_premium BOOLEAN NOT NULL DEFAULT FALSE"),
        ("frames", "includes_video", "ALTER TABLE frames ADD COLUMN includes_video BOOLEAN NOT NULL DEFAULT FALSE"),
        ("frames", "category", "ALTER TABLE frames ADD COLUMN category VARCHAR(32) NOT NULL DEFAULT 'daily'"),
        ("frames", "format_type", "ALTER TABLE frames ADD COLUMN format_type VARCHAR(32) NOT NULL DEFAULT 'sheet_4x6'"),
        ("exports", "print_sheet_filename", "ALTER TABLE exports ADD COLUMN print_sheet_filename VARCHAR(255)"),
        ("exports", "print_sheet_url", "ALTER TABLE exports ADD COLUMN print_sheet_url VARCHAR(1000)"),
        ("exports", "raw_image_urls", "ALTER TABLE exports ADD COLUMN raw_image_urls TEXT"),
        ("exports", "hidden_in_album", "ALTER TABLE exports ADD COLUMN hidden_in_album BOOLEAN NOT NULL DEFAULT FALSE"),
        ("tether_sessions", "frame_id", "ALTER TABLE tether_sessions ADD COLUMN frame_id VARCHAR(64)"),
        ("tether_sessions", "video_url", "ALTER TABLE tether_sessions ADD COLUMN video_url VARCHAR(1000)"),
        ("tether_sessions", "video_public_id", "ALTER TABLE tether_sessions ADD COLUMN video_public_id VARCHAR(255)"),
        ("tether_sessions", "composed_filename", "ALTER TABLE tether_sessions ADD COLUMN composed_filename VARCHAR(255)"),
        ("tether_sessions", "composed_url", "ALTER TABLE tether_sessions ADD COLUMN composed_url VARCHAR(1000)"),
        ("tether_sessions", "drive_folder_id", "ALTER TABLE tether_sessions ADD COLUMN drive_folder_id VARCHAR(255)"),
        ("tether_sessions", "drive_folder_url", "ALTER TABLE tether_sessions ADD COLUMN drive_folder_url VARCHAR(1000)"),
        ("tether_sessions", "drive_video_file_id", "ALTER TABLE tether_sessions ADD COLUMN drive_video_file_id VARCHAR(255)"),
        ("tether_sessions", "drive_composed_file_id", "ALTER TABLE tether_sessions ADD COLUMN drive_composed_file_id VARCHAR(255)"),
        ("orders", "package_id", "ALTER TABLE orders ADD COLUMN package_id VARCHAR(64)"),
        ("shoot_packages", "customized_by_admin", "ALTER TABLE shoot_packages ADD COLUMN customized_by_admin BOOLEAN NOT NULL DEFAULT FALSE"),
        ("sessions", "print_package_id", "ALTER TABLE sessions ADD COLUMN print_package_id VARCHAR(64)"),
        ("sessions", "customer_name", "ALTER TABLE sessions ADD COLUMN customer_name VARCHAR(160)"),
        ("sessions", "customer_class", "ALTER TABLE sessions ADD COLUMN customer_class VARCHAR(80)"),
        ("sessions", "shoot_price", "ALTER TABLE sessions ADD COLUMN shoot_price INTEGER NOT NULL DEFAULT 0"),
        ("sessions", "print_price", "ALTER TABLE sessions ADD COLUMN print_price INTEGER NOT NULL DEFAULT 0"),
        ("sessions", "print_paid", "ALTER TABLE sessions ADD COLUMN print_paid BOOLEAN NOT NULL DEFAULT FALSE"),
        ("sessions", "drive_folder_id", "ALTER TABLE sessions ADD COLUMN drive_folder_id VARCHAR(255)"),
        ("sessions", "drive_folder_url", "ALTER TABLE sessions ADD COLUMN drive_folder_url VARCHAR(1000)"),
        ("sessions", "drive_file_id", "ALTER TABLE sessions ADD COLUMN drive_file_id VARCHAR(255)"),
        ("sessions", "drive_upload_status", "ALTER TABLE sessions ADD COLUMN drive_upload_status VARCHAR(24) NOT NULL DEFAULT 'pending'"),
        ("sessions", "drive_composite_file_id", "ALTER TABLE sessions ADD COLUMN drive_composite_file_id VARCHAR(255)"),
        ("sessions", "drive_composite_filename", "ALTER TABLE sessions ADD COLUMN drive_composite_filename VARCHAR(255)"),
        ("sessions", "drive_video_file_id", "ALTER TABLE sessions ADD COLUMN drive_video_file_id VARCHAR(255)"),
        ("sessions", "drive_video_filename", "ALTER TABLE sessions ADD COLUMN drive_video_filename VARCHAR(255)"),
        ("sessions", "drive_original_files_json", "ALTER TABLE sessions ADD COLUMN drive_original_files_json TEXT"),
        ("sessions", "hidden_in_album", "ALTER TABLE sessions ADD COLUMN hidden_in_album BOOLEAN NOT NULL DEFAULT FALSE"),
        ("sessions", "video_status", "ALTER TABLE sessions ADD COLUMN video_status VARCHAR(24) NOT NULL DEFAULT 'processing'"),
        ("sessions", "cloudinary_image_url", "ALTER TABLE sessions ADD COLUMN cloudinary_image_url VARCHAR(1000)"),
        ("sessions", "cloudinary_image_public_id", "ALTER TABLE sessions ADD COLUMN cloudinary_image_public_id VARCHAR(255)"),
        ("sessions", "cloudinary_video_url", "ALTER TABLE sessions ADD COLUMN cloudinary_video_url VARCHAR(1000)"),
        ("sessions", "cloudinary_video_public_id", "ALTER TABLE sessions ADD COLUMN cloudinary_video_public_id VARCHAR(255)"),
        ("sessions", "raw_image_urls", "ALTER TABLE sessions ADD COLUMN raw_image_urls TEXT"),
        ("sessions", "raw_upload_status", "ALTER TABLE sessions ADD COLUMN raw_upload_status VARCHAR(24) NOT NULL DEFAULT 'done'"),
        ("sessions", "raw_total_count", "ALTER TABLE sessions ADD COLUMN raw_total_count INTEGER NOT NULL DEFAULT 0"),
        ("sessions", "cloudinary_cleaned_at", "ALTER TABLE sessions ADD COLUMN cloudinary_cleaned_at TIMESTAMP"),
        ("print_jobs", "print_package_id", "ALTER TABLE print_jobs ADD COLUMN print_package_id VARCHAR(64)"),
        ("print_jobs", "price", "ALTER TABLE print_jobs ADD COLUMN price INTEGER NOT NULL DEFAULT 0"),
        ("print_jobs", "order_code", "ALTER TABLE print_jobs ADD COLUMN order_code VARCHAR(32)"),
        ("print_jobs", "payment_status", "ALTER TABLE print_jobs ADD COLUMN payment_status VARCHAR(24) NOT NULL DEFAULT 'paid'"),
        ("print_jobs", "drive_file_id", "ALTER TABLE print_jobs ADD COLUMN drive_file_id VARCHAR(255)"),
        ("print_jobs", "drive_file_name", "ALTER TABLE print_jobs ADD COLUMN drive_file_name VARCHAR(255)"),
        ("print_jobs", "drive_file_url", "ALTER TABLE print_jobs ADD COLUMN drive_file_url VARCHAR(1000)"),
        ("print_jobs", "drive_upload_status", "ALTER TABLE print_jobs ADD COLUMN drive_upload_status VARCHAR(24) NOT NULL DEFAULT 'pending'"),
        ("print_jobs", "payment_tx_id", "ALTER TABLE print_jobs ADD COLUMN payment_tx_id VARCHAR(128)"),
    ]
    mig_log = logging.getLogger("photobooth.db")
    try:
        insp = inspect(engine)
        existing_tables = set(insp.get_table_names())
        cols_cache: Dict[str, set] = {}
        for tbl, col, ddl in migrations:
            if tbl not in existing_tables:
                continue
            if tbl not in cols_cache:
                try:
                    cols_cache[tbl] = {c["name"] for c in insp.get_columns(tbl)}
                except Exception as exc:
                    mig_log.warning("Could not inspect columns for %s: %s", tbl, exc)
                    continue
            if col not in cols_cache[tbl]:
                pg_ddl = ddl
                if not IS_SQLITE and "ADD COLUMN " in ddl and "IF NOT EXISTS" not in ddl:
                    pg_ddl = ddl.replace("ADD COLUMN ", "ADD COLUMN IF NOT EXISTS ", 1)
                try:
                    with engine.begin() as conn:
                        if not IS_SQLITE:
                            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                        conn.execute(text(pg_ddl))
                    cols_cache[tbl].add(col)
                except Exception as exc:
                    mig_log.warning("Migration skipped/failed for %s.%s: %s", tbl, col, exc)
    except Exception as exc:
        mig_log.warning("Database inspection/migration warning: %s", exc)

    # Sync `frames.slot_count` with actual `len(slots_json)` for all existing frames (fixes stale DEFAULT 4)
    try:
        with SessionLocal() as db:
            changed = 0
            for fr in db.query(Frame).all():
                try:
                    parsed = json.loads(fr.slots_json) if fr.slots_json else []
                except Exception:
                    parsed = []
                actual = len(parsed) if isinstance(parsed, list) and len(parsed) > 0 else int(fr.slot_count or 4)
                if fr.slot_count != actual:
                    fr.slot_count = actual
                    changed += 1
            if changed:
                db.commit()
    except Exception as exc:
        mig_log.warning("Frame slot_count sync warning: %s", exc)

    # Safe query performance indexes (CREATE INDEX IF NOT EXISTS — works identically on PostgreSQL & SQLite)
    perf_indexes = [
        "CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions (session_token)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions (status)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_created_at ON sessions (created_at)",
        "CREATE INDEX IF NOT EXISTS idx_print_jobs_session_token ON print_jobs (session_token)",
        "CREATE INDEX IF NOT EXISTS idx_print_jobs_status ON print_jobs (status)",
        "CREATE INDEX IF NOT EXISTS idx_print_jobs_created_at ON print_jobs (created_at)",
        "CREATE INDEX IF NOT EXISTS idx_exports_created_at ON exports (created_at)",
        "CREATE INDEX IF NOT EXISTS idx_frames_category ON frames (category)",
    ]
    for idx_ddl in perf_indexes:
        try:
            with engine.begin() as conn:
                if not IS_SQLITE:
                    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                conn.execute(text(idx_ddl))
        except Exception as exc:
            mig_log.warning("Index creation skipped (%s): %s", idx_ddl, exc)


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


FRAME_CATEGORIES: List[Dict[str, str]] = [
    {"id": "daily", "label": "Ngày thường"},
    {"id": "christmas", "label": "Giáng sinh"},
    {"id": "tet", "label": "Tết"},
    {"id": "mid_autumn", "label": "Trung thu"},
]
VALID_FRAME_CATEGORY_IDS = {c["id"] for c in FRAME_CATEGORIES}


def normalize_frame_category(category: Optional[str]) -> str:
    c = (category or "daily").strip().lower()
    return c if c in VALID_FRAME_CATEGORY_IDS else "daily"


def infer_frame_format_type(width: int, height: int, explicit: Optional[str] = None) -> str:
    val = (explicit or "").strip().lower()
    if val in ("strip_2x6", "sheet_4x6"):
        return val
    w = max(1, int(width or 1200))
    h = max(1, int(height or 1800))
    return "strip_2x6" if (w / float(h)) <= 0.45 else "sheet_4x6"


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

    price_val = max(0, int(fr.price or 0))
    # Always trust actual parsed hole count over stale DB default `4`
    slot_cnt = len(slots) if len(slots) > 0 else int(fr.slot_count or 4)
    cat_val = normalize_frame_category(getattr(fr, "category", "daily"))
    w_val = int(fr.width or 1200)
    h_val = int(fr.height or 1800)
    fmt_val = infer_frame_format_type(w_val, h_val, getattr(fr, "format_type", None))
    return {
        "id": fr.id,
        "name": fr.name,
        "category": cat_val,
        "format_type": fmt_val,
        "image_url": display_url,
        "raw_image_url": raw_url,
        "cloudinary_public_id": fr.cloudinary_public_id or "",
        "filename": fr.filename or "",
        "bg_color": fr.bg_color or "#ffffff",
        "width": w_val,
        "height": h_val,
        "output_width": w_val,
        "output_height": h_val,
        "slots": slots,
        "slot_count": slot_cnt,
        "price": price_val,
        "is_premium": bool(fr.is_premium or price_val > 0),
        "includes_video": bool(fr.includes_video),
        "is_default": bool(fr.is_default),
        "storage": "cloudinary" if raw_url.startswith("http") else "local",
        "created_at": created_iso,
        "updated_at": updated_iso,
    }


def list_db_frames(category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return all frames stored in DB (custom frames first by newest, then default starter/seeded frames)."""
    cat_filter = (category or "").strip().lower()
    with SessionLocal() as db:
        q = db.query(Frame)
        if cat_filter and cat_filter != "all" and cat_filter in VALID_FRAME_CATEGORY_IDS:
            q = q.filter(Frame.category == cat_filter)
        rows = (
            q.order_by(Frame.is_default.asc(), Frame.name.asc(), Frame.created_at.desc())
            .all()
        )
        # Keep custom Admin frames newest-first, while built-in/seeded frames stay cleanly 01 -> 10
        custom_rows = sorted(
            [r for r in rows if not r.is_default],
            key=lambda r: r.created_at or datetime.min,
            reverse=True,
        )
        default_rows = sorted(
            [r for r in rows if r.is_default],
            key=lambda r: (r.category or "daily", r.id or "", r.name or ""),
        )
        valid = []
        for fr in custom_rows + default_rows:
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
    price: int = 0,
    is_premium: bool = False,
    includes_video: bool = False,
    category: str = "daily",
    format_type: Optional[str] = None,
    image_url: Optional[str] = None,
    cloudinary_public_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Ensure a built-in/seeded frame exists in the database idempotently without clobbering edits."""
    norm_slots = _normalize_slots(slots)
    cat_norm = normalize_frame_category(category)
    fmt_norm = infer_frame_format_type(width, height, format_type)
    final_url = image_url or f"/frames/{filename}"
    with SessionLocal() as db:
        existing = db.query(Frame).filter(Frame.id == frame_id).first()
        price_int = max(0, int(price or 0))
        if existing:
            unedited = (
                existing.created_at is not None
                and existing.updated_at is not None
                and abs((existing.updated_at - existing.created_at).total_seconds()) < 2.0
            )
            changed = False
            if existing.is_default and unedited:
                if int(existing.price or 0) == 0 and price_int > 0:
                    existing.price = price_int
                    existing.is_premium = bool(is_premium or price_int > 0)
                    existing.includes_video = bool(includes_video)
                    changed = True
                if existing.category != cat_norm:
                    existing.category = cat_norm
                    changed = True
                if existing.width != width or existing.height != height or existing.format_type != fmt_norm:
                    existing.width = int(width)
                    existing.height = int(height)
                    existing.format_type = fmt_norm
                    changed = True
                if not existing.slots_json or len(json.loads(existing.slots_json or "[]")) != len(norm_slots):
                    existing.slots_json = json.dumps(norm_slots, ensure_ascii=False)
                    existing.slot_count = len(norm_slots) or 4
                    changed = True
                if image_url and existing.image_url != final_url:
                    existing.image_url = final_url
                    existing.cloudinary_public_id = cloudinary_public_id
                    changed = True
            if changed:
                db.commit()
                db.refresh(existing)
            return _frame_to_dict(existing)

        fr = Frame(
            id=frame_id,
            name=name,
            category=cat_norm,
            format_type=fmt_norm,
            image_url=final_url,
            cloudinary_public_id=cloudinary_public_id,
            filename=filename,
            bg_color=bg_color,
            width=int(width),
            height=int(height),
            slots_json=json.dumps(norm_slots, ensure_ascii=False),
            is_default=True,
            price=price_int,
            slot_count=len(norm_slots) or 4,
            is_premium=bool(is_premium or price_int > 0),
            includes_video=bool(includes_video),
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
    price: int = 0,
    is_premium: Optional[bool] = None,
    includes_video: bool = False,
    category: str = "daily",
    format_type: Optional[str] = None,
) -> Dict[str, Any]:
    norm_slots = _normalize_slots(slots)
    price_int = max(0, int(price or 0))
    prem = bool(is_premium) if is_premium is not None else (price_int > 0)
    cat_norm = normalize_frame_category(category)
    w_int = int(width) or 1200
    h_int = int(height) or 1800
    fmt_norm = infer_frame_format_type(w_int, h_int, format_type)
    with SessionLocal() as db:
        fid = frame_id or f"frame_{uuid.uuid4().hex[:10]}"
        fr = Frame(
            id=fid,
            name=(name or "").strip() or "Khung chưa đặt tên",
            category=cat_norm,
            format_type=fmt_norm,
            image_url=image_url,
            cloudinary_public_id=cloudinary_public_id,
            filename=filename,
            bg_color=bg_color or "#ffffff",
            width=w_int,
            height=h_int,
            slots_json=json.dumps(norm_slots, ensure_ascii=False),
            is_default=is_default,
            price=price_int,
            slot_count=len(norm_slots) or 4,
            is_premium=prem,
            includes_video=bool(includes_video),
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
    price: Optional[int] = None,
    is_premium: Optional[bool] = None,
    includes_video: Optional[bool] = None,
    category: Optional[str] = None,
    format_type: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        fr = db.query(Frame).filter(Frame.id == frame_id).first()
        if not fr:
            return None
        if name is not None:
            fr.name = name.strip() or fr.name
        if category is not None:
            fr.category = normalize_frame_category(category)
        if format_type is not None:
            fr.format_type = infer_frame_format_type(
                width if width is not None else fr.width,
                height if height is not None else fr.height,
                format_type,
            )
        if slots is not None:
            norm_slots = _normalize_slots(slots)
            fr.slots_json = json.dumps(norm_slots, ensure_ascii=False)
            fr.slot_count = len(norm_slots) or 4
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
        if price is not None:
            fr.price = max(0, int(price))
            if is_premium is None:
                fr.is_premium = fr.price > 0
        if is_premium is not None:
            fr.is_premium = bool(is_premium)
        if includes_video is not None:
            fr.includes_video = bool(includes_video)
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

def _parse_bool_setting(raw: Any, default: bool = False) -> bool:
    """Strict boolean parser: never mis-parses string 'false'/'0' as True."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    text_val = str(raw if raw is not None else "").strip().lower()
    if text_val in ("true", "1", "yes", "on"):
        return True
    if text_val in ("false", "0", "no", "off"):
        return False
    return bool(default)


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


def get_all_switch_states() -> Dict[str, bool]:
    """Read all 3 master switches directly from PostgreSQL/SQLite in one fresh query (zero in-memory cache)."""
    keys = ("camera_tether_mode", "pricing_enabled", "free_watermark_enabled")
    with SessionLocal() as db:
        rows = db.query(AppSetting).filter(AppSetting.key.in_(keys)).all()
        mapping = {r.key: r.value for r in rows}
    tether_on = _parse_bool_setting(mapping.get("camera_tether_mode"), default=False)
    pricing_on = _parse_bool_setting(mapping.get("pricing_enabled"), default=False)
    wm_on = _parse_bool_setting(mapping.get("free_watermark_enabled"), default=False)
    return {
        "camera_tether_mode": tether_on,
        "pricing_enabled": pricing_on,
        "paid_mode": pricing_on,
        "online_mode": pricing_on,
        "free_watermark_enabled": wm_on,
    }


def set_switch_states(
    camera_tether_mode: Optional[bool] = None,
    pricing_enabled: Optional[bool] = None,
    free_watermark_enabled: Optional[bool] = None,
) -> Dict[str, bool]:
    """Atomically commit any subset of the 3 master switches to DB and return the freshly committed booleans."""
    updates: Dict[str, str] = {}
    if camera_tether_mode is not None:
        updates["camera_tether_mode"] = "true" if _parse_bool_setting(camera_tether_mode, False) else "false"
    if pricing_enabled is not None:
        p_str = "true" if _parse_bool_setting(pricing_enabled, True) else "false"
        updates["pricing_enabled"] = p_str
        updates["online_mode"] = p_str
    if free_watermark_enabled is not None:
        updates["free_watermark_enabled"] = "true" if _parse_bool_setting(free_watermark_enabled, False) else "false"

    if updates:
        now = datetime.now(timezone.utc)
        with SessionLocal() as db:
            existing = {
                r.key: r
                for r in db.query(AppSetting).filter(AppSetting.key.in_(list(updates.keys()))).all()
            }
            for k, v in updates.items():
                if k in existing:
                    existing[k].value = v
                    existing[k].updated_at = now
                else:
                    db.add(AppSetting(key=k, value=v, updated_at=now))
            db.commit()

    return get_all_switch_states()


def get_camera_tether_mode() -> bool:
    return _parse_bool_setting(get_db_setting("camera_tether_mode", "false"), default=False)


def set_camera_tether_mode(enabled: bool) -> bool:
    val = _parse_bool_setting(enabled, default=False)
    set_db_setting("camera_tether_mode", "true" if val else "false")
    return val


def is_payment_bypass_active() -> bool:
    """Derived strictly from PostgreSQL `pricing_enabled` (Single Source of Truth; env never overrides DB)."""
    return not get_pricing_enabled()


def get_pricing_enabled() -> bool:
    """
    Global Paid Mode switch — Single Source of Truth is PostgreSQL (`app_settings.pricing_enabled`).
    Never silently overridden by environment variables so Admin toggle in `/admin` always persists across F5/restarts.
    """
    return _parse_bool_setting(get_db_setting("pricing_enabled", "false"), default=False)


def set_pricing_enabled(enabled: bool) -> bool:
    val = _parse_bool_setting(enabled, default=False)
    res = set_switch_states(pricing_enabled=val)
    return bool(res.get("pricing_enabled", val))


def get_free_watermark_enabled() -> bool:
    """Whether to stamp watermark/logo on free (effective_price == 0) exports (default False: clean photo)."""
    return _parse_bool_setting(get_db_setting("free_watermark_enabled", "false"), default=False)


def set_free_watermark_enabled(enabled: bool) -> bool:
    val = _parse_bool_setting(enabled, default=False)
    set_db_setting("free_watermark_enabled", "true" if val else "false")
    return val


def get_online_mode() -> bool:
    return get_pricing_enabled()


def set_online_mode(enabled: bool) -> bool:
    return set_pricing_enabled(enabled)


def get_active_tether_frame_id() -> str:
    return get_db_setting("active_tether_frame_id", "").strip()


def set_active_tether_frame_id(frame_id: str) -> str:
    return set_db_setting("active_tether_frame_id", (frame_id or "").strip())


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


def get_env_watcher_api_key() -> str:
    return (
        os.environ.get("WATCHER_API_KEY", "").strip()
        or os.environ.get("TETHER_API_KEY", "").strip()
    )


def get_or_create_tether_token() -> str:
    """
    Return the active Watcher/Tether API key:
    - Prioritizes WATCHER_API_KEY (or legacy TETHER_API_KEY) env var.
    - Otherwise auto-generates and persists a strong random token in DB `settings` table.
    """
    env_key = get_env_watcher_api_key()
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
    env_key = get_env_watcher_api_key()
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
        "frame_id": ts.frame_id or "",
        "photo_limit": ts.photo_limit or 6,
        "video_filename": ts.video_filename or "",
        "video_url": ts.video_url or "",
        "video_public_id": ts.video_public_id or "",
        "composed_filename": ts.composed_filename or "",
        "composed_url": ts.composed_url or "",
        "drive_folder_id": getattr(ts, "drive_folder_id", None) or "",
        "drive_folder_url": getattr(ts, "drive_folder_url", None) or "",
        "drive_video_file_id": getattr(ts, "drive_video_file_id", None) or "",
        "drive_composed_file_id": getattr(ts, "drive_composed_file_id", None) or "",
        "created_at": ts.created_at.isoformat(timespec="seconds") if ts.created_at else "",
        "updated_at": ts.updated_at.isoformat(timespec="seconds") if ts.updated_at else "",
    }


def create_tether_session(label: str = "", photo_limit: int = 6, frame_id: str = "") -> Dict[str, Any]:
    now_local = datetime.now()
    sid = f"Tether_{now_local.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    clean_label = (label or "").strip()[:120] or f"Lượt chụp máy ảnh • {now_local.strftime('%H:%M:%S')}"
    clamped_limit = max(2, min(20, int(photo_limit or 6)))
    fid = (frame_id or get_active_tether_frame_id() or "").strip()
    with SessionLocal() as db:
        row = TetherSession(
            id=sid,
            label=clean_label,
            frame_id=fid or None,
            photo_limit=clamped_limit,
            video_filename=None,
            video_url=None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        set_active_tether_session_id(sid)
        if fid:
            set_active_tether_frame_id(fid)
        return _tether_session_to_dict(row)


def update_tether_session_frame(session_id: str, frame_id: str, photo_limit: Optional[int] = None) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        if not row:
            return None
        row.frame_id = (frame_id or "").strip() or None
        if photo_limit is not None:
            row.photo_limit = max(2, min(20, int(photo_limit)))
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _tether_session_to_dict(row)


def get_tether_session(session_id: str) -> Optional[Dict[str, Any]]:
    if not session_id:
        return None
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        return _tether_session_to_dict(row) if row else None


def set_tether_session_video(
    session_id: str,
    video_filename: str = "",
    video_url: str = "",
    video_public_id: str = "",
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        if not row:
            return None
        row.video_filename = video_filename or None
        row.video_url = video_url or None
        row.video_public_id = video_public_id or None
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _tether_session_to_dict(row)


def set_tether_session_composed(
    session_id: str,
    composed_filename: str = "",
    composed_url: str = "",
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        if not row:
            return None
        row.composed_filename = composed_filename or None
        row.composed_url = composed_url or None
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _tether_session_to_dict(row)


def set_tether_session_drive(
    session_id: str,
    drive_folder_id: Optional[str] = None,
    drive_folder_url: Optional[str] = None,
    drive_video_file_id: Optional[str] = None,
    drive_composed_file_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(TetherSession).filter(TetherSession.id == session_id).first()
        if not row:
            return None
        if drive_folder_id:
            row.drive_folder_id = drive_folder_id.strip()
        if drive_folder_url:
            row.drive_folder_url = drive_folder_url.strip()
        if drive_video_file_id:
            row.drive_video_file_id = drive_video_file_id.strip()
        if drive_composed_file_id:
            row.drive_composed_file_id = drive_composed_file_id.strip()
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _tether_session_to_dict(row)


def list_tether_sessions(limit: int = 20) -> List[Dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.query(TetherSession).order_by(TetherSession.created_at.desc()).limit(limit).all()
        return [_tether_session_to_dict(r) for r in rows]


# ---------- VietQR Payment Orders CRUD (PostgreSQL / SQLite) ----------

ORDER_EXPIRY_MINUTES = 30


def _order_to_dict(o: Order) -> Dict[str, Any]:
    return {
        "id": o.id,
        "order_code": o.order_code,
        "user_id": o.user_id or "",
        "frame_id": o.frame_id,
        "package_id": o.package_id or "",
        "session_id": o.session_id,
        "amount": int(o.amount or 0),
        "status": o.status,
        "payment_provider": o.payment_provider or "",
        "provider_tx_id": o.provider_tx_id or "",
        "created_at": o.created_at.isoformat(timespec="seconds") if o.created_at else "",
        "paid_at": o.paid_at.isoformat(timespec="seconds") if o.paid_at else "",
    }


def _is_order_expired(o: Order) -> bool:
    if o.status != "pending" or not o.created_at:
        return False
    created = o.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    delta = (datetime.now(timezone.utc) - created).total_seconds()
    return delta > ORDER_EXPIRY_MINUTES * 60


_ORDER_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def create_payment_order(
    user_id: str,
    frame_id: str,
    session_id: str,
    amount: int,
    package_id: Optional[str] = None,
    prefix: str = "PB",
) -> Dict[str, Any]:
    import secrets as _secrets
    pkg_id = (package_id or "").strip() or None
    pfx = (prefix or "PB").strip().upper()
    if pfx not in ("PB", "PR", "FR"):
        pfx = "PB"
    with SessionLocal() as db:
        # Reuse existing valid pending order for the same (user, frame/package, session, amount, prefix)
        q = db.query(Order).filter(
            Order.user_id == user_id,
            Order.frame_id == frame_id,
            Order.session_id == session_id,
            Order.amount == int(amount),
            Order.status == "pending",
            Order.order_code.like(f"{pfx}%"),
        )
        if pkg_id:
            q = q.filter(Order.package_id == pkg_id)
        existing_pending = q.order_by(Order.created_at.desc()).first()
        if existing_pending and not _is_order_expired(existing_pending):
            return _order_to_dict(existing_pending)

        # Generate short, unique, uppercase bank-safe memo: PB + 6 chars (or PR + 6 chars for print-later)
        order_code = ""
        for _ in range(30):
            suffix = "".join(_secrets.choice(_ORDER_CODE_ALPHABET) for _ in range(6))
            cand = f"{pfx}{suffix}"
            if not db.query(Order).filter(Order.order_code == cand).first():
                order_code = cand
                break
        if not order_code:
            order_code = f"{pfx}{uuid.uuid4().hex[:6].upper()}"

        row = Order(
            id=f"ord_{uuid.uuid4().hex[:12]}",
            order_code=order_code,
            user_id=user_id,
            frame_id=frame_id,
            package_id=pkg_id,
            session_id=session_id,
            amount=max(0, int(amount)),
            status="pending",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _order_to_dict(row)


def expire_superseded_pending_orders(
    session_id: str,
    prefix: str = "PB",
    keep_order_code: str = "",
) -> int:
    """Expire older pending orders for the same session when user goes Back and picks a different package."""
    sid = (session_id or "").strip()
    pfx = (prefix or "PB").strip().upper()
    keep = (keep_order_code or "").strip().upper()
    if not sid:
        return 0
    with SessionLocal() as db:
        q = db.query(Order).filter(
            Order.session_id == sid,
            Order.status == "pending",
            Order.order_code.like(f"{pfx}%"),
        )
        if keep:
            q = q.filter(Order.order_code != keep)
        rows = q.all()
        for r in rows:
            r.status = "expired"
        if rows:
            db.commit()
        return len(rows)


def cancel_awaiting_print_jobs_for_session(session_token: str) -> int:
    """Cancel older unpaid `awaiting_payment` print jobs & expire their `PR...` orders before creating a new choice."""
    tok = (session_token or "").strip()
    if not tok:
        return 0
    with SessionLocal() as db:
        rows = (
            db.query(PrintJob)
            .filter(
                PrintJob.session_token == tok,
                PrintJob.status == "pending",
                PrintJob.payment_status == "awaiting_payment",
            )
            .all()
        )
        order_codes = []
        for r in rows:
            r.status = "cancelled"
            if r.order_code:
                order_codes.append(r.order_code)
        if order_codes:
            for o in db.query(Order).filter(Order.order_code.in_(order_codes), Order.status == "pending").all():
                o.status = "expired"
        if rows:
            db.commit()
        return len(rows)


def is_payment_tx_processed(provider_tx_id: str) -> bool:
    """Return True if a bank transaction referenceCode/id has already been applied to ANY paid order or print job."""
    tx = (provider_tx_id or "").strip()
    if not tx:
        return False
    with SessionLocal() as db:
        found_ord = db.query(Order).filter(
            Order.provider_tx_id == tx,
            Order.status == "paid",
        ).first()
        if found_ord is not None:
            return True
        found_pj = db.query(PrintJob).filter(
            PrintJob.payment_tx_id == tx,
            PrintJob.payment_status == "paid",
        ).first()
        return found_pj is not None


def list_pending_frame_orders(limit: int = 50) -> List[Dict[str, Any]]:
    """List pending `FR...` frame unlock orders (non-expired) for Admin counter cash confirmation."""
    with SessionLocal() as db:
        rows = (
            db.query(Order)
            .filter(Order.status == "pending", Order.order_code.like("FR%"))
            .order_by(Order.created_at.desc())
            .limit(max(1, min(100, limit)))
            .all()
        )
        out: List[Dict[str, Any]] = []
        changed = False
        for r in rows:
            if _is_order_expired(r):
                r.status = "expired"
                changed = True
            else:
                out.append(_order_to_dict(r))
        if changed:
            db.commit()
        return out


def get_order_by_code(order_code: str) -> Optional[Dict[str, Any]]:
    code = (order_code or "").strip().upper()
    if not code:
        return None
    with SessionLocal() as db:
        row = db.query(Order).filter(Order.order_code == code).first()
        if not row:
            return None
        if _is_order_expired(row):
            row.status = "expired"
            db.commit()
            db.refresh(row)
        return _order_to_dict(row)


def mark_order_paid(
    order_code: str,
    received_amount: int,
    provider: str = "webhook",
    provider_tx_id: str = "",
) -> Optional[Dict[str, Any]]:
    code = (order_code or "").strip().upper()
    if not code:
        return None
    clean_tx = (provider_tx_id or "").strip()[:128]
    with SessionLocal() as db:
        if clean_tx:
            dup = db.query(Order).filter(Order.provider_tx_id == clean_tx, Order.status == "paid").first()
            if dup is not None:
                return None
        row = db.query(Order).filter(Order.order_code == code).first()
        if not row:
            return None
        if row.status == "paid":
            return None
        if int(received_amount) < int(row.amount):
            return None
        # Atomic conditional UPDATE prevents race-condition double settlement when SePay fires 2 parallel webhooks
        now = datetime.now(timezone.utc)
        affected = (
            db.query(Order)
            .filter(Order.order_code == code, Order.status != "paid")
            .update(
                {
                    Order.status: "paid",
                    Order.payment_provider: provider[:32],
                    Order.provider_tx_id: clean_tx,
                    Order.paid_at: now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
        if affected != 1:
            return None
        fresh = db.query(Order).filter(Order.order_code == code).first()
        return _order_to_dict(fresh) if fresh else None


def has_paid_order(user_id: str, frame_id: str, session_id: Optional[str] = None, order_code: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Strictly check whether a user has a PAID order unlocking `frame_id`
    (matching either specific order_code, or (user_id + frame_id + session_id), or (user_id + frame_id) paid recently).
    """
    uid = str(user_id or "").strip()
    fid = str(frame_id or "").strip()
    if not uid or not fid:
        return None
    with SessionLocal() as db:
        q = db.query(Order).filter(
            Order.user_id == uid,
            Order.frame_id == fid,
            Order.status == "paid",
        )
        if order_code:
            match = q.filter(Order.order_code == order_code.strip().upper()).first()
            if match:
                return _order_to_dict(match)
        if session_id:
            match = q.filter(Order.session_id == session_id).order_by(Order.paid_at.desc()).first()
            if match:
                return _order_to_dict(match)
        # Also allow reusing a paid unlock for the same user+frame if paid within last 24h (e.g. student re-uploads photos for same paid frame)
        latest = q.order_by(Order.paid_at.desc()).first()
        if latest and latest.paid_at:
            pt = latest.paid_at if latest.paid_at.tzinfo else latest.paid_at.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - pt).total_seconds() <= 86400:
                return _order_to_dict(latest)
        return None


def list_user_unlocked_frame_ids(user_id: str) -> List[str]:
    uid = str(user_id or "").strip()
    if not uid:
        return []
    with SessionLocal() as db:
        rows = db.query(Order).filter(Order.user_id == uid, Order.status == "paid").all()
        now = datetime.now(timezone.utc)
        unlocked = set()
        for r in rows:
            if not r.paid_at:
                continue
            pt = r.paid_at if r.paid_at.tzinfo else r.paid_at.replace(tzinfo=timezone.utc)
            if (now - pt).total_seconds() <= 86400:
                if r.frame_id and not r.frame_id.startswith("pkg:"):
                    unlocked.add(r.frame_id)
        return sorted(unlocked)


def has_paid_package_order(
    user_id: str,
    package_id: str,
    session_id: Optional[str] = None,
    order_code: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    pid = str(package_id or "").strip()
    if not uid or not pid:
        return None
    with SessionLocal() as db:
        q = db.query(Order).filter(
            Order.user_id == uid,
            or_(Order.package_id == pid, Order.frame_id == f"pkg:{pid}"),
            Order.status == "paid",
        )
        if order_code:
            match = q.filter(Order.order_code == order_code.strip().upper()).first()
            if match:
                return _order_to_dict(match)
        if session_id:
            match = q.filter(Order.session_id == session_id).order_by(Order.paid_at.desc()).first()
            if match:
                return _order_to_dict(match)
        latest = q.order_by(Order.paid_at.desc()).first()
        if latest and latest.paid_at:
            pt = latest.paid_at if latest.paid_at.tzinfo else latest.paid_at.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - pt).total_seconds() <= 86400:
                return _order_to_dict(latest)
        return None


def list_user_unlocked_package_ids(user_id: str) -> List[str]:
    uid = str(user_id or "").strip()
    if not uid:
        return []
    with SessionLocal() as db:
        rows = db.query(Order).filter(Order.user_id == uid, Order.status == "paid").all()
        now = datetime.now(timezone.utc)
        unlocked = set()
        for r in rows:
            if not r.paid_at:
                continue
            pt = r.paid_at if r.paid_at.tzinfo else r.paid_at.replace(tzinfo=timezone.utc)
            if (now - pt).total_seconds() <= 86400:
                if r.package_id:
                    unlocked.add(r.package_id)
                elif r.frame_id and r.frame_id.startswith("pkg:"):
                    unlocked.add(r.frame_id[4:])
        return sorted(unlocked)


# ---------- 6 Default Shoot Packages (Idempotent Seed & Admin CRUD) ----------

DEFAULT_SHOOT_PACKAGES: List[Dict[str, Any]] = [
    {
        "id": "pkg_mini",
        "name": "Gói Mini (3 ảnh)",
        "price": 10000,
        "shot_count": 3,
        "countdown_per_shot_sec": 5,
        "shoot_duration_sec": 60,
        "description": "1–2 người, chụp nhanh",
        "sort_order": 1,
    },
    {
        "id": "pkg_standard",
        "name": "Gói Chuẩn (4 ảnh)",
        "price": 15000,
        "shot_count": 4,
        "countdown_per_shot_sec": 7,
        "shoot_duration_sec": 90,
        "description": "2–3 người, khung 1x4 hoặc 2x2",
        "sort_order": 2,
    },
    {
        "id": "pkg_long",
        "name": "Gói Dài (6 ảnh)",
        "price": 20000,
        "shot_count": 6,
        "countdown_per_shot_sec": 7,
        "shoot_duration_sec": 120,
        "description": "3–4 người, chụp dư lọc ảnh đẹp",
        "sort_order": 3,
    },
    {
        "id": "pkg_group",
        "name": "Gói Nhóm (8 ảnh)",
        "price": 25000,
        "shot_count": 8,
        "countdown_per_shot_sec": 10,
        "shoot_duration_sec": 180,
        "description": "Nhóm 4–6 người, thoải mái xếp đội hình",
        "sort_order": 4,
    },
    {
        "id": "pkg_team",
        "name": "Gói Đại Gia Đình / Team (10 ảnh)",
        "price": 30000,
        "shot_count": 10,
        "countdown_per_shot_sec": 10,
        "shoot_duration_sec": 240,
        "description": "Nhóm 6–10 người (hội bạn thân, ban điều hành CLB)",
        "sort_order": 5,
    },
    {
        "id": "pkg_class",
        "name": "Gói Lớp / Đông Vui (12 ảnh)",
        "price": 35000,
        "shot_count": 12,
        "countdown_per_shot_sec": 12,
        "shoot_duration_sec": 300,
        "description": "Nhóm 10+ người, vừa xếp đội hình vừa tạo dáng thoải mái",
        "sort_order": 6,
    },
]

DEFAULT_PRINT_PACKAGES: List[Dict[str, Any]] = [
    {
        "id": "print_1",
        "name": "In lẻ 1 bản",
        "copies": 1,
        "price": 10000,
        "description": "In 1 tờ ảnh 300 DPI sắc nét (Strip tự ghép đôi 2 dải)",
        "sort_order": 1,
    },
    {
        "id": "print_2",
        "name": "In đôi 2 bản",
        "copies": 2,
        "price": 15000,
        "description": "Tiết kiệm 5.000đ — chia sẻ cùng bạn bè",
        "sort_order": 2,
    },
    {
        "id": "print_4",
        "name": "Combo Nhóm 4 bản",
        "copies": 4,
        "price": 25000,
        "description": "Siêu hời (~6.250đ/tờ) cho nhóm bạn thân / cả nhóm chụp",
        "sort_order": 3,
    },
]


def _package_to_dict(p: ShootPackage) -> Dict[str, Any]:
    sc = max(1, int(p.shot_count or 4))
    return {
        "id": p.id,
        "name": p.name,
        "price": max(0, int(p.price or 0)),
        "shots": sc,
        "shot_count": sc,
        "countdown_per_shot_sec": max(0, int(p.countdown_per_shot_sec if p.countdown_per_shot_sec is not None else 7)),
        "shoot_duration_sec": max(10, int(p.shoot_duration_sec or 90)),
        "description": p.description or "",
        "sort_order": int(p.sort_order or 0),
        "is_active": bool(p.is_active),
        "is_default": bool(p.is_default),
        "customized_by_admin": bool(p.customized_by_admin),
        "created_at": p.created_at.isoformat(timespec="seconds") if p.created_at else "",
        "updated_at": p.updated_at.isoformat(timespec="seconds") if p.updated_at else "",
    }


def seed_default_packages(force_reset: bool = False) -> List[Dict[str, Any]]:
    """
    Idempotently seed the 6 default shoot packages ONLY when table is empty (or force_reset=True).
    NEVER overwrites prices, names, or visibility customized by Admin across Render restarts!
    """
    with SessionLocal() as db:
        existing_count = db.query(ShootPackage).count()
        if existing_count == 0 or force_reset:
            for spec in DEFAULT_SHOOT_PACKAGES:
                row = db.query(ShootPackage).filter(ShootPackage.id == spec["id"]).first()
                if row is None:
                    row = ShootPackage(
                        id=spec["id"],
                        name=spec["name"],
                        price=spec["price"],
                        shot_count=spec["shot_count"],
                        countdown_per_shot_sec=spec["countdown_per_shot_sec"],
                        shoot_duration_sec=spec["shoot_duration_sec"],
                        description=spec["description"],
                        sort_order=spec["sort_order"],
                        is_active=True,
                        is_default=True,
                        customized_by_admin=False,
                    )
                    db.add(row)
                elif force_reset:
                    row.name = spec["name"]
                    row.price = spec["price"]
                    row.shot_count = spec["shot_count"]
                    row.countdown_per_shot_sec = spec["countdown_per_shot_sec"]
                    row.shoot_duration_sec = spec["shoot_duration_sec"]
                    row.description = spec["description"]
                    row.sort_order = spec["sort_order"]
                    row.is_active = True
                    row.is_default = True
                    row.customized_by_admin = False
                    row.updated_at = datetime.now(timezone.utc)
            db.commit()
        rows = db.query(ShootPackage).order_by(ShootPackage.sort_order.asc(), ShootPackage.created_at.asc()).all()
        return [_package_to_dict(r) for r in rows]


def list_db_packages(include_inactive: bool = False) -> List[Dict[str, Any]]:
    with SessionLocal() as db:
        q = db.query(ShootPackage)
        if not include_inactive:
            q = q.filter(ShootPackage.is_active.is_(True))
        rows = q.order_by(ShootPackage.sort_order.asc(), ShootPackage.created_at.asc()).all()
        return [_package_to_dict(r) for r in rows]


def get_db_package(package_id: str) -> Optional[Dict[str, Any]]:
    pid = (package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(ShootPackage).filter(ShootPackage.id == pid).first()
        return _package_to_dict(row) if row else None


def create_db_package(
    name: str,
    price: int = 15000,
    shot_count: int = 4,
    countdown_per_shot_sec: int = 7,
    shoot_duration_sec: int = 90,
    description: str = "",
    is_active: bool = True,
    sort_order: Optional[int] = None,
) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:160]
    if not clean_name:
        raise ValueError("Tên gói chụp không được để trống.")
    with SessionLocal() as db:
        if sort_order is None:
            max_sort = max([int(r[0] or 0) for r in db.query(ShootPackage.sort_order).all()] or [0])
            sort_order = max_sort + 1
        row = ShootPackage(
            id=f"pkg_{uuid.uuid4().hex[:10]}",
            name=clean_name,
            price=max(0, int(price or 0)),
            shot_count=max(1, min(30, int(shot_count or 4))),
            countdown_per_shot_sec=max(0, min(60, int(countdown_per_shot_sec if countdown_per_shot_sec is not None else 7))),
            shoot_duration_sec=max(15, min(1800, int(shoot_duration_sec or 90))),
            description=(description or "").strip()[:300],
            sort_order=int(sort_order),
            is_active=bool(is_active),
            is_default=False,
            customized_by_admin=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _package_to_dict(row)


def update_db_package(
    package_id: str,
    name: Optional[str] = None,
    price: Optional[int] = None,
    shot_count: Optional[int] = None,
    countdown_per_shot_sec: Optional[int] = None,
    shoot_duration_sec: Optional[int] = None,
    description: Optional[str] = None,
    is_active: Optional[bool] = None,
    sort_order: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    pid = (package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(ShootPackage).filter(ShootPackage.id == pid).first()
        if not row:
            return None
        if name is not None and name.strip():
            row.name = name.strip()[:160]
        if price is not None:
            row.price = max(0, int(price))
        if shot_count is not None:
            row.shot_count = max(1, min(30, int(shot_count)))
        if countdown_per_shot_sec is not None:
            row.countdown_per_shot_sec = max(0, min(60, int(countdown_per_shot_sec)))
        if shoot_duration_sec is not None:
            row.shoot_duration_sec = max(15, min(1800, int(shoot_duration_sec)))
        if description is not None:
            row.description = description.strip()[:300]
        if is_active is not None:
            row.is_active = bool(is_active)
        if sort_order is not None:
            row.sort_order = int(sort_order)
        row.customized_by_admin = True
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _package_to_dict(row)


def delete_db_package(package_id: str) -> Optional[Dict[str, Any]]:
    pid = (package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(ShootPackage).filter(ShootPackage.id == pid).first()
        if not row:
            return None
        snap = _package_to_dict(row)
        db.delete(row)
        db.commit()
        return snap


# ---------- Print Packages CRUD (`print_packages`) ----------

def _print_package_to_dict(p: PrintPackage) -> Dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "copies": max(1, min(20, int(p.copies or 1))),
        "price": max(0, int(p.price or 0)),
        "description": p.description or "",
        "sort_order": int(p.sort_order or 0),
        "is_active": bool(p.is_active),
        "is_default": bool(p.is_default),
        "customized_by_admin": bool(p.customized_by_admin),
        "created_at": p.created_at.isoformat(timespec="seconds") if p.created_at else "",
        "updated_at": p.updated_at.isoformat(timespec="seconds") if p.updated_at else "",
    }


def seed_default_print_packages(force_reset: bool = False) -> List[Dict[str, Any]]:
    """
    Idempotently seed the 3 default print packages ONLY when table is empty (or force_reset=True).
    Never overwrites Admin edits on Render restart.
    """
    with SessionLocal() as db:
        existing_count = db.query(PrintPackage).count()
        if existing_count == 0 or force_reset:
            for spec in DEFAULT_PRINT_PACKAGES:
                row = db.query(PrintPackage).filter(PrintPackage.id == spec["id"]).first()
                if row is None:
                    row = PrintPackage(
                        id=spec["id"],
                        name=spec["name"],
                        copies=spec["copies"],
                        price=spec["price"],
                        description=spec["description"],
                        sort_order=spec["sort_order"],
                        is_active=True,
                        is_default=True,
                        customized_by_admin=False,
                    )
                    db.add(row)
                elif force_reset:
                    row.name = spec["name"]
                    row.copies = spec["copies"]
                    row.price = spec["price"]
                    row.description = spec["description"]
                    row.sort_order = spec["sort_order"]
                    row.is_active = True
                    row.is_default = True
                    row.customized_by_admin = False
                    row.updated_at = datetime.now(timezone.utc)
            db.commit()
        rows = db.query(PrintPackage).order_by(PrintPackage.sort_order.asc(), PrintPackage.created_at.asc()).all()
        return [_print_package_to_dict(r) for r in rows]


def list_db_print_packages(include_inactive: bool = False) -> List[Dict[str, Any]]:
    with SessionLocal() as db:
        q = db.query(PrintPackage)
        if not include_inactive:
            q = q.filter(PrintPackage.is_active.is_(True))
        rows = q.order_by(PrintPackage.sort_order.asc(), PrintPackage.created_at.asc()).all()
        return [_print_package_to_dict(r) for r in rows]


def get_db_print_package(print_package_id: str) -> Optional[Dict[str, Any]]:
    pid = (print_package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(PrintPackage).filter(PrintPackage.id == pid).first()
        return _print_package_to_dict(row) if row else None


def create_db_print_package(
    name: str,
    copies: int = 1,
    price: int = 10000,
    description: str = "",
    is_active: bool = True,
    sort_order: Optional[int] = None,
) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:160]
    if not clean_name:
        raise ValueError("Tên gói in không được để trống.")
    with SessionLocal() as db:
        if sort_order is None:
            max_sort = max([int(r[0] or 0) for r in db.query(PrintPackage.sort_order).all()] or [0])
            sort_order = max_sort + 1
        row = PrintPackage(
            id=f"print_{uuid.uuid4().hex[:10]}",
            name=clean_name,
            copies=max(1, min(20, int(copies or 1))),
            price=max(0, int(price or 0)),
            description=(description or "").strip()[:300],
            sort_order=int(sort_order),
            is_active=bool(is_active),
            is_default=False,
            customized_by_admin=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _print_package_to_dict(row)


def update_db_print_package(
    print_package_id: str,
    name: Optional[str] = None,
    copies: Optional[int] = None,
    price: Optional[int] = None,
    description: Optional[str] = None,
    is_active: Optional[bool] = None,
    sort_order: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    pid = (print_package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(PrintPackage).filter(PrintPackage.id == pid).first()
        if not row:
            return None
        if name is not None and name.strip():
            row.name = name.strip()[:160]
        if copies is not None:
            row.copies = max(1, min(20, int(copies)))
        if price is not None:
            row.price = max(0, int(price))
        if description is not None:
            row.description = description.strip()[:300]
        if is_active is not None:
            row.is_active = bool(is_active)
        if sort_order is not None:
            row.sort_order = int(sort_order)
        row.customized_by_admin = True
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _print_package_to_dict(row)


def delete_db_print_package(print_package_id: str) -> Optional[Dict[str, Any]]:
    pid = (print_package_id or "").strip()
    if not pid:
        return None
    with SessionLocal() as db:
        row = db.query(PrintPackage).filter(PrintPackage.id == pid).first()
        if not row:
            return None
        snap = _print_package_to_dict(row)
        db.delete(row)
        db.commit()
        return snap


# ---------- Persistent Composed Exports (PostgreSQL / SQLite + Cloudinary URLs) ----------

def _parse_raw_image_urls(raw_json: Optional[str]) -> List[Dict[str, Any]]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        if not isinstance(parsed, list):
            return []
        clean: List[Dict[str, Any]] = []
        for idx, item in enumerate(parsed, start=1):
            if not isinstance(item, dict):
                continue
            url = str(item.get("secure_url") or item.get("url") or "").strip()
            pid = str(item.get("public_id") or "").strip()
            if not url:
                continue
            clean.append({
                "index": int(item.get("index") or idx),
                "secure_url": url,
                "public_id": pid,
                "filename": str(item.get("filename") or f"raw_{idx:02d}.jpg").strip(),
            })
        return clean
    except Exception:
        return []


def _export_to_dict(e: ExportRecord) -> Dict[str, Any]:
    return {
        "id": e.id,
        "filename": e.filename or "",
        "image_url": e.image_url or "",
        "cloudinary_public_id": e.cloudinary_public_id or "",
        "raw_image_urls": _parse_raw_image_urls(getattr(e, "raw_image_urls", None)),
        "gif_filename": e.gif_filename or "",
        "gif_url": e.gif_url or "",
        "mp4_filename": e.mp4_filename or "",
        "mp4_url": e.mp4_url or "",
        "print_sheet_filename": getattr(e, "print_sheet_filename", "") or "",
        "print_sheet_url": getattr(e, "print_sheet_url", "") or "",
        "frame_id": e.frame_id or "",
        "frame_name": e.frame_name or "",
        "session_id": e.session_id or "",
        "user_id": e.user_id or "",
        "user_email": (e.user_email or "").lower(),
        "user_name": e.user_name or "",
        "footer_text": e.footer_text or "",
        "created_at": e.created_at.isoformat(timespec="seconds") if e.created_at else "",
    }


def save_db_export(
    export_id: str,
    filename: str,
    frame_name: str,
    session_id: str,
    frame_id: str = "",
    image_url: str = "",
    cloudinary_public_id: str = "",
    gif_filename: str = "",
    gif_url: str = "",
    mp4_filename: str = "",
    mp4_url: str = "",
    print_sheet_filename: str = "",
    print_sheet_url: str = "",
    user_id: str = "",
    user_email: str = "",
    user_name: str = "",
    footer_text: str = "",
) -> Dict[str, Any]:
    with SessionLocal() as db:
        row = ExportRecord(
            id=export_id,
            filename=filename,
            image_url=image_url or None,
            cloudinary_public_id=cloudinary_public_id or None,
            gif_filename=gif_filename or None,
            gif_url=gif_url or None,
            mp4_filename=mp4_filename or None,
            mp4_url=mp4_url or None,
            print_sheet_filename=print_sheet_filename or None,
            print_sheet_url=print_sheet_url or None,
            frame_id=frame_id or None,
            frame_name=frame_name or "",
            session_id=session_id or "",
            user_id=user_id or None,
            user_email=(user_email or "").lower() or None,
            user_name=user_name or None,
            footer_text=(footer_text or "")[:200] or None,
        )
        db.merge(row)
        db.commit()
        saved = db.query(ExportRecord).filter(ExportRecord.id == export_id).first()
        return _export_to_dict(saved) if saved else _export_to_dict(row)


def get_db_export(export_id: str) -> Optional[Dict[str, Any]]:
    eid = (export_id or "").strip()
    if not eid:
        return None
    with SessionLocal() as db:
        row = db.query(ExportRecord).filter(ExportRecord.id == eid).first()
        return _export_to_dict(row) if row else None


def list_db_user_exports(user_id: str, user_email: str = "", google_id: str = "") -> List[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    gid = str(google_id or "").strip()
    if not uid and not gid:
        return []
    with SessionLocal() as db:
        conds = []
        if uid:
            conds.append(ExportRecord.user_id == uid)
        if gid:
            conds.append(ExportRecord.user_id == gid)
        rows = (
            db.query(ExportRecord)
            .filter(or_(*conds), ExportRecord.hidden_in_album.is_(False))
            .order_by(ExportRecord.created_at.desc())
            .limit(200)
            .all()
        )
        return [_export_to_dict(r) for r in rows]


def list_user_completed_booth_sessions(
    user_id: str,
    google_id: str = "",
    limit: int = 30,
) -> List[Dict[str, Any]]:
    """Return ONLY this user's completed BoothSessions that have a final composite and are not hidden in Album."""
    uid = str(user_id or "").strip()
    gid = str(google_id or "").strip()
    if not uid and not gid:
        return []
    with SessionLocal() as db:
        conds = []
        if uid:
            conds.append(BoothSession.user_id == uid)
        if gid:
            conds.append(BoothSession.user_id == gid)
        rows = (
            db.query(BoothSession)
            .filter(
                or_(*conds),
                BoothSession.status == "completed",
                BoothSession.hidden_in_album.is_(False),
                or_(
                    BoothSession.cloudinary_image_url.isnot(None),
                    BoothSession.result_filename.isnot(None),
                    BoothSession.result_image_url.isnot(None),
                    BoothSession.drive_composite_file_id.isnot(None),
                    BoothSession.drive_file_id.isnot(None),
                ),
            )
            .order_by(BoothSession.completed_at.desc(), BoothSession.created_at.desc())
            .limit(max(1, min(100, int(limit))))
            .all()
        )
        return [_booth_session_to_dict(r) for r in rows]


def get_booth_session_by_export_id(export_id: str) -> Optional[Dict[str, Any]]:
    eid = (export_id or "").strip()
    if not eid:
        return None
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.export_id == eid).first()
        return _booth_session_to_dict(row) if row else None


def get_booth_sessions_by_tokens(tokens: List[str]) -> Dict[str, Dict[str, Any]]:
    """Batch-fetch BoothSessions by session_token in ONE query to eliminate N+1 polling overhead."""
    clean = list({str(t or "").strip() for t in tokens if str(t or "").strip()})
    if not clean:
        return {}
    with SessionLocal() as db:
        rows = db.query(BoothSession).filter(BoothSession.session_token.in_(clean)).all()
        return {r.session_token: _booth_session_to_dict(r) for r in rows}


def soft_hide_album_item(
    identifier: str,
    user_id: str,
    google_id: str = "",
) -> Dict[str, Any]:
    """
    Soft-delete an item from the user's Album (`hidden_in_album = True`) WITHOUT deleting
    local files, Google Drive `{session_code}_final.png`, or PrintJobs!
    Protects any pending `PR_...` / bundled print job from losing its source image.
    """
    ident = (identifier or "").strip()
    uid = str(user_id or "").strip()
    gid = str(google_id or "").strip()
    if not ident or (not uid and not gid):
        return {"found": False, "has_pending_print": False}
    owner_ids = {x for x in (uid, gid) if x}
    with SessionLocal() as db:
        found = False
        has_pending_print = False
        bs = (
            db.query(BoothSession)
            .filter(or_(BoothSession.session_token == ident, BoothSession.export_id == ident))
            .first()
        )
        if bs and str(bs.user_id or "") in owner_ids:
            bs.hidden_in_album = True
            bs.updated_at = datetime.now(timezone.utc)
            found = True
            pj = (
                db.query(PrintJob)
                .filter(PrintJob.session_token == bs.session_token, PrintJob.status == "pending")
                .first()
            )
            if pj is not None:
                has_pending_print = True
            if bs.export_id:
                exp_linked = db.query(ExportRecord).filter(ExportRecord.id == bs.export_id).first()
                if exp_linked and str(exp_linked.user_id or "") in owner_ids:
                    exp_linked.hidden_in_album = True

        exp = db.query(ExportRecord).filter(ExportRecord.id == ident).first()
        if exp and str(exp.user_id or "") in owner_ids:
            exp.hidden_in_album = True
            found = True

        if found:
            db.commit()
        return {"found": found, "has_pending_print": has_pending_print}


def delete_db_export(export_id: str, user_id: str, user_email: str = "", google_id: str = "") -> Optional[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    gid = str(google_id or "").strip()
    with SessionLocal() as db:
        row = db.query(ExportRecord).filter(ExportRecord.id == export_id).first()
        if not row:
            return None
        rec_uid = str(row.user_id or "")
        if not ((uid and rec_uid == uid) or (gid and rec_uid == gid)):
            return None
        snap = _export_to_dict(row)
        db.delete(row)
        db.commit()
        return snap


# ---------- Mall Photobooth Session State Machine (`sessions`) ----------

def _iso_utc(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat(timespec="seconds")


def _booth_session_to_dict(s: BoothSession) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    is_expired = False
    if s.expires_at:
        exp = s.expires_at if s.expires_at.tzinfo else s.expires_at.replace(tzinfo=timezone.utc)
        is_expired = now > exp
    try:
        orig_files = json.loads(getattr(s, "drive_original_files_json", None) or "[]")
        if not isinstance(orig_files, list):
            orig_files = []
    except Exception:
        orig_files = []
    sess_code = f"PB_{(s.session_token or '')[:6].upper()}" if s.session_token else "PB_SESSION"
    return {
        "id": s.id,
        "session_token": s.session_token,
        "session_code": sess_code,
        "status": s.status,
        "user_id": s.user_id or "",
        "customer_name": getattr(s, "customer_name", None) or "",
        "customer_class": getattr(s, "customer_class", None) or "",
        "package_id": s.package_id or "",
        "shoot_price": max(0, int(getattr(s, "shoot_price", 0) or 0)),
        "print_package_id": getattr(s, "print_package_id", None) or "",
        "print_price": max(0, int(getattr(s, "print_price", 0) or 0)),
        "print_paid": bool(getattr(s, "print_paid", False)),
        "drive_folder_id": getattr(s, "drive_folder_id", None) or "",
        "drive_folder_url": getattr(s, "drive_folder_url", None) or "",
        "drive_file_id": getattr(s, "drive_file_id", None) or getattr(s, "drive_composite_file_id", None) or "",
        "drive_upload_status": getattr(s, "drive_upload_status", None) or (
            "uploaded" if (getattr(s, "drive_composite_file_id", None) or getattr(s, "drive_file_id", None)) else "pending"
        ),
        "drive_composite_file_id": getattr(s, "drive_composite_file_id", None) or "",
        "drive_composite_filename": getattr(s, "drive_composite_filename", None) or f"{sess_code}_final.png",
        "drive_video_file_id": getattr(s, "drive_video_file_id", None) or "",
        "video_drive_file_id": getattr(s, "drive_video_file_id", None) or "",
        "drive_video_filename": getattr(s, "drive_video_filename", None) or f"{sess_code}_video.mp4",
        "drive_original_files": orig_files,
        "frame_id": s.frame_id or "",
        "filter_preset": s.filter_preset or "original",
        "photo_folder_id": s.photo_folder_id or "",
        "order_code": s.order_code or "",
        "export_id": s.export_id or "",
        "result_image_url": s.result_image_url or "",
        "result_filename": s.result_filename or "",
        "cloudinary_image_url": getattr(s, "cloudinary_image_url", None) or "",
        "cloudinary_image_public_id": getattr(s, "cloudinary_image_public_id", None) or "",
        "cloudinary_video_url": getattr(s, "cloudinary_video_url", None) or "",
        "cloudinary_video_public_id": getattr(s, "cloudinary_video_public_id", None) or "",
        "raw_image_urls": _parse_raw_image_urls(getattr(s, "raw_image_urls", None)),
        "raw_upload_status": (getattr(s, "raw_upload_status", None) or "done").strip().lower(),
        "raw_total_count": max(0, int(getattr(s, "raw_total_count", 0) or 0)),
        "cloudinary_cleaned_at": _iso_utc(getattr(s, "cloudinary_cleaned_at", None)),
        "process_video_url": s.process_video_url or "",
        "process_video_filename": s.process_video_filename or "",
        "video_status": getattr(s, "video_status", None) or ("ready" if (s.process_video_url or getattr(s, "drive_video_file_id", None)) else "processing"),
        "format_type": s.format_type or "sheet_4x6",
        "result_width": int(s.result_width or 1200),
        "result_height": int(s.result_height or 1800),
        "footer_text": s.footer_text or "",
        "hidden_in_album": bool(getattr(s, "hidden_in_album", False)),
        "created_at": _iso_utc(s.created_at),
        "updated_at": _iso_utc(s.updated_at),
        "paid_at": _iso_utc(s.paid_at),
        "capture_ended_at": _iso_utc(s.capture_ended_at),
        "completed_at": _iso_utc(s.completed_at),
        "expires_at": _iso_utc(s.expires_at),
        "is_expired": is_expired,
    }


def create_booth_session(user_id: Optional[str] = None) -> Dict[str, Any]:
    import secrets as _secrets
    with SessionLocal() as db:
        token = ""
        for _ in range(20):
            cand = _secrets.token_hex(12)  # 24 cryptographically unique hex chars (96-bit)
            if not db.query(BoothSession).filter(BoothSession.session_token == cand).first():
                token = cand
                break
        if not token:
            token = uuid.uuid4().hex
        folder_id = f"Booth_{token}"
        row = BoothSession(
            id=f"bs_{uuid.uuid4().hex[:16]}",
            session_token=token,
            status="created",
            user_id=(user_id or "").strip() or None,
            photo_folder_id=folder_id,
            filter_preset="original",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def get_booth_session(session_token: str) -> Optional[Dict[str, Any]]:
    tok = (session_token or "").strip()
    if not tok:
        return None
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == tok).first()
        return _booth_session_to_dict(row) if row else None


def get_booth_session_by_folder(folder_id: str) -> Optional[Dict[str, Any]]:
    fid = (folder_id or "").strip()
    if not fid:
        return None
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.photo_folder_id == fid).first()
        return _booth_session_to_dict(row) if row else None


def get_booth_session_by_order_code(order_code: str) -> Optional[Dict[str, Any]]:
    code = (order_code or "").strip().upper()
    if not code:
        return None
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.order_code == code).first()
        return _booth_session_to_dict(row) if row else None


def list_booth_sessions(limit: int = 30) -> List[Dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.query(BoothSession).order_by(BoothSession.created_at.desc()).limit(limit).all()
        return [_booth_session_to_dict(r) for r in rows]


def update_booth_session_package(
    session_token: str,
    package_id: str,
    order_code: str = "",
    auto_paid: bool = False,
    user_id: Optional[str] = None,
    print_package_id: Optional[str] = None,
    customer_name: Optional[str] = None,
    customer_class: Optional[str] = None,
    shoot_price: Optional[int] = None,
    print_price: Optional[int] = None,
    print_paid: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        row.package_id = package_id
        if customer_name is not None:
            row.customer_name = customer_name.strip()[:160] or row.customer_name
        if customer_class is not None:
            row.customer_class = customer_class.strip()[:80] or row.customer_class
        if shoot_price is not None:
            row.shoot_price = max(0, int(shoot_price))
        if print_package_id is not None:
            row.print_package_id = (print_package_id or "").strip() or None
        if print_price is not None:
            row.print_price = max(0, int(print_price))
        if print_paid is not None:
            row.print_paid = bool(print_paid)
        if user_id and not row.user_id:
            row.user_id = user_id
        if order_code:
            row.order_code = order_code.strip().upper()
        if auto_paid:
            row.status = "paid"
            row.paid_at = datetime.now(timezone.utc)
            if row.print_package_id:
                row.print_paid = True
        elif row.status in ("created", "package_selected"):
            row.status = "package_selected"
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def confirm_booth_session_payment(session_token: str, order_code: str = "") -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        if order_code:
            row.order_code = order_code.strip().upper()
        if row.status in ("created", "package_selected"):
            row.status = "paid"
        if not row.paid_at:
            row.paid_at = datetime.now(timezone.utc)
        if row.print_package_id:
            row.print_paid = True
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def set_booth_session_drive(
    session_token: str,
    drive_folder_id: Optional[str] = None,
    drive_folder_url: Optional[str] = None,
    drive_composite_file_id: Optional[str] = None,
    drive_composite_filename: Optional[str] = None,
    drive_video_file_id: Optional[str] = None,
    drive_video_filename: Optional[str] = None,
    append_original_files: Optional[List[Dict[str, str]]] = None,
    drive_upload_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        sess_code = f"PB_{(row.session_token or '')[:6].upper()}"
        if drive_folder_id:
            row.drive_folder_id = drive_folder_id.strip()
        if drive_folder_url:
            row.drive_folder_url = drive_folder_url.strip()
        if drive_upload_status in ("pending", "uploaded", "failed"):
            row.drive_upload_status = drive_upload_status
        if drive_composite_file_id:
            clean_comp_id = drive_composite_file_id.strip()
            comp_fname = (drive_composite_filename or "").strip() or f"{sess_code}_final.png"
            row.drive_file_id = clean_comp_id
            row.drive_composite_file_id = clean_comp_id
            row.drive_composite_filename = comp_fname
            if not drive_upload_status:
                row.drive_upload_status = "uploaded"
            # Automatically backfill drive_file_id, drive_file_name & status onto all linked PrintJobs
            linked_jobs = db.query(PrintJob).filter(PrintJob.session_token == session_token).all()
            for pj in linked_jobs:
                pj.drive_file_id = clean_comp_id
                pj.drive_file_name = comp_fname
                pj.drive_upload_status = row.drive_upload_status
        elif drive_upload_status in ("pending", "uploaded", "failed"):
            linked_jobs = db.query(PrintJob).filter(PrintJob.session_token == session_token).all()
            for pj in linked_jobs:
                pj.drive_upload_status = drive_upload_status
        if drive_video_file_id:
            row.drive_video_file_id = drive_video_file_id.strip()
            row.drive_video_filename = (drive_video_filename or "").strip() or f"{sess_code}_video.mp4"
            row.video_status = "ready"
        if append_original_files:
            try:
                existing = json.loads(row.drive_original_files_json or "[]")
                if not isinstance(existing, list):
                    existing = []
            except Exception:
                existing = []
            seen_ids = {str(x.get("file_id") or "") for x in existing if isinstance(x, dict)}
            for item in append_original_files:
                fid = str((item or {}).get("file_id") or "")
                if fid and fid not in seen_ids:
                    existing.append(item)
                    seen_ids.add(fid)
            row.drive_original_files_json = json.dumps(existing, ensure_ascii=False)
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def set_booth_session_cloudinary(
    session_token: str,
    *,
    cloudinary_image_url: Optional[str] = None,
    cloudinary_image_public_id: Optional[str] = None,
    cloudinary_video_url: Optional[str] = None,
    cloudinary_video_public_id: Optional[str] = None,
    raw_image_urls: Optional[List[Dict[str, Any]]] = None,
    raw_upload_status: Optional[str] = None,
    raw_total_count: Optional[int] = None,
    video_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Persist Cloudinary secure URLs, public_ids, raw_image_urls & raw_upload_status directly to PostgreSQL."""
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        if cloudinary_image_url:
            row.cloudinary_image_url = cloudinary_image_url.strip()
            row.result_image_url = cloudinary_image_url.strip()
        if cloudinary_image_public_id:
            row.cloudinary_image_public_id = cloudinary_image_public_id.strip()
        if cloudinary_video_url:
            row.cloudinary_video_url = cloudinary_video_url.strip()
            row.process_video_url = cloudinary_video_url.strip()
            row.video_status = "ready"
        if cloudinary_video_public_id:
            row.cloudinary_video_public_id = cloudinary_video_public_id.strip()
        if raw_image_urls is not None:
            row.raw_image_urls = json.dumps(raw_image_urls, ensure_ascii=False)
        if raw_upload_status in ("uploading", "done"):
            row.raw_upload_status = raw_upload_status
        if raw_total_count is not None:
            row.raw_total_count = max(0, int(raw_total_count))
        if video_status in ("processing", "uploading", "ready", "done", "failed", "no_video"):
            row.video_status = video_status
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def list_expired_cloudinary_sessions(limit: int = 30) -> List[Dict[str, Any]]:
    """Return expired BoothSessions (> expires_at) that still hold Cloudinary assets (composite, video, or raw)."""
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        rows = (
            db.query(BoothSession)
            .filter(
                BoothSession.expires_at.isnot(None),
                BoothSession.expires_at < now,
                BoothSession.cloudinary_cleaned_at.is_(None),
                or_(
                    BoothSession.cloudinary_image_public_id.isnot(None),
                    BoothSession.cloudinary_video_public_id.isnot(None),
                    BoothSession.raw_image_urls.isnot(None),
                ),
            )
            .order_by(BoothSession.expires_at.asc())
            .limit(max(1, min(100, int(limit))))
            .all()
        )
        return [_booth_session_to_dict(r) for r in rows]


def mark_booth_session_cloudinary_cleaned(session_token: str) -> bool:
    """Mark an expired session's Cloudinary assets (composite, video, raw photos) as destroyed."""
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return False
        now = datetime.now(timezone.utc)
        row.cloudinary_cleaned_at = now
        row.cloudinary_image_url = None
        row.cloudinary_image_public_id = None
        row.cloudinary_video_url = None
        row.cloudinary_video_public_id = None
        row.raw_image_urls = None
        if row.export_id:
            exp = db.query(ExportRecord).filter(ExportRecord.id == row.export_id).first()
            if exp:
                exp.raw_image_urls = None
        row.updated_at = now
        db.commit()
        return True


def update_booth_session_media(
    session_token: str,
    *,
    result_image_url: Optional[str] = None,
    process_video_url: Optional[str] = None,
    process_video_filename: Optional[str] = None,
    video_status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update BoothSession composite/video URLs & video_status after capture upload or background FFmpeg/Cloudinary."""
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        if result_image_url:
            row.result_image_url = result_image_url
        if process_video_url:
            row.process_video_url = process_video_url
        if process_video_filename:
            row.process_video_filename = process_video_filename
        if video_status in ("processing", "uploading", "ready", "done", "failed", "no_video"):
            row.video_status = video_status
        elif process_video_url or process_video_filename:
            row.video_status = "ready"
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def update_db_export_media(
    export_id: str,
    *,
    image_url: Optional[str] = None,
    cloudinary_public_id: Optional[str] = None,
    raw_image_urls: Optional[List[Dict[str, Any]]] = None,
    print_sheet_url: Optional[str] = None,
    gif_filename: Optional[str] = None,
    gif_url: Optional[str] = None,
    mp4_filename: Optional[str] = None,
    mp4_url: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update ExportRecord after background FFmpeg/GIF/Cloudinary upload completes."""
    with SessionLocal() as db:
        row = db.query(ExportRecord).filter(ExportRecord.id == export_id).first()
        if not row:
            return None
        if image_url:
            row.image_url = image_url
        if cloudinary_public_id:
            row.cloudinary_public_id = cloudinary_public_id
        if raw_image_urls is not None:
            row.raw_image_urls = json.dumps(raw_image_urls, ensure_ascii=False)
        if print_sheet_url:
            row.print_sheet_url = print_sheet_url
        if gif_filename:
            row.gif_filename = gif_filename
        if gif_url:
            row.gif_url = gif_url
        if mp4_filename:
            row.mp4_filename = mp4_filename
        if mp4_url:
            row.mp4_url = mp4_url
        db.commit()
        db.refresh(row)
        return _export_to_dict(row)


def mark_booth_session_capturing(session_token: str, folder_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        if row.status in ("capture_ended", "completed"):
            return _booth_session_to_dict(row)
        row.status = "capturing"
        if folder_id:
            row.photo_folder_id = folder_id
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def finish_booth_session_capture(session_token: str) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        if row.status != "completed":
            row.status = "capture_ended"
        if not row.capture_ended_at:
            row.capture_ended_at = datetime.now(timezone.utc)
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


def complete_booth_session(
    session_token: str,
    frame_id: str,
    filter_preset: str,
    export_id: str,
    result_image_url: str,
    result_filename: str,
    process_video_url: str = "",
    process_video_filename: str = "",
    format_type: str = "sheet_4x6",
    result_width: int = 1200,
    result_height: int = 1800,
    footer_text: str = "",
    expires_hours: int = 24,
) -> Optional[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if not row:
            return None
        row.status = "completed"
        row.frame_id = frame_id
        row.filter_preset = filter_preset or "original"
        row.export_id = export_id
        row.result_image_url = result_image_url
        row.result_filename = result_filename
        row.process_video_url = process_video_url or None
        row.process_video_filename = process_video_filename or None
        row.format_type = format_type or "sheet_4x6"
        row.result_width = int(result_width or 1200)
        row.result_height = int(result_height or 1800)
        row.footer_text = (footer_text or "")[:200] or None
        if not row.capture_ended_at:
            row.capture_ended_at = now
        row.completed_at = now
        row.expires_at = now + timedelta(hours=max(1, int(expires_hours)))
        row.updated_at = now
        db.commit()
        db.refresh(row)
        return _booth_session_to_dict(row)


# ---------- Batch Print Queue (`print_jobs`) ----------

READY_PRINT_PAYMENT_STATUSES = ("paid", "free_mode")


def _allocate_next_print_code(db) -> str:
    existing_codes = [r[0] for r in db.query(PrintJob.print_code).all() if r[0]]
    max_num = 0
    for code in existing_codes:
        m = re.match(r"^P(\d+)$", code.strip().upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"P{max_num + 1:02d}"


def _print_job_to_dict(j: PrintJob) -> Dict[str, Any]:
    pay_st = (getattr(j, "payment_status", None) or "paid").strip().lower()
    return {
        "id": j.id,
        "print_code": j.print_code,
        "session_token": j.session_token,
        "print_package_id": getattr(j, "print_package_id", None) or "",
        "price": max(0, int(getattr(j, "price", 0) or 0)),
        "order_code": getattr(j, "order_code", None) or "",
        "image_url": j.image_url,
        "filename": j.filename or "",
        "drive_file_id": getattr(j, "drive_file_id", None) or "",
        "drive_file_name": getattr(j, "drive_file_name", None) or f"PB_{(j.session_token or '')[:6].upper()}_final.png",
        "drive_upload_status": getattr(j, "drive_upload_status", None) or (
            "uploaded" if getattr(j, "drive_file_id", None) else "pending"
        ),
        "payment_tx_id": getattr(j, "payment_tx_id", None) or "",
        "format_type": j.format_type or "sheet_4x6",
        "copies": max(1, min(20, int(j.copies or 1))),
        "payment_status": pay_st,
        "status": j.status,
        "created_at": _iso_utc(j.created_at),
        "printed_at": _iso_utc(j.printed_at),
    }


def get_pending_print_job_for_session(session_token: str, ready_only: bool = True) -> Optional[Dict[str, Any]]:
    tok = (session_token or "").strip()
    if not tok:
        return None
    with SessionLocal() as db:
        q = db.query(PrintJob).filter(PrintJob.session_token == tok, PrintJob.status == "pending")
        if ready_only:
            q = q.filter(PrintJob.payment_status.in_(READY_PRINT_PAYMENT_STATUSES))
        row = q.order_by(PrintJob.created_at.desc()).first()
        return _print_job_to_dict(row) if row else None


def get_latest_print_job_for_session(session_token: str) -> Optional[Dict[str, Any]]:
    tok = (session_token or "").strip()
    if not tok:
        return None
    with SessionLocal() as db:
        row = (
            db.query(PrintJob)
            .filter(PrintJob.session_token == tok)
            .order_by(PrintJob.created_at.desc())
            .first()
        )
        return _print_job_to_dict(row) if row else None


def get_print_job_by_order_code(order_code: str) -> Optional[Dict[str, Any]]:
    code = (order_code or "").strip().upper()
    if not code:
        return None
    with SessionLocal() as db:
        row = db.query(PrintJob).filter(PrintJob.order_code == code).first()
        return _print_job_to_dict(row) if row else None


def create_print_job(
    session_token: str,
    image_url: str,
    filename: str = "",
    format_type: str = "sheet_4x6",
    copies: int = 1,
    print_package_id: Optional[str] = None,
    price: int = 0,
    order_code: str = "",
    payment_status: str = "paid",
    drive_file_id: Optional[str] = None,
    drive_file_url: Optional[str] = None,
) -> Dict[str, Any]:
    clamped_copies = max(1, min(20, int(copies or 1)))
    fmt = "strip_2x6" if (format_type or "").strip().lower() == "strip_2x6" else "sheet_4x6"
    pay_st = (payment_status or "paid").strip().lower()
    if pay_st not in ("awaiting_payment", "paid", "free_mode"):
        pay_st = "paid"
    with SessionLocal() as db:
        if pay_st in READY_PRINT_PAYMENT_STATUSES:
            code = _allocate_next_print_code(db)
        else:
            # Temporary code while awaiting VietQR / cash payment; real #Pxx issued upon payment!
            code = f"W{uuid.uuid4().hex[:6].upper()}"

        resolved_drive_id = (drive_file_id or "").strip()
        resolved_drive_name = f"PB_{(session_token or '')[:6].upper()}_final.png"
        resolved_drive_status = "pending"
        bs_row = db.query(BoothSession).filter(BoothSession.session_token == session_token).first()
        if bs_row:
            if not resolved_drive_id and (getattr(bs_row, "drive_composite_file_id", None) or getattr(bs_row, "drive_file_id", None)):
                resolved_drive_id = (bs_row.drive_composite_file_id or bs_row.drive_file_id or "").strip()
            if getattr(bs_row, "drive_composite_filename", None):
                resolved_drive_name = bs_row.drive_composite_filename.strip()
            resolved_drive_status = getattr(bs_row, "drive_upload_status", None) or ("uploaded" if resolved_drive_id else "pending")
        elif resolved_drive_id:
            resolved_drive_status = "uploaded"

        clean_ord = (order_code or "").strip().upper() or None
        # Idempotency guard: if a non-cancelled PrintJob already exists for this exact order_code, reuse it!
        if clean_ord:
            existing_pj = (
                db.query(PrintJob)
                .filter(PrintJob.order_code == clean_ord, PrintJob.status != "cancelled")
                .first()
            )
            if existing_pj:
                return _print_job_to_dict(existing_pj)

        row = PrintJob(
            id=f"pj_{uuid.uuid4().hex[:12]}",
            print_code=code,
            session_token=session_token,
            print_package_id=(print_package_id or "").strip() or None,
            price=max(0, int(price or 0)),
            order_code=clean_ord,
            image_url=image_url,
            filename=filename or None,
            drive_file_id=resolved_drive_id or None,
            drive_file_name=resolved_drive_name,
            drive_file_url=None,
            drive_upload_status=resolved_drive_status,
            format_type=fmt,
            copies=clamped_copies,
            payment_status=pay_st,
            status="pending",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _print_job_to_dict(row)


def confirm_print_job_payment(job_id: str, payment_tx_id: str = "") -> Optional[Dict[str, Any]]:
    """
    Idempotently transition an `awaiting_payment` print job to `paid`, allocate sequential `#Pxx`,
    record `payment_tx_id`, and mark `BoothSession.print_paid = True`.
    """
    jid = (job_id or "").strip()
    if not jid:
        return None
    clean_tx = (payment_tx_id or "").strip()[:128]
    with SessionLocal() as db:
        row = db.query(PrintJob).filter(PrintJob.id == jid).first()
        if not row:
            return None
        if row.payment_status != "paid":
            row.payment_status = "paid"
            if clean_tx and not row.payment_tx_id:
                row.payment_tx_id = clean_tx
            if not re.match(r"^P\d+$", (row.print_code or "").strip().upper()):
                row.print_code = _allocate_next_print_code(db)
            if row.status == "cancelled":
                row.status = "pending"
            # Sync session print_paid & print_price if not already counted
            bs = db.query(BoothSession).filter(BoothSession.session_token == row.session_token).first()
            if bs:
                bs.print_paid = True
                if not bs.print_package_id and row.print_package_id:
                    bs.print_package_id = row.print_package_id
                if int(bs.print_price or 0) == 0 and int(row.price or 0) > 0:
                    bs.print_price = int(row.price or 0)
                bs.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(row)
        return _print_job_to_dict(row)


def count_pending_print_jobs() -> int:
    """Count ONLY paid/free_mode print jobs ready in Admin's active Print Queue."""
    with SessionLocal() as db:
        return int(
            db.query(PrintJob)
            .filter(
                PrintJob.status == "pending",
                PrintJob.payment_status.in_(READY_PRINT_PAYMENT_STATUSES),
            )
            .count()
        )


def count_awaiting_payment_print_jobs() -> int:
    with SessionLocal() as db:
        return int(
            db.query(PrintJob)
            .filter(
                PrintJob.status == "pending",
                PrintJob.payment_status == "awaiting_payment",
            )
            .count()
        )


def list_print_jobs(
    status_filter: str = "pending",
    payment_filter: str = "ready",
    limit: int = 100,
) -> List[Dict[str, Any]]:
    st = (status_filter or "pending").strip().lower()
    pf = (payment_filter or "ready").strip().lower()
    with SessionLocal() as db:
        q = db.query(PrintJob)
        if st in ("pending", "printed", "cancelled"):
            q = q.filter(PrintJob.status == st)
        if pf == "ready":
            q = q.filter(PrintJob.payment_status.in_(READY_PRINT_PAYMENT_STATUSES))
        elif pf in ("awaiting_payment", "paid", "free_mode"):
            q = q.filter(PrintJob.payment_status == pf)
        rows = q.order_by(PrintJob.created_at.desc()).limit(limit).all()
        return [_print_job_to_dict(r) for r in rows]


def get_print_job(job_id: str) -> Optional[Dict[str, Any]]:
    with SessionLocal() as db:
        row = db.query(PrintJob).filter(PrintJob.id == job_id).first()
        return _print_job_to_dict(row) if row else None


def get_print_jobs_by_ids(job_ids: List[str]) -> List[Dict[str, Any]]:
    clean_ids = [str(i).strip() for i in (job_ids or []) if str(i).strip()]
    with SessionLocal() as db:
        if clean_ids:
            rows = (
                db.query(PrintJob)
                .filter(
                    PrintJob.id.in_(clean_ids),
                    PrintJob.payment_status.in_(READY_PRINT_PAYMENT_STATUSES),
                )
                .order_by(PrintJob.created_at.asc())
                .all()
            )
        else:
            rows = (
                db.query(PrintJob)
                .filter(
                    PrintJob.status == "pending",
                    PrintJob.payment_status.in_(READY_PRINT_PAYMENT_STATUSES),
                )
                .order_by(PrintJob.created_at.asc())
                .all()
            )
        return [_print_job_to_dict(r) for r in rows]


def mark_print_jobs_status(job_ids: List[str], new_status: str) -> int:
    """
    Multi-admin safe status transition for PrintJobs:
    - `printed`: only transitions `pending` rows (preserves original `printed_at` if already printed).
    - `cancelled`: NEVER overwrites an already `printed` row.
    """
    st = (new_status or "").strip().lower()
    if st not in ("pending", "printed", "cancelled"):
        return 0
    clean_ids = [str(i).strip() for i in (job_ids or []) if str(i).strip()]
    if not clean_ids:
        return 0
    now = datetime.now(timezone.utc)
    changed = 0
    with SessionLocal() as db:
        rows = db.query(PrintJob).filter(PrintJob.id.in_(clean_ids)).all()
        for r in rows:
            if st == "printed":
                if r.status == "printed":
                    continue
                if r.status == "cancelled":
                    continue
                r.status = "printed"
                if not r.printed_at:
                    r.printed_at = now
                changed += 1
            elif st == "cancelled":
                if r.status in ("printed", "cancelled"):
                    continue
                r.status = "cancelled"
                changed += 1
            else:
                if r.status != st:
                    r.status = st
                    changed += 1
        db.commit()
        return changed


def get_revenue_stats() -> Dict[str, Any]:
    """Separate revenue stats: Shoot Packages vs Print Packages."""
    with SessionLocal() as db:
        paid_sessions = (
            db.query(BoothSession)
            .filter(BoothSession.paid_at.isnot(None))
            .all()
        )
        shoot_rev = sum(max(0, int(s.shoot_price or 0)) for s in paid_sessions)
        upfront_print_rev = sum(
            max(0, int(s.print_price or 0)) for s in paid_sessions if bool(s.print_paid)
        )
        upfront_print_tokens = {
            s.session_token for s in paid_sessions if bool(s.print_paid) and int(s.print_price or 0) > 0
        }

        # Add standalone pay-to-print orders from /d/{token} not already counted in session upfront print_price
        paid_print_jobs = (
            db.query(PrintJob)
            .filter(PrintJob.payment_status == "paid", PrintJob.status != "cancelled")
            .all()
        )
        post_print_rev = 0
        for pj in paid_print_jobs:
            if pj.session_token not in upfront_print_tokens:
                post_print_rev += max(0, int(pj.price or 0))

        print_rev = upfront_print_rev + post_print_rev
        paid_frame_orders = (
            db.query(Order)
            .filter(Order.status == "paid", Order.order_code.like("FR%"))
            .all()
        )
        frame_rev = sum(max(0, int(o.amount or 0)) for o in paid_frame_orders)
        return {
            "shoot_revenue": shoot_rev,
            "print_revenue": print_rev,
            "frame_revenue": frame_rev,
            "total_revenue": shoot_rev + print_rev + frame_rev,
            "paid_sessions_count": len(paid_sessions),
            "paid_frames_count": len(paid_frame_orders),
            "paid_prints_count": len(upfront_print_tokens) + sum(
                1 for pj in paid_print_jobs if pj.session_token not in upfront_print_tokens and int(pj.price or 0) > 0
            ),
        }
