from __future__ import annotations

import gzip
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from alembic import command
from app import main as app_main
from app.config import Settings
from app.db import make_engine, upgrade_database
from app.main import create_app
from app.models import (
    ReviewAction,
    ReviewEvent,
    SignOff,
    SignOffStage,
    SignOffStatus,
)
from app.web import evaluation_app


def _migration_config(database_url: str) -> Config:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def _app_settings(database_url: str, tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        database_url=database_url,
        local_storage_dir=tmp_path / "storage",
        review_interrupts=False,
        _env_file=None,  # type: ignore[call-arg]
    )


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_application_startup_migrates_fresh_sqlite_database(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    settings = _app_settings(database_url, tmp_path)

    with TestClient(create_app(settings, ocr_engine=None)) as client:
        engine = client.app.state.services.engine
        inspector = inspect(engine)
        assert _revision(engine) == "0009"
        assert {
            "policy_evaluation_batches",
            "sign_offs",
            "report_sections",
            "change_propagations",
            "narrative_sections",
            "review_cases",
        } <= set(inspector.get_table_names())
        assert {"review_case_id", "case_revision", "actor_ref"} <= {
            column["name"] for column in inspector.get_columns("review_events")
        }

    engine = make_engine(database_url)
    try:
        upgrade_database(database_url)
        upgrade_database(database_url)
        assert _revision(engine) == "0009"
        assert "review_cases" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_bundled_legacy_database_migrates_for_shared_and_evaluation_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = Path(__file__).resolve().parents[1] / "app" / "scenarios" / "reviewer.sqlite.gz"
    legacy_bytes = gzip.decompress(archive.read_bytes())
    shared_url = f"sqlite:///{(tmp_path / 'shared-legacy.db').as_posix()}"
    Path(shared_url.removeprefix("sqlite:///")).write_bytes(legacy_bytes)
    settings = _app_settings(shared_url, tmp_path)

    with TestClient(create_app(settings, ocr_engine=None)) as client:
        services = client.app.state.services
        assert _revision(services.engine) == "0009"
        with services.session_factory() as session:
            assert session.query(ReviewEvent).count() == 8
            event = session.query(ReviewEvent).first()
            assert event is not None
            assert event.review_case_id is None
            assert event.case_revision is None
            assert event.actor_ref is None
            event_count = session.query(ReviewEvent).count()
            session.add(
                ReviewEvent(
                    id=uuid4(),
                    run_id=event.run_id,
                    actor="legacy-schema-check",
                    action=ReviewAction.COMMENT,
                    target_type="run",
                    target_id=str(event.run_id),
                    rationale="write after legacy migration",
                )
            )
            session.commit()
            assert session.query(ReviewEvent).count() == event_count + 1
        assert client.get("/api/health").status_code == 200

    # Exercise evaluation_app's actual exercise() path, which materializes the same
    # bundled snapshot and must migrate it before constructing its ORM engine.
    from app import exercises

    migrations: list[str] = []
    real_upgrade = exercises.upgrade_database

    def record_upgrade(url: str) -> None:
        real_upgrade(url)
        engine = make_engine(url)
        try:
            migrations.append(_revision(engine))
        finally:
            engine.dispose()

    monkeypatch.setattr(exercises, "upgrade_database", record_upgrade)
    evaluation_settings = _app_settings("sqlite:///:memory:", tmp_path)
    evaluation_settings.guest_access = True
    headers = {"X-Auris-Request": "1"}
    with TestClient(evaluation_app(settings=evaluation_settings), headers=headers) as client:
        guest = client.post("/api/session/guest", json={"role": "reviewer"})
        assert guest.status_code == 200, guest.text
        run = client.get("/api/runs").json()[0]
        events = client.get(f"/api/runs/{run['id']}/review/events")
        assert events.status_code == 200, events.text
        assert len(events.json()) >= 1
    assert migrations and set(migrations) == {"0009"}


def test_unknown_unversioned_sqlite_schema_is_rejected_unchanged(tmp_path: Path) -> None:
    database = tmp_path / "unknown.db"
    database_url = f"sqlite:///{database.as_posix()}"
    engine = make_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE teammate_data (id INTEGER PRIMARY KEY, value TEXT)"
            )
            connection.exec_driver_sql("INSERT INTO teammate_data VALUES (1, 'preserve me')")
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="unknown schema"):
        upgrade_database(database_url)

    engine = make_engine(database_url)
    try:
        with engine.connect() as connection:
            assert (
                connection.exec_driver_sql(
                    "SELECT value FROM teammate_data WHERE id=1"
                ).scalar_one()
                == "preserve me"
            )
            assert (
                connection.exec_driver_sql(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'"
                ).first()
                is None
            )
            assert set(inspect(connection).get_table_names()) == {"teammate_data"}
    finally:
        engine.dispose()


