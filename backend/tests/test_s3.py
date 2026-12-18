"""S3 object storage against a live S3-compatible server. Skipped unless AURIS_TEST_S3_ENDPOINT
is set. Each test uses its own new bucket, so it is safe against a development server:

    docker compose --profile s3 up -d s3
    AURIS_TEST_S3_ENDPOINT=http://127.0.0.1:8333 AURIS_TEST_S3_ACCESS_KEY=auris \
        AURIS_TEST_S3_SECRET_KEY=auris-local-dev-secret pytest tests/test_s3.py
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_fixture_app as create_app
from app.storage import ObjectNotFound, S3ObjectStore, build_store, original_key
from tests.conftest import FakeOcr

ENDPOINT = os.environ.get("AURIS_TEST_S3_ENDPOINT")
pytestmark = pytest.mark.skipif(
    not ENDPOINT, reason="set AURIS_TEST_S3_ENDPOINT to run S3 object-storage tests"
)


def _settings(tmp_path: Path, bucket: str) -> Settings:
    return Settings(
        env="test",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_backend="s3",
        s3_endpoint_url=ENDPOINT,
        s3_access_key=os.environ.get("AURIS_TEST_S3_ACCESS_KEY", "auris"),
        s3_secret_key=os.environ.get("AURIS_TEST_S3_SECRET_KEY", "auris-local-dev-secret"),
        s3_bucket=bucket,
        ocr_dpi=150,
        review_interrupts=False,  # the review gate is covered in test_review.py
        _env_file=None,  # type: ignore[call-arg]
    )


@pytest.fixture
def bucket() -> str:
    return f"auris-test-{uuid.uuid4().hex[:12]}"


def test_objects_round_trip_and_a_missing_key_is_reported(tmp_path: Path, bucket: str) -> None:
    store = build_store(_settings(tmp_path, bucket))  # creates the bucket
    assert isinstance(store, S3ObjectStore)
    key = "documents/abc/original.pdf"
    assert not store.exists(key)
    store.put(key, b"%PDF-1.7 synthetic", "application/pdf")
    assert store.exists(key)
    assert store.get(key) == b"%PDF-1.7 synthetic"
    with pytest.raises(ObjectNotFound):
        store.get("documents/abc/missing.pdf")
    with pytest.raises(ValueError):
        store.put("../escape", b"x", "text/plain")
    build_store(_settings(tmp_path, bucket))  # the bucket already exists: no error


def test_requests_without_the_right_key_are_refused(tmp_path: Path, bucket: str) -> None:
    from botocore.exceptions import ClientError

    settings = _settings(tmp_path, bucket)
    build_store(settings).put("documents/abc/original.pdf", b"secret", "application/pdf")
    settings.s3_secret_key = "not-the-secret"
    wrong = S3ObjectStore(settings)
    with pytest.raises(ClientError):
        wrong.client.get_object(Bucket=bucket, Key="documents/abc/original.pdf")


@pytest.fixture
def s3_client(tmp_path: Path, bucket: str) -> Iterator[TestClient]:
    app = create_app(_settings(tmp_path, bucket), ocr_engine=FakeOcr())
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.services.engine)
        yield client


def test_upload_extraction_and_evidence_crops_use_object_storage(
    s3_client: TestClient, rhp_pdf: bytes
) -> None:
    uploaded = s3_client.post(
        "/api/documents",
        files={"file": ("rhp.pdf", rhp_pdf, "application/pdf")},
        data={"doc_type": "rhp", "is_synthetic": "true"},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    store = s3_client.app.state.services.store  # type: ignore[attr-defined]
    assert store.name == "s3"
    assert store.get(original_key(document["sha256"], ".pdf")) == rhp_pdf

    # The original comes back byte for byte from the bucket.
    original = s3_client.get(f"/api/documents/{document['id']}/file")
    assert original.status_code == 200 and original.content == rhp_pdf

    created = s3_client.post("/api/runs", json={"document_ids": [document["id"]]}).json()
    run = s3_client.get(f"/api/runs/{created['id']}").json()
    assert run["status"] == "completed", run
    fields = s3_client.get(f"/api/runs/{run['id']}/fields?role=canonical").json()
    cited = next(f for f in fields if f["evidence_id"])
    crop = s3_client.get(f"/api/evidence/{cited['evidence_id']}/crop")
    assert crop.status_code == 200 and crop.content.startswith(b"\x89PNG")
    assert store.exists(f"documents/{document['sha256']}/crops/{cited['evidence_id']}.png")
