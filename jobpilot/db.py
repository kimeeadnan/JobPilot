"""Database tables and connections, shared by the tracker and the accounts.

SQLite on your own computer, Postgres online (DATABASE_URL). SQLAlchemy Core writes the SQL,
so both use the same code.
"""

from __future__ import annotations

import threading
from pathlib import Path

from sqlalchemy import (
    CheckConstraint,
    Column,
    Engine,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import StaticPool

LOCAL_USER = 0  # owner of every row when the app runs without accounts

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    sqlite_autoincrement=True,  # never reuse the id of a deleted account
)

sessions = Table(
    "sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False, index=True),
    Column("expires_at", Integer, nullable=False),
)

applications = Table(
    "applications",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("company", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("score", Integer, CheckConstraint("score BETWEEN 0 AND 100"), nullable=False),
    Column("status", Text, nullable=False, server_default="saved"),
    Column("date_saved", Text, nullable=False),
    Column("date_applied", Text),
    Column("updated_at", Text, nullable=False),
    Column("missing_skills", Text, nullable=False, server_default="[]"),
    Column("notes", Text, nullable=False, server_default=""),
    Column("user_id", Integer, nullable=False, server_default=text("0"), index=True),
    sqlite_autoincrement=True,
)

_engines: dict[str, Engine] = {}
_lock = threading.Lock()


def _prepare(engine: Engine) -> Engine:
    metadata.create_all(engine)
    # Tracker files made before accounts existed have no owner column.
    if "user_id" not in {c["name"] for c in inspect(engine).get_columns("applications")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE applications ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0"))
    return engine


def memory_engine() -> Engine:
    """A new, empty database that disappears when disposed."""
    return _prepare(create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}))


def _shared(key: str, url: URL, **options) -> Engine:
    with _lock:
        if key not in _engines:
            _engines[key] = _prepare(create_engine(url, **options))
        return _engines[key]


def file_engine(path: str | Path) -> Engine:
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return _shared(str(path), URL.create("sqlite", database=str(path)))


def url_engine(database_url: str) -> Engine:
    """For DATABASE_URL, as given by hosts such as Neon: postgres://user:password@host/name"""
    url = make_url(database_url)
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+psycopg")
    if url.get_backend_name() != "postgresql":
        return _shared(database_url, url)
    return _shared(
        database_url,
        url,
        pool_size=3,
        max_overflow=2,
        pool_pre_ping=True,  # free databases drop idle connections; reconnect instead of failing
        connect_args={"connect_timeout": 15, "prepare_threshold": None},  # None: works behind pgbouncer
    )
