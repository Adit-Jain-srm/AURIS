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


def test_extraction_fans_out_one_typed_worker_per_document(
    client: TestClient, rhp_pdf: bytes, ad_pdf: bytes
) -> None:
    rhp = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    ad = upload(client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    run = client.post("/api/runs", json={"document_ids": [rhp["id"], ad["id"]]}).json()
    manifest = client.get(f"/api/runs/{run['id']}").json()["manifest"]
    extraction = manifest["extraction"]
    assert extraction["workers"] == {"rhp": 1, "offer_ads": 1}
    assert extraction["worker_contract"] == "auris.worker-output/1"
    assert {d["worker"] for d in extraction["documents"]} == {"rhp", "offer_ads"}

    # Each worker's typed output is part of the checkpointed state.
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        from app.models import Run

        thread_id = session.get(Run, uuid.UUID(run["id"])).thread_id
    state = services.workflow.get_state({"configurable": {"thread_id": thread_id}})
    outputs = state.values["worker_outputs"]
    assert sorted(o["worker"] for o in outputs) == ["offer_ads", "rhp"]
    assert all(o["schema_version"] == "auris.worker-output/1" for o in outputs)


def test_a_failed_aggregation_resumes_without_reading_the_documents_again(
    client: TestClient, rhp_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.workflow.graph as graph
    from app.models import Run, RunStatus

    rhp = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    calls = {"workers": 0, "aggregate": 0}
    real_worker, real_aggregate = graph.extract_document_worker, graph.aggregate_outputs

    def counting_worker(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["workers"] += 1
        return real_worker(*args, **kwargs)

    def failing_once(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["aggregate"] += 1
        if calls["aggregate"] == 1:
            raise RuntimeError("database went away")
        return real_aggregate(*args, **kwargs)

    monkeypatch.setattr(graph, "extract_document_worker", counting_worker)
    monkeypatch.setattr(graph, "aggregate_outputs", failing_once)
    run_id = client.post("/api/runs", json={"document_ids": [rhp["id"]]}).json()["id"]
    failed = client.get(f"/api/runs/{run_id}").json()
    assert failed["status"] == "failed" and "database went away" in failed["error"]
    assert calls == {"workers": 1, "aggregate": 1}

    services = client.app.state.services  # type: ignore[attr-defined]
    graph.resume_run(services, uuid.UUID(run_id))
    resumed = client.get(f"/api/runs/{run_id}").json()
    assert resumed["status"] == RunStatus.COMPLETED.value, resumed
    assert resumed["manifest"]["extraction"]["workers"] == {"rhp": 1}
    assert calls == {"workers": 1, "aggregate": 2}  # the worker's checkpointed output was reused
    with services.session_factory() as session:
        assert session.get(Run, uuid.UUID(run_id)).error is None
