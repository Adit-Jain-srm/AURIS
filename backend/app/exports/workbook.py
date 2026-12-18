"""IPO Working workbook (XLSX) in the approved layout, filled from a run's cited facts.

The first two sheets follow the bank's sample ("IPO Summary", "IPO working"): the same labels,
with extracted facts in column B, spreadsheet formulas for what the sample derives, and yellow
reviewer-input cells for what no source gives (proposal amount, funding rates, scenarios).
Columns C-E say what each value is and where it came from. Supporting sheets follow.
"""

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

from app.exports import templates as tpl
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

SHEETS = tpl.SHEETS
Formulas = dict[str, dict[str, str]]  # sheet -> cell -> formula (written after sanitising)
INVESTOR = "anchor.investor_shares"
PRICE = "anchor.allocation_price"
TOTAL = "anchor.total_shares"
_BOLD = Font(bold=True)
_BANNER = Font(bold=True, color="B91C1C")
_HEADER_FILL = PatternFill("solid", fgColor="E5E7EB")
_INPUT_FILL = PatternFill("solid", fgColor="FEF3C7")
_CALC_FONT = Font(color="1D4ED8")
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
        for scope, limit_key in (
            ("internal", "exposure.limit_internal_pct_networth"),
            ("regulatory", "exposure.limit_regulatory_pct_networth"),
        ):
            used = "exposure.utilisation_pct_networth"
            if key == f"exposure.headroom_{scope}_pct":
                return f"=ROUND({one(limit_key)}-{one(used)},2)"
            if key == f"exposure.headroom_{scope}_crore":
                total = one("exposure.capital_market_total")
                return f"=ROUND({total}*({one(limit_key)}-{one(used)})/{one(used)},2)"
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


def _checks(wb: Workbook, data: ExportData) -> Formulas:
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
    return {"Financials": formulas}


def _save(wb: Workbook, formulas: Formulas | None = None) -> bytes:
    # Source text, file names and reviewer input are data, even when they begin with "=".
    for sheet in wb:
        for row in sheet:
            for cell in row:
                if cell.data_type in {"f", "e"}:
                    cell.data_type = "s"
    for sheet, cells in (formulas or {}).items():
        for cell_name, formula in cells.items():
            wb[sheet][cell_name] = formula
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------- approved layout

_KIND = {
    "fact": "Extracted fact",
    "calc": "Spreadsheet formula",
    "input": tpl.REVIEWER_INPUT,
    "none": tpl.UNAVAILABLE,
}


def _num(*refs: str) -> str:
    return "AND(" + ",".join(f"ISNUMBER({r})" for r in refs) + ")"


def _guarded(expr: str, refs: dict[str, str]) -> str:
    """A formula that stays blank until every input it uses is a number."""
    used = sorted({k for k in refs if "{" + k + "}" in expr})
    body = expr.format(**refs)
    return f'=IFERROR(IF({_num(*(refs[k] for k in used))},{body},""),"")'


def _fact_value(fact: ExportFact) -> object:
    if fact.status != "valid":
        return f"{fact.value} [{fact.status.replace('_', ' ').upper()}]"
    number = _excel_number(fact.number) if fact.number is not None else None
    return number if number is not None else fact.value


def _describe(ws: Worksheet, row: int, kind: str, fact: ExportFact | None, note: str = "") -> None:
    if fact is not None:
        ws.cell(row=row, column=3, value=" ".join(filter(None, (fact.unit, fact.period))))
        status = _KIND["fact"] + (" (NEEDS REVIEW)" if fact.status == "needs_review" else "")
        ws.cell(row=row, column=4, value=status)
        ws.cell(row=row, column=5, value=fact.citation)
        return
    ws.cell(row=row, column=4, value=note or _KIND[kind])
    if kind == "input":
        ws.cell(row=row, column=2).fill = _INPUT_FILL


