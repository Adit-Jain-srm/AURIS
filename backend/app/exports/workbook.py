"""IPO Working workbook (XLSX), draft template: five sheets filled from a run's cited facts."""

from __future__ import annotations

import io
import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from app.exports.data import (
    ALLOCATION,
    CONCENTRATION,
    TEMPLATE_VERSION,
    ExportData,
    ExportFact,
    metric_display,
    metric_formula,
    uses_v1_formula,
)
from app.models import MetricStatus

SHEETS = ("Summary", "Facts", "Financials", "Policy & Limits", "Exceptions & Sources")
INVESTOR = "anchor.investor_shares"
PRICE = "anchor.allocation_price"
TOTAL = "anchor.total_shares"
_BOLD = Font(bold=True)
_BANNER = Font(bold=True, color="B91C1C")
_HEADER_FILL = PatternFill("solid", fgColor="E5E7EB")
_FACT_COLUMNS = (
    ("Group", 12), ("Field", 34), ("Label", 40), ("Value", 30), ("Unit", 14), ("Period", 22),
    ("Basis", 22), ("Entity", 26), ("Status", 14), ("Source document", 26), ("Page", 6),
    ("Evidence ID", 22), ("Source tier", 10), ("Numeric input", 22),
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
    ws.freeze_panes = f"A{row + 1}"


def _excel_number(value: Decimal | None) -> Decimal | None:
    # Excel stores only 15 significant digits. Keep exact strings in the source
    # column and do not compare values that would be rounded on import.
    if value is None or not value.is_finite() or not -307 <= value.adjusted() <= 307:
        return None
    return value if len(value.as_tuple().digits) <= 15 else None


def _fact_row(fact: ExportFact) -> list[object]:
    return [
        fact.spec.group, fact.spec.key, fact.spec.label, fact.value, fact.unit, fact.period,
        fact.basis, fact.entity, fact.status, fact.document, fact.page, fact.evidence_id,
        fact.tier, _excel_number(fact.number) if fact.status == "valid" else None,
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
        ("Calculation records", len(data.metrics) or "No calculations recorded"),
        ("Policy evaluations", len(data.policy_tests) or "NOT EVALUATED"),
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
    ws.cell(row=row, column=1, value="System calculations").font = _BOLD
    if not data.metrics:
        ws.cell(row=row + 1, column=1, value="No calculations recorded")
    for metric in data.metrics:
        ws.append(
            [
                metric.metric_key,
                metric_display(metric),
                metric_formula(metric),
                metric.blocked_reason,
                str(metric.id),
            ]
        )


def _policy(ws: Worksheet, data: ExportData) -> None:
    _policy_checks(ws, data)
    row = ws.max_row + 2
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


_GROWTH_FIELDS = {
    "financial.revenue_growth": "fin.revenue_from_operations",
    "financial.pat_growth": "fin.pat",
}


def _comparison(key: str, refs: dict[str, list[str]]) -> str | None:
    """Only interpolate cell addresses generated here, never source text or formula IDs."""

    def one(name: str) -> str:
        cells = refs.get(name, [])
        if len(cells) != 1:
            raise KeyError(name)
        return cells[0]

    def pair(name: str) -> tuple[str, str]:
        # Two facts of one field, oldest first (the caller orders them by period end).
        cells = refs.get(name, [])
        if len(cells) != 2:
            raise KeyError(name)
        return cells[0], cells[1]

    try:
        if key in _GROWTH_FIELDS:
            before, after = pair(_GROWTH_FIELDS[key])
            return f"=ROUND(({after}-{before})/{before}*100,2)"
        if key == "financial.pat_margin_total_income":
            return f"=ROUND({one('fin.pat')}*100/{one('fin.total_income')},2)"
        if key == "financial.roe_average_equity":
            opening, closing = pair("fin.total_equity")
            return f"=ROUND({one('fin.pat')}*100/(({opening}+{closing})/2),2)"
        if key == "financial.debt_to_equity":
            debt = f"{one('fin.borrowings_long_term')}+{one('fin.borrowings_short_term')}"
            return f"=ROUND(({debt})/{one('fin.total_equity')},2)"
        if key == CONCENTRATION and 0 < len(refs.get(INVESTOR, [])) <= 255:
            return f"=ROUND(MAX({','.join(refs[INVESTOR])})*100/{one(TOTAL)},2)"
        if key == ALLOCATION:
            return f"=ROUND({one(TOTAL)}*{one(PRICE)}/10000000,2)"
        if key == "capital.post_issue_shares":
            return f"={one('capital.pre_offer_shares')}+{one('issue.fresh_issue_shares')}"
        for suffix, price in (("floor", "issue.price_band_low"), ("cap", "issue.price_band_high")):
            if key == f"valuation.post_issue_market_cap_{suffix}":
                return f"=ROUND({one('capital.post_offer_shares')}*{one(price)}/10000000,2)"
            if key == f"valuation.pe_{suffix}_diluted":
                return f"=ROUND({one(price)}/{one('fin.eps_diluted')},2)"
    except KeyError:
        return None
    return None


def _checks(wb: Workbook, data: ExportData) -> dict[str, str]:
    """Independent spreadsheet checks of recorded Decimal results in the draft."""
    ws = wb["Financials"]
    if not data.metrics:
        return {}
    ws.append([])
    ws.append(["Independent checks · fresh results only"])
    ws.append(["Metric", "Recorded", "Excel check", "Difference", "Unit"])
    for cell in ws[ws.max_row]:
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    for col in "BCDE":
        ws.column_dimensions[col].width = max(ws.column_dimensions[col].width, 19)
    sources: dict[tuple[str, str, str, Decimal], list[str]] = defaultdict(list)
    for row in wb["Facts"].iter_rows(min_row=2):
        if isinstance(row[13].value, Decimal) and row[11].value:
            identity = (str(row[1].value), str(row[11].value), str(row[4].value), row[13].value)
            sources[identity].append(f"Facts!N{row[13].row}")
    formulas: dict[str, str] = {}
    for m in data.metrics:
        if (
            m.status != MetricStatus.COMPUTED
            or m.freshness_status != "fresh"
            or m.exact_value is None
        ):
            continue
        recorded = _excel_number(Decimal(m.exact_value))
        refs: dict[str, list[str]] = defaultdict(list)
        # Oldest period first, so a growth check reads (later - earlier) / earlier.
        for source in sorted(
            m.inputs, key=lambda item: (item.get("period") or {}).get("end") or ""
        ):
            key = source.get("field_key", "")
            if not source.get("normalized_value"):
                break
            identity = (
                key,
                source.get("evidence_id", ""),
                source.get("normalized_unit", ""),
                Decimal(source["normalized_value"]),
            )
            match = sources.get(identity, [])
            if len(match) != 1:
                break
            refs[key].append(match[0])
        else:
            formula = _comparison(m.metric_key, refs) if uses_v1_formula(m) else None
            if formula and recorded is not None:
                ws.append([m.metric_key, recorded, None, None, m.unit])
                r = ws.max_row
                formulas[f"C{r}"] = formula
                formulas[f"D{r}"] = f"=ROUND(C{r}-B{r},10)"
                continue
        ws.append([m.metric_key, metric_display(m), "No Excel check"])
    return formulas


def _save(wb: Workbook, checks: dict[str, str] | None = None) -> bytes:
    # Source text, file names and reviewer input are data, even when they begin with "=".
    for sheet in wb:
        for row in sheet:
            for cell in row:
                if cell.data_type in {"f", "e"}:
                    cell.data_type = "s"
    for cell_name, formula in (checks or {}).items():
        wb["Financials"][cell_name] = formula
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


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
    return _save(wb, _checks(wb, data))


def _timestamp(value: datetime | None) -> str | None:
    # SQLite returns naive UTC, PostgreSQL returns aware timestamps.
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _table(
    ws: Worksheet,
    data: ExportData,
    title: str,
    columns: tuple[tuple[str, int], ...],
    rows: Iterable[list[object]],
    empty: str,
) -> None:
    header = _banner(ws, data, title)
    ws.cell(header - 1, 1, f"Run {data.run.id}  ·  {data.generated_at:%Y-%m-%d %H:%M} UTC")
    _header(ws, header, columns)
    for values in rows:
        ws.append(values)
    if ws.max_row == header:
        ws.append([empty])
    end = ws.cell(header, len(columns)).column_letter
    ws.auto_filter.ref = f"A{header}:{end}{ws.max_row}"
    for row in ws.iter_rows(min_row=header + 1, max_col=len(columns)):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.sheet_view.showGridLines = False


def _policy_checks(ws: Worksheet, data: ExportData) -> None:
    def rows() -> Iterable[list[object]]:
        for row in data.policy_rows:
            test = row.result
            values = [row.rule_id, row.criterion, row.outcome]
            if test:
                yield [
                    *values,
                    test.operator,
                    test.threshold,
                    test.actual_value or "Unavailable",
                    test.explanation,
                    test.rule_version,
                    ", ".join(test.evidence_ids),
                    ", ".join(test.metric_ids),
                    _timestamp(test.evaluated_at),
                    str(test.id),
                ]
            else:
                yield [*values, None, None, "Unavailable", "No evaluation recorded for this run"]

    _table(
        ws,
        data,
        "Policy checks and exposure limits",
        (
            ("Rule", 14),
            ("Clause or pending criterion", 54),
            ("Outcome", 21),
            ("Operator", 12),
            ("Threshold", 18),
            ("Actual", 18),
            ("Explanation", 54),
            ("Version", 18),
            ("Evidence IDs", 38),
            ("Metric IDs", 38),
            ("Evaluated (UTC)", 30),
            ("Test ID", 38),
        ),
        rows(),
        "No policy checks recorded",
    )


def build_review_report(data: ExportData) -> bytes:
    """A filterable record of exceptions, calculation health and all policy evaluations."""
    documents = {d.id: d for d in data.documents}
    source_by_field: dict[str, str] = {}
    for field in data.fields:
        doc = documents.get(field.document_id) if field.document_id else None
        if doc:
            page = f" p.{field.page_number}" if field.page_number else ""
            version = f" ({doc.version_label})" if doc.version_label else ""
            source_by_field[str(field.id)] = f"{doc.filename}{version}{page}"

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Exceptions"
    _table(
        ws,
        data,
        "Exceptions and resolutions",
        (
            ("Severity", 17),
            ("Kind", 24),
            ("Status", 14),
            ("Field", 35),
            ("Title", 45),
            ("Detail", 66),
            ("Source pages", 45),
            ("Evidence IDs", 38),
            ("Candidate IDs", 38),
            ("Exception ID", 38),
            ("Raised (UTC)", 30),
            ("Resolved (UTC)", 30),
        ),
        (
            [
                e.severity.value,
                e.kind.value,
                e.status.value,
                e.field_key,
                e.title,
                e.detail,
                "\n".join(
                    dict.fromkeys(
                        source_by_field[i] for i in e.candidate_ids if i in source_by_field
                    )
                ),
                ", ".join(e.evidence_ids),
                ", ".join(e.candidate_ids),
                str(e.id),
                _timestamp(e.created_at),
                _timestamp(e.resolved_at),
            ]
            for e in data.exceptions
        ),
        "No exceptions recorded",
    )
    _table(
        wb.create_sheet("Calculations"),
        data,
        "Recorded calculations and blocked inputs",
        (
            ("Metric", 40),
            ("Status", 20),
            ("Result", 28),
            ("Reason", 43),
            ("Formula", 42),
            ("Engine", 20),
            ("Inputs", 68),
            ("Metric ID", 38),
            ("Computed (UTC)", 30),
        ),
        (
            [
                m.metric_key,
                m.status.value,
                metric_display(m),
                m.blocked_reason,
                metric_formula(m),
                m.engine_version,
                json.dumps(m.inputs, ensure_ascii=False),
                str(m.id),
                _timestamp(m.computed_at),
            ]
            for m in data.metrics
        ),
        "No calculations recorded",
    )
    _policy_checks(wb.create_sheet("Policy checks"), data)
    _table(
        wb.create_sheet("Review history"),
        data,
        "Recorded review actions",
        (
            ("Time (UTC)", 30),
            ("Reviewer", 24),
            ("Action", 16),
            ("Target", 18),
            ("Target ID", 38),
            ("Source page", 45),
            ("Before", 42),
            ("After", 42),
            ("Rationale", 54),
            ("Exception ID", 38),
            ("Event ID", 38),
        ),
        (
            [
                _timestamp(e.created_at),
                e.actor,
                e.action.value,
                e.target_type,
                e.target_id,
                source_by_field.get(e.target_id),
                json.dumps(e.before, ensure_ascii=False) if e.before is not None else None,
                json.dumps(e.after, ensure_ascii=False) if e.after is not None else None,
                e.rationale,
                str(e.exception_id) if e.exception_id else None,
                str(e.id),
            ]
            for e in data.events
        ),
        "No review actions recorded",
    )
    return _save(wb)
