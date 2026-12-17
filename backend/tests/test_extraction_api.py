"""Documents in, cited facts out: the whole path through the HTTP API (synthetic documents)."""

from __future__ import annotations

import io
import uuid
import zipfile
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.devtools.synthetic import build_synthetic_price_band_ad
from app.extraction.periods import Period
from app.extraction.reconcile import reconcile
from app.extraction.service import run_field_extraction
from app.extraction.units import Unit
from app.ingestion.ocr import OcrLine
from app.models import (
    ExceptionKind,
    ExceptionStatus,
    ExtractedField,
    FieldRole,
    ReviewException,
    Severity,
)
from tests.conftest import _client
from tests.factory import num
from tests.kit import pptx_bytes, text_pdf
from tests.test_extractors import RATING_PAGE

PDF = "application/pdf"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
CME_DECK = pptx_bytes(
    ["-Exposure as on September 30, 2026 500.25 Crore"],
    table=[
        [
            "S. No.",
            "Exposure Details/ Remarks",
            "Limits (Regulatory)",
            "Limits (Internal)",
            "Limit Utilization Status",
        ],
        [
            "1",
            "Capital Market Exposure",
            "40% of net worth",
            "12% of net worth",
            "3.50% of net worth",
        ],
    ],
)


def upload(client: TestClient, name: str, data: bytes, mime: str, doc_type: str) -> dict:
    response = client.post(
        "/api/documents",
        files={"file": (name, data, mime)},
        data={"doc_type": doc_type, "is_synthetic": "true"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def make_run(client: TestClient) -> str:
    rating = upload(client, "rating.pdf", text_pdf([RATING_PAGE]), PDF, "rating_rationale")
    deck = upload(client, "cme.pptx", CME_DECK, PPTX, "cme_exposure")
    response = client.post("/api/runs", json={"document_ids": [rating["id"], deck["id"]]})
    assert response.status_code == 202, response.text
    run = client.get(f"/api/runs/{response.json()['id']}").json()
    assert run["status"] == "completed", run
    return str(run["id"])


def test_a_powerpoint_deck_is_accepted_read_as_slides_and_has_no_image(client: TestClient) -> None:
    deck = upload(client, "cme.pptx", CME_DECK, PPTX, "cme_exposure")
    detail = client.get(f"/api/documents/{deck['id']}").json()
    assert detail["status"] == "extracted" and detail["page_count"] == 1
    page = client.get(f"/api/documents/{deck['id']}/pages/1").json()
    assert any("Exposure as on September 30, 2026" in e["text"] for e in page["evidence"])
    assert client.get(f"/api/documents/{deck['id']}/pages/1/image").status_code == 415
    evidence_id = page["evidence"][0]["id"]
    assert client.get(f"/api/evidence/{evidence_id}/crop").status_code == 415


def test_an_office_file_that_is_just_a_zip_is_refused(client: TestClient) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "not a deck")
    response = client.post("/api/documents", files={"file": ("fake.pptx", buffer.getvalue(), PPTX)})
    assert response.status_code == 415


def test_the_run_extracts_cited_facts_and_records_a_manifest(client: TestClient) -> None:
    run_id = make_run(client)
    run = client.get(f"/api/runs/{run_id}").json()
    extraction = run["manifest"]["extraction"]
    assert extraction["extraction_version"].startswith("extract-")
    assert extraction["candidates"] >= 10 and extraction["canonical_facts"] >= 10
    assert {d["filename"] for d in extraction["documents"]} == {"rating.pdf", "cme.pptx"}
    assert run["manifest"]["review_required"] is True

    rating = client.get(f"/api/runs/{run_id}/fields", params={"key": "rating.long_term"}).json()
    assert len(rating) == 1
    fact = rating[0]
    assert (
        fact["value_text"] == "BBB"
        and fact["role"] == "canonical"
        and fact["validation_status"] == "valid"
    )
    assert (
        fact["evidence_id"] and fact["page_number"] == 1 and fact["extractor"].startswith("rating-")
    )

    exposure = client.get(
        f"/api/runs/{run_id}/fields", params={"key": "exposure.capital_market_total"}
    ).json()[0]
    assert (
        exposure["original_unit"] == "INR_crore" and exposure["value_decimal"] == "500.2500000000"
    )
    with client.app.state.services.session_factory() as session:  # type: ignore[attr-defined]
        stored = session.scalar(
            select(ExtractedField).where(
                ExtractedField.run_id == uuid.UUID(run_id),
                ExtractedField.field_key == "exposure.capital_market_total",
                ExtractedField.role == FieldRole.CANONICAL,
            )
        )
        assert stored is not None
        assert stored.value_decimal_exact == "500.25"
        assert stored.original_value_exact == "500.25"


def test_every_fact_points_at_stored_evidence_with_a_box(client: TestClient) -> None:
    run_id = make_run(client)
    facts = client.get(f"/api/runs/{run_id}/fields").json()
    assert facts
    for fact in facts[:25]:
        evidence = client.get(f"/api/evidence/{fact['evidence_id']}")
        assert evidence.status_code == 200, fact["field_key"]
        x0, y0, x1, y1 = evidence.json()["bbox"]
        assert x1 > x0 and y1 > y0


def test_candidates_and_canonical_facts_are_stored_separately(client: TestClient) -> None:
    run_id = make_run(client)
    candidates = client.get(f"/api/runs/{run_id}/fields", params={"role": "candidate"}).json()
    canonical = client.get(f"/api/runs/{run_id}/fields", params={"role": "canonical"}).json()
    assert len(candidates) >= len(canonical) > 0
    chosen = {c["selected_candidate_id"] for c in canonical}
    assert chosen <= {c["id"] for c in candidates}  # every canonical fact names its source reading


def test_missing_mandatory_facts_are_exceptions_ranked_by_severity(client: TestClient) -> None:
    run_id = make_run(client)
    exceptions = client.get(f"/api/runs/{run_id}/exceptions").json()
    missing = [e for e in exceptions if e["kind"] == "missing_field"]
    assert any(e["field_key"] == "issue.price_band_high" for e in missing)
    order = ["blocking", "critical", "conditional", "informational"]
    ranks = [order.index(e["severity"]) for e in exceptions]
    assert ranks == sorted(ranks)  # most serious first
    gap = next(e for e in missing if e["field_key"] == "issue.price_band_high")
    assert "No rhp" in gap["detail"] or "uploaded" in gap["detail"]
    only_blocking = client.get(
        f"/api/runs/{run_id}/exceptions", params={"severity": "blocking"}
    ).json()
    assert only_blocking and all(e["severity"] == "blocking" for e in only_blocking)


def test_period_metadata_conflict_is_preserved_in_serialized_exception(client: TestClient) -> None:
    run_id = make_run(client)
    candidates = [
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("STUB", date(2025, 12, 31), 12, date(2025, 1, 2)),
            page=1,
        ),
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("STUB", date(2025, 12, 31), 12, date(2025, 1, 1)),
            page=2,
            document="other.pdf",
        ),
    ]
    finding = next(
        finding
        for finding in reconcile(candidates).findings
        if finding.kind == ExceptionKind.SOURCE_CONFLICT
    )
    with client.app.state.services.session_factory() as session:  # type: ignore[attr-defined]
        session.add(
            ReviewException(
                id=uuid.uuid4(),
                run_id=uuid.UUID(run_id),
                kind=finding.kind,
                severity=Severity.CONDITIONAL,
                status=ExceptionStatus.OPEN,
                field_key=finding.field_key,
                title=finding.title,
                detail=finding.detail,
                evidence_ids=["evidence-a", "evidence-b"],
                candidate_ids=["candidate-a", "candidate-b"],
                details=finding.data,
            )
        )
        session.commit()

    response = client.get(f"/api/runs/{run_id}/exceptions")
    assert response.status_code == 200
    conflict = next(
        item
        for item in response.json()
        if item["field_key"] == "fin.pat" and item["details"]["period_metadata_conflict"] is True
    )
    assert conflict["candidate_ids"] == ["candidate-a", "candidate-b"]
    assert conflict["evidence_ids"] == ["evidence-a", "evidence-b"]
    metadata = conflict["details"]["period_metadata"]
    assert [m["candidate_index"] for m in metadata] == [0, 1]
    assert [m["start"] for m in metadata] == ["2025-01-02", "2025-01-01"]
    assert [m["evidence_page"] for m in metadata] == [1, 2]
    assert all((m["kind"], m["months"], m["end"]) == ("STUB", 12, "2025-12-31") for m in metadata)


