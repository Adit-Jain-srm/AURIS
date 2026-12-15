"""Draft export templates: the IPO Working workbook and the IC Note, from a run's cited facts."""

from __future__ import annotations

import io
import uuid

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.exports.workbook import SHEETS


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


def test_the_workbook_has_five_sheets_of_cited_facts_and_says_what_it_is(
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
    assert outcomes == ["NOT EVALUATED"] * 7  # an unresolved rule never passes


def test_the_ic_note_cites_every_fact_and_leaves_the_recommendation_to_a_person(
    client: TestClient, rhp_pdf: bytes
) -> None:
    run_id = _completed_run(client, rhp_pdf)
    response = client.get(f"/api/runs/{run_id}/exports/ic-note.docx")
    assert response.status_code == 200, response.text
    doc = DocxDocument(io.BytesIO(response.content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "DRAFT: not approved" in text and "SYNTHETIC" in text
    assert "no AI-written narrative" in text
    headings = [
        p.text for p in doc.paragraphs if p.style is not None and p.style.name.startswith("Heading")
    ]
    assert "11. Recommendation (to be completed by the authorised reviewer)" in headings
    assert "Recommendation: ______________________________" in text

    facts = client.get(f"/api/runs/{run_id}/fields?role=canonical&limit=10000").json()
    cited = [f for f in facts if f["evidence_id"]]
    assert cited
    for fact in cited:
        assert f"[{fact['evidence_id']}]" in text, fact["field_key"]
    rules = doc.tables[0]
    assert [row.cells[2].text for row in rows_after_header(rules)] == ["NOT EVALUATED"] * 7


def rows_after_header(table):  # type: ignore[no-untyped-def]
    return list(table.rows)[1:]


def test_only_a_completed_run_exports(client: TestClient) -> None:
    missing = client.get(f"/api/runs/{uuid.uuid4()}/exports/ipo-working.xlsx")
    assert missing.status_code == 404
