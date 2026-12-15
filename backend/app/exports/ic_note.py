"""Investment Committee Note (DOCX), draft skeleton: verified facts with citations, gaps shown.

No narrative is generated: every sentence of substance is a cited fact or a statement of what is
missing. The recommendation section is left for the authorised reviewer.
"""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor

from app.exports.data import POLICY_RULES, TEMPLATE_VERSION, ExportData, ExportFact

# (heading, catalogue groups) in the order an IC Note reads.
SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("1. Issuer", ("issuer", "governance")),
    ("2. The issue", ("issue", "lockin")),
    ("3. Capital structure and shareholding", ("capital",)),
    ("4. Financial performance", ("financial",)),
    ("5. Valuation and market", ("valuation", "market")),
    ("6. Anchor allocation", ("anchor",)),
    ("7. Credit rating and exposure", ("rating", "exposure")),
    ("8. Contingent liabilities and risks", ("contingent", "risk")),
)


def _line(fact: ExportFact) -> str:
    who = f" ({fact.entity})" if fact.entity else ""
    when = f", {fact.period}" if fact.period else ""
    review = " [NEEDS REVIEW]" if fact.status == "needs_review" else ""
    return f"{fact.spec.label}{who}{when}: {fact.value}{review}. Source: {fact.citation}."


def build_ic_note(data: ExportData) -> bytes:
    doc = DocxDocument()
    doc.core_properties.title = f"IC Note (DRAFT): {data.issuer}"
    doc.core_properties.keywords = "DRAFT" + (" SYNTHETIC" if data.synthetic else "")
    doc.add_heading(f"Investment Committee Note: {data.issuer}", level=0)
    for line in data.labels:
        run = doc.add_paragraph().add_run(line)
        run.bold = True
        run.font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)
    meta = doc.add_paragraph()
    meta.add_run(
        f"Run {data.run.id} · generated {data.generated_at:%Y-%m-%d %H:%M} UTC · {TEMPLATE_VERSION}"
    ).font.size = Pt(8)
    doc.add_paragraph(
        "This draft contains no AI-written narrative: each statement below is an extracted fact "
        "with its source page and evidence ID, or a note of what is missing."
    )

    for heading, groups in SECTIONS:
        doc.add_heading(heading, level=1)
        facts = data.group(*groups)
        if not facts:
            doc.add_paragraph("No facts extracted for this section.")
            continue
        for fact in facts:
            doc.add_paragraph(_line(fact), style="List Bullet")
        if heading.startswith("4."):
            doc.add_paragraph(
                "Growth, margins and ratios: not computed (financial engine not built)."
            )
        if heading.startswith("5."):
            doc.add_paragraph(
                "P/E and market capitalisation: not computed (financial engine not built)."
            )

    doc.add_heading("9. Policy compliance", level=1)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("Rule", "Criterion", "Outcome"), strict=True):
        cell.text = text
    for rule_id, criterion, open_point in POLICY_RULES:
        cells = table.add_row().cells
        cells[0].text = rule_id
        cells[1].text = f"{criterion} (open: {open_point})"
        cells[2].text = "NOT EVALUATED"

    doc.add_heading("10. Open exceptions", level=1)
    open_items = [
        e
        for e in data.exceptions
        if e.status.value == "open" and e.severity.value in {"blocking", "critical"}
    ]
    if not open_items:
        doc.add_paragraph("No blocking or critical exceptions are open.")
    for exc in open_items:
        doc.add_paragraph(
            f"[{exc.severity.value.upper()}] {exc.title}: {exc.detail}", style="List Bullet"
        )

    doc.add_heading("11. Recommendation (to be completed by the authorised reviewer)", level=1)
    doc.add_paragraph("Recommendation: ______________________________")
    doc.add_paragraph("Rationale: ______________________________")
    doc.add_paragraph("Reviewer (maker): ____________________   Date: __________")
    doc.add_paragraph("Approver (checker): ____________________   Date: __________")

    doc.add_heading("Sources", level=1)
    for source in data.documents:
        flag = " (SYNTHETIC)" if source.is_synthetic else ""
        doc.add_paragraph(
            f"{source.filename}{flag}: {source.doc_type.value}, SHA-256 {source.sha256}",
            style="List Bullet",
        )

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