def test_coverage_reports_what_was_found_and_what_is_missing(client: TestClient) -> None:
    run_id = make_run(client)
    coverage = client.get(f"/api/runs/{run_id}/coverage").json()
    assert 0 < coverage["mandatory_found"] < coverage["mandatory_total"]
    keys = {m["key"] for m in coverage["missing"]}
    assert "issue.price_band_high" in keys and "rating.long_term" not in keys
    groups = {g["group"]: g for g in coverage["by_group"]}
    assert groups["rating"]["found"] == groups["rating"]["total"]
    assert coverage["candidates"] >= coverage["canonical"] > 0


def test_a_fact_can_be_opened_to_show_the_readings_behind_it(client: TestClient) -> None:
    run_id = make_run(client)
    fact = client.get(f"/api/runs/{run_id}/fields", params={"key": "rating.long_term"}).json()[0]
    detail = client.get(f"/api/fields/{fact['id']}").json()
    assert detail["field"]["id"] == fact["id"]
    assert (
        detail["selected"]["role"] == "candidate"
        and detail["selected"]["field_key"] == "rating.long_term"
    )
    assert detail["evidence"] and detail["supporting"] == [] and detail["competing"] == []
    assert client.get(f"/api/fields/{uuid.uuid4()}").status_code == 404


