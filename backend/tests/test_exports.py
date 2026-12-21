"""Draft export templates: the IPO Working workbook and the IC Note, from a run's cited facts."""

from __future__ import annotations

import hashlib
import io
import json
import unicodedata
import uuid
from decimal import Decimal
from zipfile import ZipFile

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.exports import templates as tpl
from app.exports.data import metric_display, metric_formula, uses_v1_formula
from app.exports.ic_note import _period_columns
from app.exports.workbook import SHEETS
from app.models import (
    Metric,
    MetricStatus,
    PolicyOutcome,
    PolicyTest,
    ReviewAction,
    ReviewEvent,
    Run,
    RunStatus,
)


def test_formula_labels_and_workbook_checks_follow_recorded_versions() -> None:
    metric = Metric(
        metric_key="anchor.allocation_crore",
        formula_id="anchor.allocation_crore.v1",
        formula_version="1",
        status=MetricStatus.COMPUTED,
        freshness_status="fresh",
        exact_value="3.15",
    )
    assert uses_v1_formula(metric)
    assert metric_formula(metric).startswith("anchor.allocation_crore.v1 · Total anchor shares")
    metric.formula_id = "anchor.allocation_crore.v2"
    metric.formula_version = "2"
    assert not uses_v1_formula(metric)
    assert metric_formula(metric) == "anchor.allocation_crore.v2"
    metric.freshness_status = "stale"
    assert metric_display(metric) == "STALE"


def _completed_run(client: TestClient, rhp_pdf: bytes) -> str:
    uploaded = client.post(
        "/api/documents",
        files={"file": ("synthetic_rhp.pdf", rhp_pdf, "application/pdf")},
        data={"doc_type": "rhp", "is_synthetic": "true"},
    )
    assert uploaded.status_code == 201, uploaded.text
    created = client.post("/api/runs", json={"document_ids": [uploaded.json()["id"]]}).json()
    run = client.get(f"/api/runs/{created['id']}").json()
    assert run["status"] == "completed", run
    return str(run["id"])


