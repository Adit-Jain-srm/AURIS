"""PostgreSQL integration tests. Skipped unless AURIS_TEST_POSTGRES_URL is set.

The database must already be migrated (`alembic upgrade head`); that is part of what is
being checked. Each test cleans up the rows it creates, so it is safe to run against a
local development database:

    AURIS_TEST_POSTGRES_URL=postgresql+psycopg://auris:auris-local-dev@localhost:5432/auris \
        pytest tests/test_postgres.py
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, text

from app.config import Settings
from app.main import create_fixture_app as create_app
from app.models import (
    Document,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Run,
    RunStatus,
)
from tests.conftest import FakeOcr

POSTGRES_URL = os.environ.get("AURIS_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL, reason="set AURIS_TEST_POSTGRES_URL to run PostgreSQL integration tests"
)


@pytest.fixture
def pg_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        env="test",
        database_url=POSTGRES_URL or "",
        local_storage_dir=tmp_path / "storage",
        review_interrupts=False,  # the review gate is covered by its own test below
        _env_file=None,  # type: ignore[call-arg]
    )
    with TestClient(create_app(settings, ocr_engine=FakeOcr())) as client:
        yield client


def unique_pdf(rhp_pdf: bytes) -> bytes:
    """The sample PDF with a unique marker, so its SHA-256 never collides with other rows."""
    with pymupdf.open(stream=rhp_pdf, filetype="pdf") as doc:
        doc.set_metadata({**doc.metadata, "keywords": f"pg-test-{uuid.uuid4()}"})
        data: bytes = doc.tobytes()
    return data


def test_workflow_checkpoints_are_saved_in_postgres(pg_client: TestClient, rhp_pdf: bytes) -> None:
    services = pg_client.app.state.services  # type: ignore[attr-defined]
    upload = pg_client.post(
        "/api/documents",
        files={"file": ("pg.pdf", unique_pdf(rhp_pdf), "application/pdf")},
        data={"doc_type": "rhp", "is_synthetic": "true"},
    )
    assert upload.status_code == 201, upload.text
    document_id = uuid.UUID(upload.json()["id"])
    run_id: uuid.UUID | None = None
    thread_id = ""
    try:
        response = pg_client.post("/api/runs", json={"document_ids": [str(document_id)]})
        assert response.status_code == 202, response.text
        run_id = uuid.UUID(response.json()["id"])
        run = pg_client.get(f"/api/runs/{run_id}").json()
        assert run["status"] == "completed", run
        thread_id = run["thread_id"]

        with services.engine.connect() as connection:
            saved = connection.execute(
                text("SELECT count(*) FROM checkpoints WHERE thread_id = :t"), {"t": thread_id}
            ).scalar_one()
        assert saved >= 2, "the workflow should persist a checkpoint per step"
    finally:
        if thread_id:
            services.workflow.checkpointer.delete_thread(thread_id)
        with services.session_factory() as session:
            if run_id:
                session.execute(delete(Run).where(Run.id == run_id))
            session.execute(delete(Document).where(Document.id == document_id))
            session.commit()


def test_decimal_values_round_trip_exactly(pg_client: TestClient) -> None:
    """Financial values are stored as exact decimals, never floats."""
    services = pg_client.app.state.services  # type: ignore[attr-defined]
    exact = Decimal("123456789012345678.1234567891")  # 28 significant digits
    assert float(exact) != exact  # a float could not hold this
    with services.session_factory() as session:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        field = ExtractedField(
            run_id=run.id,
            field_key="decimal_probe",
            role=FieldRole.CANDIDATE,
            raw_value="123,456,789,012,345,678.1234567891",
            value_decimal=exact,
            method=ExtractionMethod.MANUAL,
        )
        session.add(field)
        session.commit()
        run_id, field_id = run.id, field.id
    try:
        with services.session_factory() as session:
            stored = session.get(ExtractedField, field_id)
            assert stored is not None
            assert isinstance(stored.value_decimal, Decimal)
            assert stored.value_decimal == exact
    finally:
        with services.session_factory() as session:
            session.execute(delete(Run).where(Run.id == run_id))  # cascades to the field
            session.commit()


def test_a_failed_run_resumes_after_a_restart_from_its_postgres_checkpoint(
    tmp_path: Path, rhp_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail at aggregation, shut the app down, start a new one: the run finishes from its
    checkpoint without reading the document again."""
    import app.workflow.graph as graph

    settings = Settings(
        env="test",
        database_url=POSTGRES_URL or "",
        local_storage_dir=tmp_path / "storage",
        review_interrupts=False,  # the review gate is covered by its own test below
        _env_file=None,  # type: ignore[call-arg]
    )
    calls = {"workers": 0}
    real_worker, real_aggregate = graph.extract_document_worker, graph.aggregate_outputs

    def counting_worker(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["workers"] += 1
        return real_worker(*args, **kwargs)

    def failing(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("simulated crash during aggregation")

    monkeypatch.setattr(graph, "extract_document_worker", counting_worker)
    monkeypatch.setattr(graph, "aggregate_outputs", failing)
    with TestClient(create_app(settings, ocr_engine=FakeOcr())) as first:
        upload = first.post(
            "/api/documents",
            files={"file": ("pg-resume.pdf", unique_pdf(rhp_pdf), "application/pdf")},
            data={"doc_type": "rhp", "is_synthetic": "true"},
        )
        document_id = uuid.UUID(upload.json()["id"])
        run_id = first.post("/api/runs", json={"document_ids": [str(document_id)]}).json()["id"]
        failed = first.get(f"/api/runs/{run_id}").json()
        thread_id = failed["thread_id"]
    try:
        assert failed["status"] == "failed", failed
        assert calls["workers"] == 1

        monkeypatch.setattr(graph, "aggregate_outputs", real_aggregate)
        with TestClient(create_app(settings, ocr_engine=FakeOcr())) as second:  # "restarted"
            assert second.post(f"/api/runs/{run_id}/resume").status_code == 202
            resumed = second.get(f"/api/runs/{run_id}").json()
            assert resumed["status"] == "completed", resumed
            assert resumed["manifest"]["extraction"]["workers"] == {"rhp": 1}
            assert calls["workers"] == 1  # the checkpointed worker output was reused
            assert second.post(f"/api/runs/{run_id}/resume").status_code == 409  # nothing left
            services = second.app.state.services  # type: ignore[attr-defined]
            services.workflow.checkpointer.delete_thread(thread_id)
    finally:
        with TestClient(create_app(settings, ocr_engine=FakeOcr())) as cleanup:
            services = cleanup.app.state.services  # type: ignore[attr-defined]
            with services.session_factory() as session:
                session.execute(delete(Run).where(Run.id == uuid.UUID(run_id)))
                session.execute(delete(Document).where(Document.id == document_id))
                session.commit()


def test_a_run_paused_for_review_resumes_after_a_restart_from_postgres(
    tmp_path: Path, rhp_pdf: bytes
) -> None:
    """The review interrupt is saved in PostgreSQL: a new app finds it and resumes the same
    thread, which re-verifies and stops at the gate again while items remain open."""
    settings = Settings(
        env="test",
        database_url=POSTGRES_URL or "",
        local_storage_dir=tmp_path / "storage",
        review_interrupts=True,
        _env_file=None,  # type: ignore[call-arg]
    )
    with TestClient(create_app(settings, ocr_engine=FakeOcr())) as first:
        upload = first.post(
            "/api/documents",
            files={"file": ("pg-review.pdf", unique_pdf(rhp_pdf), "application/pdf")},
            data={"doc_type": "rhp", "is_synthetic": "true"},
        )
        document_id = uuid.UUID(upload.json()["id"])
        run_id = first.post("/api/runs", json={"document_ids": [str(document_id)]}).json()["id"]
        paused = first.get(f"/api/runs/{run_id}").json()
        thread_id = paused["thread_id"]
    try:
        assert paused["status"] == "interrupted", paused
        assert thread_id == f"run:{run_id}"
        with TestClient(create_app(settings, ocr_engine=FakeOcr())) as second:  # "restarted"
            info = second.get(f"/api/runs/{run_id}/checkpoint").json()
            assert info["durable"] and info["next"] == ["await_review"], info
            assert second.post(f"/api/runs/{run_id}/resume").status_code == 202
            again = second.get(f"/api/runs/{run_id}").json()
            assert again["status"] == "interrupted", again  # nothing was resolved
            info = second.get(f"/api/runs/{run_id}/checkpoint").json()
            assert info["thread_id"] == thread_id and info["review_rounds"] == 1, info
            second.app.state.services.workflow.checkpointer.delete_thread(thread_id)  # type: ignore[attr-defined]
    finally:
        with TestClient(create_app(settings, ocr_engine=FakeOcr())) as cleanup:
            services = cleanup.app.state.services  # type: ignore[attr-defined]
            with services.session_factory() as session:
                session.execute(delete(Run).where(Run.id == uuid.UUID(run_id)))
                session.execute(delete(Document).where(Document.id == document_id))
                session.commit()