def test_the_catalogue_is_published_for_the_engines_that_consume_it(client: TestClient) -> None:
    catalogue = client.get("/api/catalog/fields").json()
    by_key = {f["key"]: f for f in catalogue}
    assert len(catalogue) > 100
    assert by_key["fin.revenue_from_operations"]["periodic"] == "flow"
    assert by_key["fin.revenue_from_operations"]["unit"] == "INR_crore"
    assert by_key["issue.price_band_high"]["mandatory"] is True
    assert by_key["issue.price_band_high"]["sources"][0] == ["rhp"]  # most authoritative first
    assert by_key["peer.pe"]["entity_scoped"] is True


def test_extraction_can_be_re_run_without_duplicating_results(client: TestClient) -> None:
    run_id = make_run(client)
    services = client.app.state.services  # type: ignore[attr-defined]
    before = client.get(f"/api/runs/{run_id}/coverage").json()
    run = client.get(f"/api/runs/{run_id}").json()
    with services.session_factory() as session:
        run_field_extraction(
            session,
            services.store,
            services.settings,
            uuid.UUID(run_id),
            [uuid.UUID(d) for d in run["document_ids"]],
        )
        session.commit()
    after = client.get(f"/api/runs/{run_id}/coverage").json()
    assert (after["candidates"], after["canonical"]) == (before["candidates"], before["canonical"])
    assert after["open_exceptions"] == before["open_exceptions"]


def test_unknown_run_ids_are_404(client: TestClient) -> None:
    missing = uuid.uuid4()
    for path in ("fields", "exceptions", "coverage"):
        assert client.get(f"/api/runs/{missing}/{path}").status_code == 404


# ------------------------------------------------------------- scanned documents re-run cleanly


class SellerTableOcr:
    """An OCR engine that sees one seller-table row as four separate cells, as real OCR does."""

    name = "seller-row-ocr"

    def recognize(self, image: object) -> list[OcrLine]:
        row = (200.0, 230.0)
        return [
            OcrLine("Asha Rao", 0.99, (50.0, *row[:1], 250.0, row[1])),
            OcrLine("Promoter Selling Shareholder", 0.98, (300.0, row[0], 560.0, row[1])),
            OcrLine(
                "Up to 600,000 Equity Shares of face value of 2 each aggregating to [] million",
                0.97,
                (600.0, row[0], 1100.0, row[1]),
            ),
            OcrLine("21.50", 0.99, (1120.0, row[0], 1200.0, row[1])),
        ]


@pytest.fixture
def scan_client(settings: Settings) -> Iterator[TestClient]:
    yield from _client(settings, SellerTableOcr())


def test_rerunning_extraction_on_a_scanned_document_gives_the_same_facts(
    scan_client: TestClient,
) -> None:
    client = scan_client
    ad = upload(client, "ad.pdf", build_synthetic_price_band_ad(), PDF, "price_band_ad")
    assert client.get(f"/api/documents/{ad['id']}").json()["status"] == "extracted"
    run_id = client.post("/api/runs", json={"document_ids": [ad["id"]]}).json()["id"]

    def sellers() -> list[tuple[str, str]]:
        rows = client.get(
            f"/api/runs/{run_id}/fields", params={"key": "issue.selling_shareholder_shares"}
        ).json()
        return sorted((r["entity"], r["raw_value"]) for r in rows)

    first = sellers()
    assert first == [("Asha Rao", "600,000")]  # one seller, named once
    services = client.app.state.services  # type: ignore[attr-defined]
    for _ in range(2):  # later runs must not read the first run's own output as scan text
        with services.session_factory() as session:
            run_field_extraction(
                session,
                services.store,
                services.settings,
                uuid.UUID(run_id),
                [uuid.UUID(ad["id"])],
            )
            session.commit()
        assert sellers() == first
