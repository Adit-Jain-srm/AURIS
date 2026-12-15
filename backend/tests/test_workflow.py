"""Run workflow (LangGraph) over registered documents."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.models import AppendOnlyViolation, ReviewAction, ReviewEvent
from tests.test_api import upload


def test_run_ingests_every_document_and_writes_manifest(
    client: TestClient, rhp_pdf: bytes, ad_pdf: bytes
) -> None:
    rhp = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    ad = upload(client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    response = client.post("/api/runs", json={"document_ids": [rhp["id"], ad["id"]]})
    assert response.status_code == 202
    run = client.get(f"/api/runs/{response.json()['id']}").json()
    assert run["status"] == "completed"
    assert run["error"] is None and run["finished_at"] is not None

    manifest = run["manifest"]
    assert manifest["workflow_version"].startswith("workflow-")
    assert manifest["ocr_engine"] == "fake-ocr-1.0"
    assert manifest["issues"] == []
    by_name = {d["filename"]: d for d in manifest["documents"]}
    assert by_name["rhp.pdf"]["sha256"] == rhp["sha256"]
    assert by_name["rhp.pdf"]["page_count"] == 8
    assert by_name["rhp.pdf"]["scanned_pages"] == 1
    assert by_name["ad.pdf"]["is_synthetic"] is True


def test_manifest_flags_scanned_pages_that_could_not_be_ocrd(
    client_without_ocr: TestClient, rhp_pdf: bytes
) -> None:
    client = client_without_ocr
    rhp = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    run_id = client.post("/api/runs", json={"document_ids": [rhp["id"]]}).json()["id"]
    manifest = client.get(f"/api/runs/{run_id}").json()["manifest"]
    assert manifest["ocr_engine"] is None
    assert any("not OCR'd" in issue for issue in manifest["issues"])


def test_run_rejects_unknown_documents(client: TestClient) -> None:
    ghost = str(uuid.uuid4())
    response = client.post("/api/runs", json={"document_ids": [ghost]})
    assert response.status_code == 404
    assert ghost in response.json()["detail"]["ids"]


def test_run_requires_at_least_one_document(client: TestClient) -> None:
    assert client.post("/api/runs", json={"document_ids": []}).status_code == 422


def test_runs_are_listed_newest_first(client: TestClient, rhp_pdf: bytes) -> None:
    rhp = upload(client, "rhp.pdf", rhp_pdf)
    first = client.post("/api/runs", json={"document_ids": [rhp["id"]]}).json()["id"]
    second = client.post("/api/runs", json={"document_ids": [rhp["id"]]}).json()["id"]
    assert [r["id"] for r in client.get("/api/runs").json()] == [second, first]


def test_review_events_are_append_only(client: TestClient) -> None:
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        event = ReviewEvent(
            actor="analyst-1",
            action=ReviewAction.COMMENT,
            target_type="document",
            target_id="x",
            rationale="initial note",
        )
        session.add(event)
        session.commit()
        event.rationale = "tampered"
        with pytest.raises(AppendOnlyViolation):
            session.commit()
        session.rollback()
        session.delete(event)
        with pytest.raises(AppendOnlyViolation):
            session.commit()