def _ipo_summary(ws: Worksheet, data: ExportData, formulas: Formulas) -> dict[str, str]:
    """The sample's IPO Summary: facts, formulas and reviewer inputs, each labelled."""
    cells: dict[str, str] = {}
    sheet = formulas.setdefault(ws.title, {})
    start = _banner(ws, data, f"IPO Summary: {data.issuer}")
    _header(ws, start, (("Particulars", 44), ("Value", 22), ("Unit / period", 22),
                        ("What this is", 30), ("Source", 48), ("", 14)))  # fmt: skip
    eps = data.pe_eps
    eps_label = "EPS Annualized For " + (eps.period if eps and eps.period else "latest year")
    main: list[tuple[str, str, str, object]] = [
        ("company", "Company", "fact", data.fact("issuer.name")),
        ("symbol", "Symbol", "input", None),
        ("issue_size", "Issue Size (In Crs)", "fact", data.fact("issue.offer_size_cap")),
        ("issue_size_calc", "Issue Size (In Crs): total offer shares × Upper Band", "calc",
         "ROUND({total_shares}*{upper}/10000000,2)"),
        ("fresh", "Fresh Issue (In Crs)", "calc", "ROUND({fresh_shares}*{upper}/10000000,2)"),
        ("ofs", "OFS (In Crs)", "calc", "ROUND({ofs_shares}*{upper}/10000000,2)"),
        ("employee_discount", "Employee Discount", "fact", data.fact("issue.employee_discount")),
        ("open", "Issue Opening Day", "fact", data.fact("issue.date_open")),
        ("close", "Issue Closing Day", "fact", data.fact("issue.date_close")),
        ("listing", "Lisiting Date", "input", None),
        ("days", "Money Blocked for No. of Days", "input", None),
        ("lower", "Lower Band", "fact", data.fact("issue.price_band_low")),
        ("upper", "Upper Band", "fact", data.fact("issue.price_band_high")),
        ("eps", eps_label, "fact", eps),
        ("pe_upper", "P/E at Upper Band", "calc", "ROUND({upper}/{eps},2)"),
        ("pe_lower", "P/E at Lower Band", "calc", "ROUND({lower}/{eps},2)"),
        ("fv", "Face Value", "fact", data.fact("issue.face_value")),
        ("lot", "Lot Size", "fact", data.fact("issue.lot_size")),
        ("gmp", "Grey Market Premium", "input", None),
        ("networth", "Networth", "fact", data.latest("fin.total_equity")),
        ("ptb", "Price to Book", "calc", "ROUND({mcap}/{networth},2)"),
        ("mcap", "Market Cap (Post Issue Market Cap (In Crs) at Upper Band)", "calc",
         "ROUND({post_shares}*{upper}/10000000,2)"),
        ("full_book_title", "Full Book Calculation", "heading", None),
        ("pre_shares", "Pre Issue Equity Shares", "fact", data.fact("capital.pre_offer_shares")),
        ("post_shares", "Post Issue Equity Shares", "fact", data.fact("capital.post_offer_shares")),
        ("pre_capital", "Pre issue Share Capital (In Crs)", "calc",
         "ROUND({pre_shares}*{fv}/10000000,2)"),
        ("post_capital", "Post issue Share Capital (In Crs)", "calc",
         "ROUND({post_shares}*{fv}/10000000,2)"),
        ("mcap_upper", "Post Issue Market Cap (In Crs)", "calc",
         "ROUND({post_shares}*{upper}/10000000,2)"),
        ("mcap_lower", "Post Issue Market Cap (In Crs) at Lower Band", "calc",
         "ROUND({post_shares}*{lower}/10000000,2)"),
        ("full_book", "Full Book Size (In Crs)", "calc", "{issue_size_calc}"),
        ("free_float_shares", "Post-issue free float (shares)", "fact",
         data.fact("holding.free_float_shares")),
        ("free_float", "Free Float of Equity Shares (% of post issue)", "calc",
         "ROUND({free_float_shares}*100/{post_shares},2)"),
        ("promoter_pre", "Shareholding of Promoters, Pre Issue (%)", "fact",
         data.fact("holding.promoter_pre_pct")),
        ("public_pre", "Shareholding of Public, Pre Issue (%)", "fact",
         data.fact("holding.public_pre_pct")),
    ]  # fmt: skip
    categories = (
        ("QIB", "issue.qib_shares"), ("Anchor", "issue.anchor_shares"), ("NIB", "issue.nib_shares"),
        (tpl.SUMMARY_CATEGORIES[3], "issue.nib_large_shares"),
        (tpl.SUMMARY_CATEGORIES[4], "issue.nib_small_shares"),
        ("Retail", "issue.retail_shares"), ("Employee", "issue.employee_reservation_shares"),
    )  # fmt: skip
    extra = (
        ("total_shares", "Total offer (shares)", "issue.total_shares"),
        ("fresh_shares", "Fresh issue (shares)", "issue.fresh_issue_shares"),
        ("ofs_shares", "Offer for Sale (shares)", "issue.ofs_shares"),
    )
    # Lay out every row first, so formulas can point to rows further down.
    row = start + 1
    for key, *_ in main:
        cells[key] = f"B{row}"
        row += 1
    cat_title = row + 1
    row = cat_title + 2
    for label, _ in categories:
        cells[label] = f"B{row}"
        row += 1
    for key, *_ in extra:
        cells[key] = f"B{row}"
        row += 1

    for key, label, kind, payload in main:
        r = int(cells[key][1:])
        ws.cell(row=r, column=1, value=label)
        if kind == "heading":
            ws.cell(row=r, column=1).font = _BOLD
        elif kind == "fact":
            fact = payload if isinstance(payload, ExportFact) else None
            if fact is None:
                _describe(ws, r, "none", None)
            else:
                ws.cell(row=r, column=2, value=_fact_value(fact))
                _describe(ws, r, kind, fact)
        elif kind == "calc":
            if key in {"pe_upper", "pe_lower"}:
                side = "cap" if key == "pe_upper" else "floor"
                price = data.fact(f"issue.price_band_{'high' if key == 'pe_upper' else 'low'}")
                inputs = data.metric_facts(f"valuation.pe_{side}_diluted")
                if eps not in inputs or price not in inputs:
                    _describe(ws, r, "none", None, "P/E unavailable. Check the Financials sheet.")
                    continue
            sheet[cells[key]] = _guarded(str(payload), cells)
            ws.cell(row=r, column=2).font = _CALC_FONT
            _describe(ws, r, kind, None, f"{_KIND['calc']}: {payload}")
        else:
            _describe(ws, r, kind, None)

    ws.cell(row=cat_title, column=1, value="Offer allocation").font = _BOLD
    for col, name in enumerate((*tpl.CATEGORY_COLUMNS, "Source"), start=1):
        cell = ws.cell(row=cat_title + 1, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    for label, key in categories:
        r = int(cells[label][1:])
        ws.cell(row=r, column=1, value=label)
        fact = data.fact(key)
        if fact is None:
            ws.cell(row=r, column=5, value=tpl.UNAVAILABLE)
            continue
        ws.cell(row=r, column=2, value=_fact_value(fact))
        sheet[f"C{r}"] = _guarded("ROUND({this}*100/{total_shares},2)", {**cells, "this": f"B{r}"})
        sheet[f"D{r}"] = _guarded("ROUND({this}*{upper}/10000000,2)", {**cells, "this": f"B{r}"})
        ws.cell(row=r, column=5, value=fact.citation)
    for key, label, spec_key in extra:
        r = int(cells[key][1:])
        ws.cell(row=r, column=1, value=label)
        fact = data.fact(spec_key)
        if fact is None:
            ws.cell(row=r, column=5, value=tpl.UNAVAILABLE)
        else:
            ws.cell(row=r, column=2, value=_fact_value(fact))
            ws.cell(row=r, column=5, value=fact.citation)
    r += 2
    ws.cell(row=r, column=1, value="Investment Policy guidelines").font = _BOLD
    r += 1
    for col, name in enumerate((*tpl.POLICY_COLUMNS, data.issuer, "Outcome"), start=1):
        cell = ws.cell(row=r, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    for policy in data.policy_rows:
        r += 1
        ws.cell(row=r, column=1, value=policy.rule_id)
        ws.cell(row=r, column=2, value=policy.criterion)
        actual = policy.result.actual_value if policy.result else None
        ws.cell(row=r, column=3, value=actual or "Unavailable")
        ws.cell(row=r, column=4, value=policy.outcome)

    r += 2
    ws.cell(row=r, column=1, value="Limits").font = _BOLD
    r += 1
    for col, name in enumerate(tpl.LIMIT_COLUMNS, start=1):
        cell = ws.cell(row=r, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    current = data.fact("exposure.capital_market_total")
    limits = [
        f
        for k in ("exposure.limit_regulatory_pct_networth", "exposure.limit_internal_pct_networth")
        for f in data.facts_for(k)
    ]
    limit_rows: list[ExportFact | None] = list(limits) or [None]
    limit_start = r + 1
    for fact in limit_rows:
        r += 1
        ws.cell(row=r, column=1, value=fact.spec.label if fact else "Capital market exposure")
        ws.cell(
            row=r, column=2, value=f"{fact.value} ({fact.citation})" if fact else tpl.UNAVAILABLE
        )
        ws.cell(row=r, column=3).fill = _INPUT_FILL
        if current is not None:
            ws.cell(row=r, column=4, value=_fact_value(current))
        sheet[f"E{r}"] = _guarded("ROUND({amt}-{cur},2)", {"amt": f"C{r}", "cur": f"D{r}"})
    limit_end = r
    r += 1
    ws.cell(row=r, column=1, value="Amt (In Crs): reviewer input. Current exposure: "
            + (current.citation if current else tpl.UNAVAILABLE)).font = Font(italic=True)  # fmt: skip

    app_title = r + 2
    cells["proposal"] = f"B{app_title + 1}"
    for limit_row in range(limit_start, limit_end + 1):
        sheet[f"F{limit_row}"] = _guarded("{proposal}", cells)
    ws.cell(row=app_title, column=1, value="Application").font = _BOLD
    r = app_title + 1
    ws.cell(row=r, column=1, value="Present Investment proposal (In Crs)")
    _describe(ws, r, "input", None)
    r += 1
    for col, name in enumerate(("Expected Subscription Times", "Expected Allotment (In Crs)"), 1):
        cell = ws.cell(row=r, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    for times in tpl.APPLICATION_TIMES:
        r += 1
        ws.cell(row=r, column=1, value=times).fill = _INPUT_FILL
        sheet[f"B{r}"] = _guarded("ROUND({proposal}/{times},2)", {**cells, "times": f"A{r}"})
        ws.cell(row=r, column=4, value="Scenario (editable) and formula")

    return {key: f"'{ws.title}'!${ref[0]}${ref[1:]}" for key, ref in cells.items()}


def _ipo_working(
    ws: Worksheet, data: ExportData, summary: dict[str, str], formulas: Formulas
) -> None:
    """The sample's IPO working: application scenarios from reviewer inputs and IPO Summary."""
    sheet = formulas.setdefault(ws.title, {})
    start = _banner(ws, data, f"IPO working: {data.issuer}")
    ws.cell(row=start, column=1, value="Work-Sheet: ").font = _BOLD
    sheet[f"B{start}"] = f'=IF(ISBLANK({summary["company"]}),"",{summary["company"]})'
    rows: list[tuple[str, str, str, str]] = [
        ("appln", "Appln for (In Crs)", "calc", _guarded("{proposal}", summary)),
        ("price", "Issue Price (Upper Band)", "calc", _guarded("{upper}", summary)),
        ("lot", "Lot Size", "calc", _guarded("{lot}", summary)),
        ("margin", "Bid Margin (%)", "input", ""),
        ("treps", "Cost of Borrowing through TREPS (% p.a.)", "input", ""),
        ("fd", "Less  Interest Rate of Bank FD for 7 days (% p.a.)", "input", ""),
        ("days", "Time to Listing (days)", "calc", _guarded("{days}", summary)),
        ("premium", "Expected Listing Premium (% of Issue Price)", "input", ""),
        ("cof", "Cost of Funds (In Crs)", "calc", ""),
    ]
    refs: dict[str, str] = {}
    for offset, (key, *_rest) in enumerate(rows, start=1):
        refs[key] = f"B{start + offset}"
    for key, label, kind, formula in rows:
        r = int(refs[key][1:])
        ws.cell(row=r, column=1, value=label)
        if kind == "input":
            _describe(ws, r, "input", None)
            continue
        sheet[refs[key]] = formula or _guarded(
            "ROUND({appln}*{margin}/100*({treps}-{fd})/100*{days}/365,4)", refs
        )
        ws.cell(row=r, column=2).font = _CALC_FONT
        _describe(ws, r, "calc", None, "From IPO Summary" if formula else _KIND["calc"])
    ws.column_dimensions["A"].width = 46
    for letter in "BCDEFG":
        ws.column_dimensions[letter].width = 22
    r = start + len(rows) + 2
    headers = ("Expected Subscription Times", "Pro Rata Allot. (Amt)",
               "Pro Rata Allot. (No of Shares)", "Expected Listing Premium",
               "Expected Return", "Expected Return (Net of cost)", "% Return(Annld.)")  # fmt: skip
    for col, name in enumerate(headers, start=1):
        cell = ws.cell(row=r, column=col, value=name)
        cell.font, cell.fill = _BOLD, _HEADER_FILL
    for times in tpl.SCENARIO_TIMES:
        r += 1
        ws.cell(row=r, column=1, value=times).fill = _INPUT_FILL
        row_refs = {**refs, "times": f"A{r}", "amt": f"B{r}", "shares": f"C{r}",
                    "prem": f"D{r}", "ret": f"E{r}", "net": f"F{r}"}  # fmt: skip
        sheet[f"B{r}"] = _guarded("ROUND({appln}/{times},4)", row_refs)
        sheet[f"C{r}"] = _guarded("ROUNDDOWN({amt}*10000000/{price}/{lot},0)*{lot}", row_refs)
        sheet[f"D{r}"] = _guarded("ROUND({price}*{premium}/100,2)", row_refs)
        sheet[f"E{r}"] = _guarded("ROUND({shares}*{prem}/10000000,4)", row_refs)
        sheet[f"F{r}"] = _guarded("ROUND({ret}-{cof},4)", row_refs)
        sheet[f"G{r}"] = _guarded("ROUND({net}/{appln}*365/{days}*100,2)", row_refs)
    r += 2
    for note in (
        "Units: Amt, Return and Cost of Funds in INR crore; Expected Listing Premium in INR per "
        "share; % Return annualised over the days to listing.",
        "Yellow cells are reviewer inputs (assumptions, not from any source). Every other value "
        "is a formula over them and the cited facts on IPO Summary.",
    ):
        ws.cell(row=r, column=1, value=note).font = Font(italic=True)
        r += 1


def build_workbook(data: ExportData) -> bytes:
    wb = Workbook()
    formulas: Formulas = {}
    summary = wb.active
    assert summary is not None
    summary.title = tpl.SUMMARY_SHEET
    refs = _ipo_summary(summary, data, formulas)
    _ipo_working(wb.create_sheet(tpl.WORKING_SHEET), data, refs, formulas)
    builders = (_summary, _facts, _financials, _policy, _exceptions)
    for name, build in zip(tpl.SUPPORTING_SHEETS, builders, strict=True):
        ws = wb.create_sheet(name)
        build(ws, data)
    wb.properties.title = f"IPO Working (DRAFT): {data.issuer}"
    wb.properties.keywords = "DRAFT" + (" SYNTHETIC" if data.synthetic else "")
    formulas.update(_checks(wb, data))
    return _save(wb, formulas)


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
