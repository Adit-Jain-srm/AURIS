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
from app.main import create_app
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
