"""Database engine and session factory."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import RLock
from typing import Any

from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from alembic import command


class Base(DeclarativeBase):
    pass


_migration_lock = RLock()

# Both shipped evaluation archives use this complete, known pre-Alembic schema.
# It differs from a freshly migrated 0008 only in exceptions.candidate_ids having
# no DEFAULT '[]' (the archives predate migration 0002). Data is deliberately
# excluded so user/evaluation rows do not affect recognition.
_LEGACY_0008_COMPATIBLE_SCHEMA_SHA256 = (
    "4318cd585135a127435d8aa6b599ce319b2022c5e36df2f1a083980070a1d731"
)


def is_legacy_0008_compatible_sqlite_schema(connection: Connection) -> bool:
    """Recognize only the complete, reviewed schema shipped in scenario archives."""
    objects = [
        tuple(row)
        for row in connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            "ORDER BY type, name, tbl_name, sql"
        ).all()
    ]
    # PRAGMA table_list returns rows in SQLite's internal hash order, which differs between
    # SQLite builds. Sort them so the fingerprint is the same on every platform.
    tables = sorted(
        tuple(row)
        for row in connection.exec_driver_sql("PRAGMA table_list").all()
        if not str(row[1]).startswith("sqlite_")
    )
    signature = json.dumps(
        {"objects": objects, "tables": tables}, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(signature.encode()).hexdigest() == (_LEGACY_0008_COMPATIBLE_SCHEMA_SHA256)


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
            if url.startswith("sqlite"):
                inspection_engine = make_engine(url)
                try:
                    with inspection_engine.connect() as connection:
                        has_version_table = (
                            connection.exec_driver_sql(
                                "SELECT 1 FROM sqlite_master "
                                "WHERE type='table' AND name='alembic_version'"
                            ).first()
                            is not None
                        )
                        existing_tables = {
                            str(row[0])
                            for row in connection.exec_driver_sql(
                                "SELECT name FROM sqlite_master WHERE type='table' "
                                "AND name NOT LIKE 'sqlite_%'"
                            )
                        }
                        if (
                            not has_version_table
                            and existing_tables
                            and is_legacy_0008_compatible_sqlite_schema(connection)
                        ):
                            config.attributes["baseline_revision"] = "0008"
                        elif not has_version_table and existing_tables:
                            raise RuntimeError(
                                "Refusing to migrate an unversioned SQLite database with an "
                                "unknown schema; expected an empty database or the known "
                                "legacy evaluation schema compatible with revision 0008."
                            )
                finally:
                    inspection_engine.dispose()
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
