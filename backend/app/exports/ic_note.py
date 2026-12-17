"""Investment Committee Note (DOCX), draft skeleton: verified facts with citations, gaps shown.

No narrative is generated: every sentence of substance is a cited fact or a statement of what is
missing. The recommendation section is left for the authorised reviewer.
"""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor

from app.exports.data import (
    ALLOCATION,
    CONCENTRATION,
    TEMPLATE_VERSION,
    ExportData,
    ExportFact,
    metric_display,
    metric_formula,
)
from app.models import MetricStatus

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
        "This draft contains no AI-written narrative. It lists cited facts, recorded calculations and remaining gaps. "
        "Use the audit package to inspect each calculation's inputs."
    )

    for heading, groups in SECTIONS:
        doc.add_heading(heading, level=1)
        facts = data.group(*groups)
        if groups == ("anchor",):
            for metric in data.metrics:
                if (
                    metric.metric_key not in {ALLOCATION, CONCENTRATION}
                    or metric.status == MetricStatus.STALE
                    or metric.freshness_status != "fresh"
                ):
                    continue
                reason = f" ({metric.blocked_reason})" if metric.blocked_reason else ""
                doc.add_paragraph(
                    f"System calculation · {metric_formula(metric)} = {metric_display(metric)}{reason}"
                )
        if not facts:
            doc.add_paragraph("No facts extracted for this section.")
            continue
        for fact in facts:
            doc.add_paragraph(_line(fact), style="List Bullet")
        if heading.startswith("5.") and not data.metrics:
            doc.add_paragraph("No calculations recorded for this run.")

    if data.metrics:
        doc.add_heading("System calculations", level=1)
        for metric in data.metrics:
            doc.add_paragraph(
                f"{metric.metric_key}  {metric_display(metric)}  ·  {metric.formula} "
                f"({metric.engine_version})  ·  {metric.id}  {metric.blocked_reason or ''}",
                style="List Bullet",
            )

    doc.add_heading("9. Policy compliance", level=1)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("Rule", "Criterion", "Outcome"), strict=True):
        cell.text = text
    for row in data.policy_rows:
        cells = table.add_row().cells
        cells[0].text = row.rule_id
        cells[1].text = row.criterion
        if row.result:
            test = row.result
            cells[1].add_paragraph(
                f"{test.rule_version} · {test.actual_value or 'Unavailable'} "
                f"{test.operator} {test.threshold}\n{test.explanation}\n"
                + ", ".join(test.evidence_ids)
            )
        cells[2].text = row.outcome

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