def test_application_startup_upgrades_0008_and_preserves_legacy_review_data(
    tmp_path: Path,
) -> None:
    database_url = f"sqlite:///{(tmp_path / 'existing.db').as_posix()}"
    config = _migration_config(database_url)
    command.upgrade(config, "0008")
    engine = make_engine(database_url)
    run_id, event_id = uuid4(), uuid4()
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO runs "
                    "(id, status, thread_id, document_ids, created_at, updated_at) "
                    "VALUES (:id, 'created', 'legacy-init-test', '[]', '2026-12-18', '2026-12-18')"
                ),
                {"id": run_id.hex},
            )
            connection.execute(
                text(
                    "INSERT INTO review_events "
                    "(id, run_id, exception_id, actor, action, target_type, target_id, "
                    "before, after, rationale, created_at) VALUES "
                    "(:id, :run_id, NULL, 'legacy-actor', 'comment', 'run', 'legacy', "
                    "NULL, NULL, 'pre-migration event', '2026-12-18 00:00:00')"
                ),
                {"id": event_id.hex, "run_id": run_id.hex},
            )
        assert _revision(engine) == "0008"
    finally:
        engine.dispose()

    settings = _app_settings(database_url, tmp_path)
    with TestClient(create_app(settings, ocr_engine=None)) as client:
        services = client.app.state.services
        assert _revision(services.engine) == "0009"
        with services.session_factory() as session:
            legacy = session.get(ReviewEvent, event_id)
            assert legacy is not None
            assert legacy.rationale == "pre-migration event"
            assert legacy.review_case_id is None
            assert legacy.case_revision is None
            assert legacy.actor_ref is None

            written_event = ReviewEvent(
                id=uuid4(),
                run_id=run_id,
                actor="legacy-writer",
                action=ReviewAction.COMMENT,
                target_type="run",
                target_id=str(run_id),
                rationale="post-upgrade legacy event",
            )
            session.add(written_event)
            session.flush()
            signoff = SignOff(
                id=uuid4(),
                run_id=run_id,
                stage=SignOffStage.MAKER,
                status=SignOffStatus.ACTIVE,
                actor="legacy-writer",
                rationale="post-upgrade signoff",
                content_hash="a" * 64,
                event_id=written_event.id,
            )
            session.add(signoff)
            session.commit()

            assert session.get(ReviewEvent, written_event.id) is not None
            loaded_signoff = session.get(SignOff, signoff.id)
            assert loaded_signoff is not None and loaded_signoff.event_id == written_event.id


@pytest.mark.parametrize("repeat_count", [1, 2])
def test_repeated_application_database_upgrade_preserves_revision_and_rows(
    tmp_path: Path, repeat_count: int
) -> None:
    database_url = f"sqlite:///{(tmp_path / 'repeat.db').as_posix()}"
    upgrade_database(database_url)
    engine = make_engine(database_url)
    marker = uuid4()
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO runs "
                    "(id, status, thread_id, document_ids, created_at, updated_at) "
                    "VALUES (:id, 'created', 'repeat-init-test', '[]', '2026-12-18', '2026-12-18')"
                ),
                {"id": marker.hex},
            )
        for _ in range(repeat_count):
            upgrade_database(database_url)
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT thread_id FROM runs WHERE id=:id"), {"id": marker.hex}
                ).scalar_one()
                == "repeat-init-test"
            )
            assert (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0009"
            )
    finally:
        engine.dispose()


def test_build_services_disposes_engine_when_service_construction_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = Mock()
    monkeypatch.setattr(app_main, "upgrade_database", Mock())
    monkeypatch.setattr(app_main, "make_engine", Mock(return_value=engine))
    monkeypatch.setattr(app_main, "make_session_factory", Mock(return_value=Mock()))

    def fail_build_store(_settings: Settings) -> object:
        raise RuntimeError("injected store initialization failure")

    monkeypatch.setattr(app_main, "build_store", fail_build_store)
    with pytest.raises(RuntimeError, match="injected store initialization failure"):
        app_main.build_services(Settings(database_url="sqlite://"), ocr_engine=None)

    engine.dispose.assert_called_once_with()


def test_build_services_cleans_checkpointer_and_engine_when_workflow_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = Mock()
    close_checkpointer = Mock()
    monkeypatch.setattr(app_main, "upgrade_database", Mock())
    monkeypatch.setattr(app_main, "make_engine", Mock(return_value=engine))
    monkeypatch.setattr(app_main, "make_session_factory", Mock(return_value=Mock()))
    monkeypatch.setattr(app_main, "build_store", Mock(return_value=Mock()))
    monkeypatch.setattr(app_main, "build_fallback", Mock(return_value=Mock()))
    monkeypatch.setattr(
        app_main,
        "build_checkpointer",
        Mock(return_value=(Mock(), close_checkpointer)),
    )

    def fail_build_workflow(*_args: object) -> object:
        raise RuntimeError("injected workflow initialization failure")

    monkeypatch.setattr(app_main, "build_workflow", fail_build_workflow)
    with pytest.raises(RuntimeError, match="injected workflow initialization failure"):
        app_main.build_services(Settings(database_url="sqlite://"), ocr_engine=None)

    close_checkpointer.assert_called_once_with()
    engine.dispose.assert_called_once_with()


def test_build_services_successful_close_owns_engine_and_checkpointer_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = Mock()
    close_checkpointer = Mock()
    monkeypatch.setattr(app_main, "upgrade_database", Mock())
    monkeypatch.setattr(app_main, "make_engine", Mock(return_value=engine))
    monkeypatch.setattr(app_main, "make_session_factory", Mock(return_value=Mock()))
    monkeypatch.setattr(app_main, "build_store", Mock(return_value=Mock()))
    monkeypatch.setattr(app_main, "build_fallback", Mock(return_value=Mock()))
    monkeypatch.setattr(
        app_main,
        "build_checkpointer",
        Mock(return_value=(Mock(), close_checkpointer)),
    )
    monkeypatch.setattr(app_main, "build_workflow", Mock(return_value=Mock()))

    services = app_main.build_services(Settings(database_url="sqlite://"), ocr_engine=None)
    services.close()

    close_checkpointer.assert_called_once_with()
    engine.dispose.assert_called_once_with()