def test_the_workbook_follows_the_approved_layout_and_says_what_it_is(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    response = client.get(f"/api/runs/{run_id}/exports/ipo-working.xlsx")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "SYNTHETIC_DRAFT" in response.headers["content-disposition"]

    wb = load_workbook(io.BytesIO(response.content))
    assert tuple(wb.sheetnames) == SHEETS
    for ws in wb.worksheets:  # every sheet carries the draft and synthetic labels
        banner = " ".join(str(ws.cell(row=r, column=1).value) for r in range(1, 5))
        assert "DRAFT" in banner and "SYNTHETIC" in banner, ws.title

    # The approved sample's labels, with live formulas and marked reviewer inputs.
    summary = wb[tpl.SUMMARY_SHEET]
    labels = [str(c.value) for row in summary.iter_rows() for c in row if isinstance(c.value, str)]
    for label in tpl.SUMMARY_LABELS:
        assert any(text.startswith(label) for text in labels), label
    by_label = {str(row[0].value): row for row in summary.iter_rows() if row[0].value}
    # This RHP-only run has no verified price / EPS calculation.
    for label in ("P/E at Upper Band", "P/E at Lower Band"):
        assert by_label[label][1].value is None
        assert "unavailable" in by_label[label][3].value
    assert str(by_label["Company"][3].value).startswith(("Extracted fact", tpl.UNAVAILABLE))
    symbol = by_label["Symbol"]
    assert symbol[1].value is None and symbol[3].value == tpl.REVIEWER_INPUT
    assert symbol[1].fill.fgColor.rgb.endswith("FEF3C7")
    working = wb[tpl.WORKING_SHEET]
    for label in ("Appln for", "Issue Price", "Lot Size", "Time to Listing"):
        link = next(r[1] for r in working.rows if str(r[0].value).startswith(label))
        assert link.data_type == "f" and "ISNUMBER('IPO Summary'!" in link.value
    texts = [str(c.value) for row in working.iter_rows() for c in row if c.value is not None]
    for label in tpl.WORKING_LABELS:
        assert any(text.startswith(label.strip()) for text in texts), label
    scenario = next(r for r in working.iter_rows() if r[0].value == tpl.SCENARIO_TIMES[0])
    assert all(c.data_type == "f" for c in scenario[1:7])

    facts = client.get(f"/api/runs/{run_id}/fields?role=canonical&limit=10000").json()
    sheet = wb["Facts"]
    header_row = next(r for r in range(1, 10) if sheet.cell(row=r, column=2).value == "Field")
    rows = [
        [c.value for c in row] for row in sheet.iter_rows(min_row=header_row + 1) if row[1].value
    ]
    assert len(rows) == len(facts) > 0
    # Each fact keeps its page and evidence ID (multi-valued fields have several rows).
    exported = sorted((r[1], r[5] or "", r[7] or "", r[10] or 0, r[11] or "") for r in rows)
    expected = sorted(
        (f["field_key"], f["period"] or "", f["entity"] or "", f["page_number"] or 0,
         f["evidence_id"] or "")
        for f in facts
    )  # fmt: skip
    assert exported == expected

    policy = wb["Policy & Limits"]
    outcomes = [
        policy.cell(row=r, column=3).value
        for r in range(1, policy.max_row + 1)
        if str(policy.cell(row=r, column=1).value).startswith("R0")
    ]
    # The workflow evaluates every rule conservatively: an unresolved rule never passes.
    assert outcomes == ["MANUAL REVIEW"] * 7


def test_the_ic_note_cites_every_fact_and_leaves_the_recommendation_to_a_person(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    response = client.get(f"/api/runs/{run_id}/exports/ic-note.docx")
    assert response.status_code == 200, response.text
    doc = DocxDocument(io.BytesIO(response.content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "DRAFT: not approved" in text and "SYNTHETIC" in text
    headings = [
        p.text for p in doc.paragraphs if p.style is not None and p.style.name.startswith("Heading")
    ]
    # The approved sample's sections, in its order (AURIS additions sit between them).
    sample = [h for h in headings if h in tpl.NOTE_HEADINGS]
    assert sample == [h for h in tpl.NOTE_HEADINGS if h in sample]
    assert {"EXECUTIVE SUMMARY", "Business Overview", "Investment Policy guidelines",
            "Recommendation", "Annexure 1"} <= set(headings)  # fmt: skip
    assert doc.sections[0].header.paragraphs[0].text == tpl.NOTE_HEADER
    memo = doc.tables[0]
    assert [r.cells[0].text for r in memo.rows] == list(tpl.MEMO_ROWS)
    summary = doc.tables[1]
    assert [r.cells[0].text for r in summary.rows] == list(tpl.EXECUTIVE_ROWS)
    # A value carries its source under it in the cell; a missing one says so.
    for row in summary.rows:
        assert (
            "Source: synthetic_rhp.pdf" in row.cells[1].text or tpl.UNAVAILABLE in row.cells[1].text
        )
    assert tpl.UNAVAILABLE in summary.rows[9].cells[1].text  # "Underwritten by": not catalogued
    # The recommendation is left to a person, and no AI text is generated when it is off.
    assert "Recommendation: ______________________________" in text
    assert "AURIS does not generate a recommendation" in text
    assert "No reviewed or draft AI-generated analysis for this section." in text
    assert "subject to analyst review\nDRAFT" not in text

    facts = client.get(f"/api/runs/{run_id}/fields?role=canonical&limit=10000").json()
    cited = [f for f in facts if f["evidence_id"]]
    assert cited
    for fact in cited:
        assert f"[{fact['evidence_id']}]" in text, fact["field_key"]
    rules = policy_table(doc)
    assert [row.cells[2].paragraphs[0].text for row in rows_after_header(rules)] == [
        "MANUAL REVIEW"
    ] * 7
    assert all("Source: " in row.cells[2].text for row in rows_after_header(rules))


def policy_table(doc):  # type: ignore[no-untyped-def]
    return next(t for t in doc.tables if t.rows[0].cells[0].text == "Particulars")


def rows_after_header(table):  # type: ignore[no-untyped-def]
    return list(table.rows)[1:]


def test_the_ic_note_limits_table_shows_the_headroom_the_engine_calculated(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    doc = DocxDocument(io.BytesIO(client.get(f"/api/runs/{run_id}/exports/ic-note.docx").content))
    limits = next(t for t in doc.tables if t.rows[0].cells[0].text == "Limits")
    available = {row.cells[0].text: row.cells[4].text for row in limits.rows[1:]}
    # Without an exposure deck in this run there is no headroom: the cell stays for the reviewer.
    assert all(
        text == tpl.REVIEWER_INPUT or "AURIS calculation" in text for text in available.values()
    )


def test_the_pdf_is_the_same_note_with_a_draft_footer_on_every_page(
    client: TestClient, rhp_pdf: bytes
) -> None:
    import pymupdf

    run_id = _completed_run(client, rhp_pdf)
    response = client.get(f"/api/runs/{run_id}/exports/ic-note.pdf")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    assert "SYNTHETIC_DRAFT" in response.headers["content-disposition"]

    pdf = pymupdf.open(stream=response.content, filetype="pdf")
    assert pdf.page_count >= 2
    for number, page in enumerate(pdf, start=1):
        footer = page.get_text()
        assert "DRAFT: not approved" in footer and "SYNTHETIC" in footer
        assert f"Page {number} of {pdf.page_count}" in footer
    # Typeset text uses ligatures (a single character for "ffi"); fold them back for comparison.
    squashed = "".join(
        unicodedata.normalize("NFKC", "".join(page.get_text() for page in pdf)).split()
    )

    # Same note as the Word file: every heading, and every table label, is in the PDF.
    doc = DocxDocument(io.BytesIO(client.get(f"/api/runs/{run_id}/exports/ic-note.docx").content))
    for p in doc.paragraphs:
        if p.style.name.startswith("Heading") and p.text.strip():
            assert "".join(p.text.split()) in squashed, p.text
    for table in doc.tables:
        for row in table.rows:
            label = "".join(row.cells[0].text.split())
            if label:
                assert label[:40] in squashed, row.cells[0].text
    # The recommendation and sign-off blocks stay blank for a person.
    assert (
        "Recommendation" in "".join(p.text for p in doc.paragraphs) or "Recommendation" in squashed
    )


def test_the_pdf_follows_the_same_export_rules_as_the_other_reports(client: TestClient) -> None:
    assert client.get(f"/api/runs/{uuid.uuid4()}/exports/ic-note.pdf").status_code == 404


def test_the_ic_note_explains_why_free_float_and_bank_holding_are_not_available(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    doc = DocxDocument(io.BytesIO(client.get(f"/api/runs/{run_id}/exports/ic-note.docx").content))
    rows = {
        row.cells[0].text: row.cells[1].text
        for table in doc.tables
        for row in table.rows
        if row.cells[0].text in {"R01", "R04", "R05"}
    }
    assert "No post-issue free-float figure is stated in the source documents" in rows["R04"]
    assert "post-offer shareholding table shows [●]" in rows["R04"]
    assert "not in any source document" in rows["R05"]
    assert "proposing analyst supplies them" in rows["R05"]
    # Only the two rules with a known gap carry a note, and neither note invents a figure.
    assert "No post-issue free-float" not in rows["R01"]
    assert not any(ch.isdigit() for ch in tpl.POLICY_INPUT_NOTES["R05"][1])


def test_only_a_completed_run_exports(client: TestClient) -> None:
    missing = client.get(f"/api/runs/{uuid.uuid4()}/exports/ipo-working.xlsx")
    assert missing.status_code == 404


@pytest.mark.parametrize("filename", ["exceptions-compliance.xlsx", "audit.zip"])
def test_review_downloads_require_an_existing_completed_run(
    client: TestClient, filename: str
) -> None:
    with client.app.state.services.session_factory() as db:
        for status, expected in (
            (RunStatus.RUNNING, 409),
            (RunStatus.FAILED, 409),
            (RunStatus.INTERRUPTED, 200),  # drafts are what a reviewer works from
        ):
            run = Run(status=status, thread_id=str(uuid.uuid4()), document_ids=[])
            db.add(run)
            db.commit()
            assert client.get(f"/api/runs/{run.id}/exports/{filename}").status_code == expected
    assert client.get(f"/api/runs/{uuid.uuid4()}/exports/{filename}").status_code == 404


def test_review_report_preserves_unknowns_and_citations(client: TestClient, rhp_pdf: bytes) -> None:
    rid = _completed_run(client, rhp_pdf)
    response = client.get(f"/api/runs/{rid}/exports/exceptions-compliance.xlsx")
    assert response.status_code == 200
    assert "SYNTHETIC_DRAFT" in response.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(response.content))
    for sheet in wb:
        assert "DRAFT" in sheet["A2"].value and "SYNTHETIC" in sheet["A3"].value
        assert sheet.freeze_panes and sheet.auto_filter.ref
    rules = [r for r in wb["Policy checks"].values if str(r[0]).startswith("R0")]
    assert [r[0] for r in rules] == [f"R0{i}" for i in range(1, 8)]
    assert {r[2] for r in rules} == {"MANUAL REVIEW"}
    # The workflow records its calculations (blocked ones included) before review.
    assert "calculation-foundation" in str(list(wb["Calculations"].values))
    exceptions = client.get(f"/api/runs/{rid}/exceptions").json()
    assert exceptions
    rows = list(wb["Exceptions"].values)
    for item in exceptions:
        assert any(
            item["id"] in row and item["kind"] in row and item["status"] in row for row in rows
        )


def test_audit_contains_one_runs_exact_outputs_and_review_history(
    client: TestClient, rhp_pdf: bytes
) -> None:
    rid = _completed_run(client, rhp_pdf)
    run_id = uuid.UUID(rid)
    source = client.get(f"/api/runs/{rid}").json()["manifest"]["documents"][0]
    fact = client.get(f"/api/runs/{rid}/fields?role=canonical").json()[0]
    with client.app.state.services.session_factory() as db:
        other = Run(status=RunStatus.COMPLETED, thread_id=str(uuid.uuid4()), document_ids=[])
        db.add(other)
        db.flush()
        for target, actor in [(other.id, "unrelated"), (run_id, "analyst")]:
            db.add(
                ReviewEvent(
                    run_id=target,
                    actor=actor,
                    action=ReviewAction.CORRECT,
                    target_type="field",
                    target_id=fact["id"],
                    before={"value": "1.00"},
                    after={"value": "2.00"},
                    rationale="=1+2",
                )
            )
        db.add(
            Metric(
                run_id=run_id,
                metric_key="fin.test",
                formula="a / b",
                inputs=[],
                status=MetricStatus.BLOCKED,
                blocked_reason="missing_input",
                engine_version="engine-v1",
            )
        )
        db.add(
            PolicyTest(
                run_id=run_id,
                rule_id="R02",
                rule_version="v3",
                clause="Section 4",
                operator=">",
                threshold="2000",
                actual_value="1500",
                outcome=PolicyOutcome.FAIL,
                explanation="Below threshold",
                evidence_ids=[fact["evidence_id"]],
            )
        )
        db.commit()

    response = client.get(f"/api/runs/{rid}/exports/audit.zip")
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    assert "SYNTHETIC_DRAFT" in response.headers["content-disposition"]
    with ZipFile(io.BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["run_id"] == rid and manifest["synthetic"] and manifest["draft"]
        assert manifest["documents"][0]["sha256"] == source["sha256"]
        assert "storage_key" not in manifest["documents"][0]
        assert "engine-v1" in manifest["versions"]["math"]
        assert "v3" in manifest["versions"]["policy"]["R02"]
        assert set(archive.namelist()) == {
            "manifest.json",
            "review-events.json",
            "lineage.json",
            "ipo-working.xlsx",
            "ic-note.docx",
            "exceptions-compliance.xlsx",
        }
        assert set(manifest["outputs"]) == set(archive.namelist()) - {"manifest.json"}
        for filename, entry in manifest["outputs"].items():
            content = archive.read(filename)
            assert entry["sha256"] == hashlib.sha256(content).hexdigest()
            assert entry["size_bytes"] == len(content)
        events = json.loads(archive.read("review-events.json"))
        assert [e["actor"] for e in events] == ["analyst"]
        assert events[0]["after"] == {"value": "2.00"} and events[0]["before"] == {"value": "1.00"}
        lineage = json.loads(archive.read("lineage.json"))
        stored = next(f for f in lineage["fields"] if f["id"] == fact["id"])
        assert (
            stored["evidence_id"] == fact["evidence_id"]
            and stored["page_number"] == fact["page_number"]
        )
        test_metric = next(m for m in lineage["metrics"] if m["metric_key"] == "fin.test")
        assert test_metric["blocked_reason"] == "missing_input"
        recorded = next(t for t in lineage["policy_tests"] if t["rule_version"] == "v3")
        assert recorded["outcome"] == "fail"
        wb = load_workbook(io.BytesIO(archive.read("exceptions-compliance.xlsx")))
        assert "missing_input" in str(list(wb["Calculations"].values))
        assert f"synthetic_rhp.pdf p.{fact['page_number']}" in str(
            list(wb["Review history"].values)
        )
        assert any(
            c.value == "=1+2" and c.data_type == "s" for row in wb["Review history"] for c in row
        )
        for sheet in (
            wb["Policy checks"],
            load_workbook(io.BytesIO(archive.read("ipo-working.xlsx")))["Policy & Limits"],
        ):
            assert any(
                row[0] == "R02" and row[2] == "FAIL" and "Section 4" in row for row in sheet.values
            )
        note = DocxDocument(io.BytesIO(archive.read("ic-note.docx")))
        outcome = policy_table(note).rows[2].cells[2]
        assert outcome.paragraphs[0].text == "FAIL"
        assert "Source: " in outcome.text


def test_review_report_distinguishes_stale_revisions_from_computed_zero(client: TestClient) -> None:
    with client.app.state.services.session_factory() as db:
        run = Run(status=RunStatus.COMPLETED, thread_id=str(uuid.uuid4()), document_ids=[])
        db.add(run)
        db.flush()
        for status, value in [(MetricStatus.STALE, "123"), (MetricStatus.COMPUTED, "0")]:
            db.add(
                Metric(
                    run_id=run.id,
                    metric_key="fin.test",
                    status=status,
                    value=Decimal(value),
                    unit="percent",
                    formula="a / b",
                    inputs=[],
                    engine_version="v1",
                )
            )
        db.commit()
        rid = run.id
    response = client.get(f"/api/runs/{rid}/exports/exceptions-compliance.xlsx")
    assert response.headers["cache-control"] == "no-store"
    assert "SYNTHETIC" not in response.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(response.content))
    results = {r[1]: r[2] for r in wb["Calculations"].values if r[0] == "fin.test"}
    assert results["stale"] == "STALE"
    assert Decimal(results["computed"].removesuffix(" percent")) == 0


def test_the_ic_note_carries_the_concerns_and_never_reads_an_unchecked_item_as_clean(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    checks = client.get(f"/api/runs/{run_id}/red-flags").json()
    doc = DocxDocument(io.BytesIO(client.get(f"/api/runs/{run_id}/exports/ic-note.docx").content))
    text = [p.text for p in doc.paragraphs]
    start = text.index("Key Concerns and Questions for Management")
    section = text[start : text.index("Annexure 1")]
    assert "not a recommendation" in section[1]
    for check in checks:
        if check["status"] == "flag":
            assert f"Question for management: {check['question']}" in section
            assert all(finding in section for finding in check["findings"])
        elif check["status"] == "not_checked":
            assert f"{check['topic']}: {check['reason']}" in section
    assert any(check["status"] == "not_checked" for check in checks)


def test_a_year_shares_one_column_with_its_closing_balance_sheet() -> None:
    columns = _period_columns(
        ["FY2025", "AS_AT_2025-03-31", "3M_to_2026-06-30", "AS_AT_2026-06-30", "FY2026"]
    )
    assert columns == [
        ("3M to 30 Jun 2026", {"3M_to_2026-06-30", "AS_AT_2026-06-30"}),
        ("FY2026", {"FY2026"}),
        ("FY2025", {"FY2025", "AS_AT_2025-03-31"}),
    ]
