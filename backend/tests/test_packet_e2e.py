"""End to end on the full SYNTHETIC packet: upload -> ingest (real OCR) -> parallel extraction
workers -> verification -> reconciliation -> cited facts and exceptions -> scored against the
answer key.

The packet's layouts were made to match the extractors, so a perfect score here shows the
whole path works; it is NOT a measure of accuracy on documents the extractors have never seen.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import Settings
from app.devtools import packet, template_check
from app.devtools.mvp import verify_excel, verify_run
from app.exports import templates as tpl
from app.extraction.evaluate import format_report, score
from app.ingestion.ocr import load_ocr_engine
from tests.conftest import _client

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic" / "packet"


@pytest.fixture
def ocr_client(settings: Settings) -> Iterator[TestClient]:
    engine = load_ocr_engine("rapidocr")
    if engine is None:
        pytest.skip("RapidOCR is not installed (pip install -e '.[ocr-lite]')")
    settings.ocr_dpi = 200
    yield from _client(settings, engine)


def _upload(
    client: TestClient, name: str, data: bytes, mime: str, doc_type: str, **form: str
) -> str:
    response = client.post(
        "/api/documents",
        files={"file": (name, data, mime)},
        data={"doc_type": doc_type, "is_synthetic": "true", **form},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _run(client: TestClient, ids: list[str]) -> dict:  # type: ignore[type-arg]
    created = client.post("/api/runs", json={"document_ids": ids}).json()
    run = client.get(f"/api/runs/{created['id']}").json()
    assert run["status"] == "completed", run
    return run  # type: ignore[no-any-return]


def test_committed_packet_matches_its_generator() -> None:
    """The fixtures in the repository are exactly what the generator makes (no hand edits)."""
    for item in packet.DOCUMENTS:
        assert (FIXTURES / "documents" / item.filename).read_bytes() == item.build(), item.filename
    committed = json.loads((FIXTURES / "labels" / "gold_packet.json").read_text())
    assert committed == packet.gold_key()
    assert len(committed["facts"]) >= 30  # the development answer key covers 30+ facts


def test_the_whole_packet_extracts_with_every_fact_cited(
    ocr_client: TestClient, tmp_path: Path
) -> None:
    ids = [
        _upload(ocr_client, d.filename, d.build(), d.content_type, d.doc_type)
        for d in packet.DOCUMENTS
    ]
    run = _run(ocr_client, ids)
    extraction = run["manifest"]["extraction"]
    # One extraction worker per document type, all of them run.
    assert extraction["workers"] == {
        "rhp": 1, "offer_ads": 1, "market": 1, "anchor": 1, "rating": 1, "policy": 1, "exposure": 1,
    }  # fmt: skip
    assert {d["status"] for d in extraction["documents"]} == {"extracted"}

    fields = ocr_client.get(f"/api/runs/{run['id']}/fields?role=canonical&limit=10000").json()
    report = score(packet.gold_key(), fields)
    counts, traced = report.counts(), report.traceability()
    assert counts["correct"] == counts["total"], format_report(report)
    assert traced["cited_on_expected_page"] == traced["with_expected_page"] == counts["total"]

    # Every canonical fact names its evidence, and the evidence has a page and a box.
    for fact in fields:
        assert fact["evidence_id"], fact["field_key"]
    sample = next(f for f in fields if f["field_key"] == "valuation.pe_cap_reported")  # ad only
    evidence = ocr_client.get(f"/api/evidence/{sample['evidence_id']}").json()
    assert evidence["page_number"] == 1 and evidence["method"] == "ocr"
    assert evidence["bbox"][2] > evidence["bbox"][0]

    exceptions = ocr_client.get(f"/api/runs/{run['id']}/exceptions?limit=1000").json()
    # The policy rules are not confirmed, so each one waits for a person's decision.
    uncertain = [e for e in exceptions if e["kind"] == "policy_uncertain"]
    assert len(uncertain) == 7 and {e["severity"] for e in uncertain} == {"critical"}
    # Otherwise a consistent packet raises nothing a person must act on; the blank offer
    # expenses and the redacted address in the advertisement are reported for information.
    extracted = [e for e in exceptions if e["kind"] != "policy_uncertain"]
    assert {e["severity"] for e in extracted} == {"informational"}, extracted
    assert {e["kind"] for e in extracted} == {"placeholder", "redacted_value"}

    # Policy clauses are read as drafts, never as approved rules.
    policy = [f for f in fields if f["field_key"].startswith("policy.")]
    assert policy and all(f["validation_status"] == "needs_review" for f in policy)

    names = {key: doc.filename for key, doc in zip(ids, packet.DOCUMENTS, strict=True)}
    hashes = {doc.filename: hashlib.sha256(doc.build()).hexdigest() for doc in packet.DOCUMENTS}
    target = verify_run(ocr_client, tmp_path, run["id"], names, hashes)
    summary = json.loads((target / "scorecard.json").read_bytes())
    assert summary["exact_selected_sources"] == 75
    assert {r["field"] for r in summary["citations"] if r["source"] == "supporting"} == {
        "issue.price_band_low",
        "issue.price_band_high",
        "issue.lot_size",
    }
    assert summary["pdf_crops"] == 74
    assert summary["market_retrieval_times"] == {"nse_parameters.pdf": None}
    assert all("unit" in r and "confidence" in r for r in summary["citations"])
    assert all(
        r["validation_status"] == "needs_review"
        for r in summary["citations"]
        if r["field"].startswith("policy.")
    )
    assert len(summary["blocked"]) == 3  # EBITDA margin and the two holding metrics
    assert summary["spreadsheet_checks"] is None
    # Every rule is evaluated, conservatively: manual review, never a pass.
    assert summary["approved"] is False and summary["policy_evaluations"] == 7
    assert summary["informational"] == ["placeholder", "redacted_value"]
    with ZipFile(next(tmp_path.glob("AURIS-UC2-*.zip"))) as bundle:
        # One crop file per PDF-sourced input; slide-deck inputs (the exposure figures) have none.
        pdf_inputs = [src for src in summary["input_sources"].values() if src["crop"]]
        assert len(bundle.namelist()) == 80 + len(pdf_inputs)
        assert len(summary["metric_inputs"]) == 16  # one per computed metric
        for inputs in summary["metric_inputs"].values():
            for fid in inputs:
                source = summary["input_sources"][fid]
                if source["document"].endswith(".pdf"):
                    assert source["crop"] in bundle.namelist()
                else:  # a slide deck: cited by slide and excerpt, there is no page image
                    assert source["crop"] is None and source["excerpt"].strip()
        html = bundle.read("index.html").decode()
        embedded = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
        labels = embedded["metric_labels"]
        assert labels.keys() == summary["computed"].keys()
        assert all(name and unit for name, unit in labels.values())
        assert labels["financial.revenue_growth"] == ["Revenue growth", "%"]
        assert labels["exposure.headroom_internal_pct"][1] == "percentage points"
        assert labels["anchor.allocation_crore"][1] == "₹ crore"
        assert bundle.read("audit.zip") == (target / "audit.zip").read_bytes()
    # The note's limits table carries the headroom the engine calculated from the deck's figures.
    limits = next(
        t
        for t in DocxDocument(target / "ic-note.docx").tables
        if t.rows[0].cells[0].text == "Limits"
    )
    room = {row.cells[0].text: row.cells[4].text for row in limits.rows[1:]}
    internal = next(v for k, v in room.items() if "internal" in k.lower())
    regulatory = next(v for k, v in room.items() if "regulatory" in k.lower())
    assert "1214.89" in internal and "8.50 percentage points" in internal
    assert "5216.89" in regulatory and "36.50 percentage points" in regulatory
    assert "LIMIT EXCEEDED" not in internal + regulatory
    path = target / "ipo-working.xlsx"
    workbook = load_workbook(path)
    checks = [row for row in workbook["Financials"].rows if row[2].data_type == "f"]
    # Every computed metric has an independent spreadsheet check.
    assert len(checks) == len(summary["computed"]) == 16
    facts = workbook["Facts"]
    for row in checks:
        assert "Facts!N" in row[2].value and row[3].data_type == "f"
        # Evaluate the Excel formula here, on the cited Facts cells, and compare it with the
        # Decimal result the engine recorded. This is a separate code path from the engine.
        assert _evaluate_check(row[2].value, facts) == Decimal(str(row[1].value)), row[0].value
    with pytest.raises(ValueError, match="spreadsheet check"):
        verify_excel(path)  # An uncalculated workbook cannot count as reconciled.

    # The template sheets are filled from the cited facts, with formulas over them.
    summary_sheet = {str(r[0].value): r for r in workbook[tpl.SUMMARY_SHEET].rows if r[0].value}
    assert summary_sheet["Upper Band"][1].value == 105
    assert re.fullmatch(r"\S+\.pdf p\.\d+ \[ev_\w+\]", summary_sheet["Upper Band"][4].value)
    assert summary_sheet["P/E at Upper Band"][1].data_type == "f"
    assert "ISNUMBER" in summary_sheet["P/E at Upper Band"][1].value
    assert summary_sheet["EPS Annualized For FY2026"][1].value == 5
    # The IC Note's executive summary cites each value in its cell.
    note = DocxDocument(target / "ic-note.docx")
    executive = note.tables[1]
    issue = next(r for r in executive.rows if r.cells[0].text.startswith("Present Issue"))
    assert "Price band cap (INR per share): ₹ 105 per share" in issue.cells[1].text
    assert re.search(r"Source: \S+\.pdf, pages? \d", issue.cells[1].text)
    underwritten = next(r for r in executive.rows if r.cells[0].text == "Underwritten by")
    assert underwritten.cells[1].text == tpl.UNAVAILABLE
    pe = next(r for r in executive.rows if "P/E Ratio" in r.cells[0].text)
    assert "P/E at upper band" in pe.cells[1].text
    for line, side in zip(pe.cells[1].paragraphs[-2:], ("cap", "floor"), strict=True):
        for fid in summary["metric_inputs"][f"valuation.pe_{side}_diluted"]:
            source = summary["input_sources"][fid]
            assert f"{source['document']}, page {source['page']}" in line.text
    financials = next(t for t in note.tables if any(r.cells[0].text == "PAT" for r in t.rows))
    for row in financials.rows[1:]:
        for cell in row.cells[1:]:
            assert "Source:" in cell.text or cell.text == tpl.UNAVAILABLE
    # The template check passes on the generated pair (the CI has no access to the samples,
    # which are confidential, so the outputs stand in for them here).
    report = template_check.check(path, target / "ic-note.docx", path, target / "ic-note.docx")
    assert report["ok"], report
    # The right label on the wrong sheet, a prefix and a reordered pair must all fail.
    summary_sheet["Upper Band"][0].value = "Lower Band"
    summary_sheet["Lower Band"][0].value = "Upper Band"
    working = workbook[tpl.WORKING_SHEET]
    next(c for row in working.rows for c in row if c.value == "Expected Return").value = None
    workbook[tpl.SUMMARY_SHEET]["H1"] = "Expected Return"
    broken = tmp_path / "broken.xlsx"
    workbook.save(broken)
    bad = template_check.check(broken, target / "ic-note.docx", broken, None)
    assert not bad["ok"]
    for result in (bad["spec_vs_sample"], bad["workbook_vs_spec"]):
        assert "Expected Return" in result["working_labels_missing"]
        assert "Upper Band" in result["summary_out_of_order"]


def _evaluate_check(formula: str, facts) -> Decimal:  # type: ignore[no-untyped-def]
    """Evaluate the small ROUND/MAX arithmetic used by the checks, on Decimal values."""
    import re
    from decimal import ROUND_HALF_UP

    def cell(match: re.Match[str]) -> str:
        return f"Decimal('{facts[match.group(1)].value}')"

    def rnd(value: Decimal, places: int) -> Decimal:
        return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)

    expression = re.sub(r"Facts!(N\d+)", cell, formula.lstrip("="))
    expression = re.sub(r"(?<![\w.])(\d+)(?![\w.']*')", r"Decimal('\1')", expression)
    expression = expression.replace("ROUND(", "rnd(").replace("MAX(", "max(")
    return eval(expression, {"Decimal": Decimal, "rnd": rnd, "max": max, "__builtins__": {}})


def test_conflicts_and_superseded_versions_are_raised_not_resolved(ocr_client: TestClient) -> None:
    pdf = "application/pdf"
    # An older RHP version (dated in the registry) and an NSE sheet with a different price band.
    import pymupdf

    with pymupdf.open(stream=packet.build_rhp(), filetype="pdf") as doc:
        doc.set_metadata({**doc.metadata, "keywords": "earlier draft"})  # a different file
        old_rhp: bytes = doc.tobytes()
    ids = [
        _upload(ocr_client, "rhp.pdf", packet.build_rhp(), pdf, "rhp", document_date="2026-10-05"),
        _upload(ocr_client, "rhp-draft.pdf", old_rhp, pdf, "rhp", document_date="2026-09-01"),
        _upload(
            ocr_client,
            "nse.pdf",
            packet._text_document(
                [line.replace("Rs. 105 per", "Rs. 106 per") for line in packet.NSE_LINES], "NSE"
            ),
            pdf,
            "market_snapshot",
        ),
        _upload(ocr_client, "ad.pdf", packet.build_price_band_ad(), pdf, "price_band_ad"),
    ]
    run = _run(ocr_client, ids)
    exceptions = ocr_client.get(f"/api/runs/{run['id']}/exceptions?limit=1000").json()
    titles = {e["title"] for e in exceptions}
    assert "Older rhp superseded by rhp.pdf" in titles
    conflict = next(
        e
        for e in exceptions
        if e["kind"] == "source_conflict" and e["field_key"] == "issue.price_band_high"
    )
    assert conflict["severity"] == "critical"
    assert len(conflict["candidate_ids"]) == 2  # both readings, side by side

    base = f"/api/runs/{run['id']}/fields?limit=10000"
    canonical = ocr_client.get(f"{base}&role=canonical").json()
    high = [f for f in canonical if f["field_key"] == "issue.price_band_high"]
    assert [f["validation_status"] for f in high] == ["needs_review"]  # never silently chosen
    candidates = ocr_client.get(f"{base}&role=candidate").json()
    draft = [f for f in candidates if f["validation_status"] == "superseded"]
    assert draft, "the older version's readings are kept, marked superseded"
