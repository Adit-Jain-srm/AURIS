"""Database engine and session factory."""

from __future__ import annotations

from pathlib import Path
from threading import RLock
from typing import Any

from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from alembic import command


class Base(DeclarativeBase):
    pass


_migration_lock = RLock()


def upgrade_database(url: str) -> None:
    """Upgrade the application database to the latest Alembic revision."""
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["database_url"] = url
    # Database-level transaction safeguards handle cross-process startup; serialize
    # concurrent app lifespans in this process as well.
    with _migration_lock:
        if url.startswith("postgresql"):
            lock_engine = make_engine(url)
            try:
                with lock_engine.connect() as connection:
                    connection.execute(text("SELECT pg_advisory_lock(1413569618, 9)"))
                    try:
                        command.upgrade(config, "head")
                    finally:
                        connection.execute(text("SELECT pg_advisory_unlock(1413569618, 9)"))
            finally:
                lock_engine.dispose()
        else:
            # SQLite's Alembic env acquires BEGIN IMMEDIATE before running migrations,
            # serializing separate processes while retaining its rollback/FK safeguards.
            command.upgrade(config, "head")


def make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
