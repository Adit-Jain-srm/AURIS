"""IPO Working workbook (XLSX), draft template: five sheets filled from a run's cited facts."""

from __future__ import annotations

import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from app.exports.data import POLICY_RULES, TEMPLATE_VERSION, ExportData, ExportFact

SHEETS = ("Summary", "Facts", "Financials", "Policy & Limits", "Exceptions & Sources")
_BOLD = Font(bold=True)
_BANNER = Font(bold=True, color="B91C1C")
_HEADER_FILL = PatternFill("solid", fgColor="E5E7EB")
_FACT_COLUMNS = (
    ("Group", 12), ("Field", 34), ("Label", 40), ("Value", 30), ("Unit", 14), ("Period", 22),
    ("Basis", 22), ("Entity", 26), ("Status", 14), ("Source document", 26), ("Page", 6),
    ("Evidence ID", 22), ("Source tier", 10),
)  # fmt: skip


def _banner(ws: Worksheet, data: ExportData, title: str) -> int:
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=14)
    row = 2
    for line in data.labels:
        ws.cell(row=row, column=1, value=line).font = _BANNER
        row += 1
    return row + 1


def _header(ws: Worksheet, row: int, columns: tuple[tuple[str, int], ...]) -> None:
    for col, (name, width) in enumerate(columns, start=1):
        cell = ws.cell(row=row, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
        ws.column_dimensions[cell.column_letter].width = width
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _fact_row(fact: ExportFact) -> list[object]:
    return [
        fact.spec.group, fact.spec.key, fact.spec.label, fact.value, fact.unit, fact.period,
        fact.basis, fact.entity, fact.status, fact.document, fact.page, fact.evidence_id,
        fact.tier,
    ]  # fmt: skip


def _summary(ws: Worksheet, data: ExportData) -> None:
    row = _banner(ws, data, f"IPO Working: {data.issuer}")
    items = [
        ("Run", str(data.run.id)),
        ("Run status", data.run.status.value),
        ("Generated (UTC)", data.generated_at.strftime("%Y-%m-%d %H:%M")),
        ("Template", TEMPLATE_VERSION),
        ("Facts", f"{len(data.facts)} canonical facts, each cited to a page and evidence ID"),
        ("Needs review", str(sum(f.status == "needs_review" for f in data.facts))),
        ("Open exceptions", str(sum(e.status.value == "open" for e in data.exceptions))),
        ("Metrics", "Not computed: the financial engine is not built yet."),
        ("Policy outcomes", "Not evaluated: the policy engine is not built yet."),
        ("Recommendation", "Not part of this workbook: it is owned by the authorised reviewer."),
    ]
    for label, value in items:
        ws.cell(row=row, column=1, value=label).font = _BOLD
        ws.cell(row=row, column=2, value=value)
        row += 1
    row += 1
    ws.cell(row=row, column=1, value="Key figures").font = _BOLD
    row += 1
    for fact in data.facts:
        if fact.spec.section.startswith("IPO Summary") and not fact.entity:
            ws.cell(row=row, column=1, value=fact.spec.label)
            ws.cell(row=row, column=2, value=fact.value)
            ws.cell(row=row, column=3, value=fact.status)
            ws.cell(row=row, column=4, value=fact.citation)
            row += 1
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 60
    ws.column_dimensions["C"].width = 14
    ws.column_dimensions["D"].width = 50


def _facts(ws: Worksheet, data: ExportData) -> None:
    row = _banner(ws, data, "All canonical facts with their sources")
    _header(ws, row, _FACT_COLUMNS)
    for fact in data.facts:
        row += 1
        for col, value in enumerate(_fact_row(fact), start=1):
            ws.cell(row=row, column=col, value=value)


def _financials(ws: Worksheet, data: ExportData) -> None:
    """Restated figures by period: one row per line item, one column per period (INR crore)."""
    row = _banner(ws, data, "Financials (INR crore unless stated): values exactly as extracted")
    facts = [f for f in data.group("financial") if f.period]
    periods = sorted({f.period for f in facts}, key=lambda p: (not p.startswith("FY"), p))
    by_item: dict[str, dict[str, ExportFact]] = defaultdict(dict)
    labels: dict[str, str] = {}
    for fact in facts:
        by_item[fact.spec.key][fact.period] = fact
        labels[fact.spec.key] = fact.spec.label
    columns = (("Line item", 40), *((p, 18) for p in periods), ("Basis", 24), ("Status", 14))
    _header(ws, row, columns)
    for key, cells in by_item.items():
        row += 1
        ws.cell(row=row, column=1, value=labels[key])
        for col, period in enumerate(periods, start=2):
            found = cells.get(period)
            if found is not None:
                value = found.number if found.number is not None else found.value
                ws.cell(row=row, column=col, value=value).alignment = Alignment(horizontal="right")
        sample = next(iter(cells.values()))
        ws.cell(row=row, column=len(periods) + 2, value=sample.basis)
        statuses = {f.status for f in cells.values()}
        ws.cell(row=row, column=len(periods) + 3, value=", ".join(sorted(statuses)))
    row += 2
    ws.cell(
        row=row, column=1, value="Ratios and growth: not computed (financial engine not built)."
    )


def _policy(ws: Worksheet, data: ExportData) -> None:
    row = _banner(ws, data, "Policy tests and exposure limits")
    _header(ws, row, (("Rule", 8), ("Criterion", 52), ("Outcome", 20), ("Open definition", 60)))
    for rule_id, criterion, open_point in POLICY_RULES:
        row += 1
        ws.cell(row=row, column=1, value=rule_id)
        ws.cell(row=row, column=2, value=criterion)
        ws.cell(row=row, column=3, value="NOT EVALUATED")
        ws.cell(row=row, column=4, value=open_point)
    row += 2
    ws.cell(
        row=row, column=1, value="Thresholds read from the uploaded policy (drafts until validated)"
    ).font = _BOLD
    row += 1
    for fact in data.group("policy", "exposure"):
        ws.cell(row=row, column=1, value=fact.spec.key)
        ws.cell(row=row, column=2, value=fact.spec.label)
        ws.cell(row=row, column=3, value=fact.value)
        ws.cell(row=row, column=4, value=f"{fact.status}; {fact.citation}")
        row += 1


def _exceptions(ws: Worksheet, data: ExportData) -> None:
    row = _banner(ws, data, "Exceptions and source documents")
    _header(
        ws,
        row,
        (
            ("Severity", 14),
            ("Kind", 20),
            ("Status", 12),
            ("Field", 32),
            ("Title", 60),
            ("Detail", 90),
        ),
    )
    for exc in data.exceptions:
        row += 1
        values = [
            exc.severity.value,
            exc.kind.value,
            exc.status.value,
            exc.field_key or "",
            exc.title,
            exc.detail,
        ]
        for col, value in enumerate(values, start=1):
            ws.cell(row=row, column=col, value=value)
    row += 2
    ws.cell(row=row, column=1, value="Source documents").font = _BOLD
    row += 1
    for col, name in enumerate(
        ("Type", "File", "SHA-256", "Synthetic", "Confidentiality"), start=1
    ):
        ws.cell(row=row, column=col, value=name).font = _BOLD
    for doc in data.documents:
        row += 1
        values = [
            doc.doc_type.value,
            doc.filename,
            doc.sha256,
            "yes" if doc.is_synthetic else "no",
            doc.confidentiality.value,
        ]
        for col, value in enumerate(values, start=1):
            ws.cell(row=row, column=col, value=value)


def build_workbook(data: ExportData) -> bytes:
    wb = Workbook()
    builders = (_summary, _facts, _financials, _policy, _exceptions)
    for index, (name, build) in enumerate(zip(SHEETS, builders, strict=True)):
        ws = wb.active if index == 0 else wb.create_sheet()
        assert ws is not None
        ws.title = name
        build(ws, data)
    wb.properties.title = f"IPO Working (DRAFT): {data.issuer}"
    wb.properties.keywords = "DRAFT" + (" SYNTHETIC" if data.synthetic else "")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
