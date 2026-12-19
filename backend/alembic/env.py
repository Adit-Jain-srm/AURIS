from __future__ import annotations

import sqlite3
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine

from alembic import context
from app import models  # noqa: F401  (registers tables on Base.metadata)
from app.config import get_settings
from app.db import Base, is_legacy_0008_compatible_sqlite_schema, make_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
database_url = config.attributes.get("database_url", get_settings().database_url)
is_sqlite = database_url.startswith("sqlite")


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Only manage tables defined in app/models.py.

    LangGraph's PostgresSaver creates its own checkpoint tables in the same database.
    They exist in the database but not in our metadata, so without this filter autogenerate
    would write a migration that DROPS them (and with them every saved workflow run).
    """
    return not (type_ == "table" and reflected and name not in target_metadata.tables)


if is_sqlite:
    # Make sure the folder for a file-based SQLite database exists.
    db_path = database_url.split("///", 1)[-1]
    if db_path and db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=is_sqlite,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def _install_sqlite_migration_transaction_events(engine: Engine) -> None:
    """Use explicit SQLite transaction control on the migration-only engine.

    The application engine keeps its existing connection behavior. SQLite's
    legacy sqlite3 transaction mode does not begin a physical transaction for
    DDL, so Alembic's logical transaction alone cannot make batch rebuilds
    atomic.
    """

    @event.listens_for(engine, "connect")
    def _disable_driver_managed_transactions(
        dbapi_connection: sqlite3.Connection, _connection_record: object
    ) -> None:
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin_immediate(connection: Connection) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def _run_sqlite_migrations(engine: Engine) -> None:
    """Run online SQLite migrations atomically with foreign keys checked."""

    _install_sqlite_migration_transaction_events(engine)
    with engine.connect() as connection:
        dbapi_connection = connection.connection.driver_connection
        migration_error: BaseException | None = None
        try:
            current_setting = dbapi_connection.execute("PRAGMA foreign_keys").fetchone()
            if current_setting is None or current_setting[0] != 1:
                raise RuntimeError("SQLite foreign-key enforcement was not enabled at connect")

            # This is a connection-local pragma and must be changed before
            # Alembic/SQLAlchemy starts the migration transaction.
            dbapi_connection.execute("PRAGMA foreign_keys=OFF")
            disabled_setting = dbapi_connection.execute("PRAGMA foreign_keys").fetchone()
            if disabled_setting is None or disabled_setting[0] != 0:
                raise RuntimeError("Could not disable SQLite foreign keys for migration")

            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
                include_object=include_object,
                transactional_ddl=True,
            )
            with context.begin_transaction():
                if not connection.in_transaction() or not dbapi_connection.in_transaction:
                    raise RuntimeError("SQLite migration transaction did not physically begin")
                baseline_revision = config.attributes.get("baseline_revision")
                if baseline_revision is not None:
                    if baseline_revision != "0008":
                        raise RuntimeError(
                            f"Unsupported SQLite compatibility baseline: {baseline_revision}"
                        )
                    migration_context = context.get_context()
                    if not migration_context.get_current_heads():
                        if not is_legacy_0008_compatible_sqlite_schema(connection):
                            raise RuntimeError(
                                "Refusing to stamp an unversioned SQLite database: its schema "
                                "does not match the known legacy evaluation schema."
                            )
                        migration_context.stamp(context.script, baseline_revision)
                context.run_migrations()

                violations = dbapi_connection.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise RuntimeError(
                        f"SQLite foreign-key violations after migration: {violations}"
                    )
        except BaseException as exc:
            migration_error = exc
            raise
        finally:
            try:
                # Alembic's transaction context should already have committed or
                # rolled back. This is a final safeguard for an interrupted path.
                if connection.in_transaction():
                    connection.rollback()
                elif dbapi_connection.in_transaction:
                    dbapi_connection.rollback()

                # Do not issue SQL through SQLAlchemy between transaction exit
                # and this pragma: that would start another BEGIN IMMEDIATE.
                dbapi_connection.execute("PRAGMA foreign_keys=ON")
                restored_setting = dbapi_connection.execute("PRAGMA foreign_keys").fetchone()
                if restored_setting is None or restored_setting[0] != 1:
                    raise RuntimeError("SQLite foreign-key enforcement was not restored")

                post_transaction_violations = dbapi_connection.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()
                if post_transaction_violations:
                    raise RuntimeError(
                        "SQLite foreign-key violations after transaction cleanup: "
                        f"{post_transaction_violations}"
                    )
            except BaseException as cleanup_error:
                if migration_error is not None:
                    migration_error.add_note(f"SQLite migration cleanup failed: {cleanup_error}")
                else:
                    raise


def run_migrations_online() -> None:
    engine = make_engine(database_url)
    try:
        if is_sqlite:
            _run_sqlite_migrations(engine)
        else:
            with engine.connect() as connection:
                context.configure(
                    connection=connection,
                    target_metadata=target_metadata,
                    render_as_batch=False,
                    compare_type=True,
                    include_object=include_object,
                )
                with context.begin_transaction():
                    context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
