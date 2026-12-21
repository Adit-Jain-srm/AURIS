"""Investment Committee Note (DOCX) in the approved "INVESTMENT APPROVAL NOTE" layout.

Section order, tables and labels follow the bank's sample (app/exports/templates.py). Every value
is a cited fact or a recorded calculation, with its source under it in small grey type; a value
the sources do not give says so ("analyst to complete"). AI-generated analysis appears only where
a reviewer can see it is AI-written, with its own sources and review status. The recommendation,
the rationale for investment and every signature are left for people.
"""

from __future__ import annotations

import io
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from docx import Document as DocxDocument
from docx.document import Document as DocxDoc
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.table import Table, _Cell

from app.exports import templates as tpl
from app.exports.data import (
    ALLOCATION,
    CONCENTRATION,
    TEMPLATE_VERSION,
    ExportData,
    ExportFact,
    metric_display,
    metric_formula,
)
from app.models import MetricStatus, NarrativeSection
from app.narrative import LABEL as AI_LABEL
from app.narrative import SECTIONS as AI_SECTIONS

_GREY = RGBColor(0x6B, 0x72, 0x80)
_RED = RGBColor(0xB9, 0x1C, 0x1C)
_AI = RGBColor(0x5B, 0x21, 0xB6)
_AI_HEADINGS = {key: heading for key, heading, _ in AI_SECTIONS}


def _line(fact: ExportFact) -> str:
    who = f" ({fact.entity})" if fact.entity else ""
    when = f", {fact.period}" if fact.period else ""
    review = " [NEEDS REVIEW]" if fact.status == "needs_review" else ""
    return f"{fact.spec.label}{who}{when}: {fact.value}{review}. Source: {fact.citation}."


def _value(fact: ExportFact) -> str:
    return fact.value + (" [NEEDS REVIEW]" if fact.status == "needs_review" else "")


def page_ranges(pages: Iterable[int]) -> str:
    """[142, 143, 144, 150] -> 'pages 142–144, 150'."""
    ordered = sorted(set(pages))
    if not ordered:
        return ""
    spans: list[list[int]] = [[ordered[0], ordered[0]]]
    for page in ordered[1:]:
        if page == spans[-1][1] + 1:
            spans[-1][1] = page
        else:
            spans.append([page, page])
    text = ", ".join(f"{a}–{b}" if a != b else str(a) for a, b in spans)
    return ("page " if len(ordered) == 1 else "pages ") + text


def source_line(cited: Iterable[tuple[str, int | None]]) -> str:
    """'Source: RHP.pdf, pages 142–144; NSE.pdf, page 2' from (document, page) pairs."""
    by_doc: dict[str, set[int]] = defaultdict(set)
    for document, page in cited:
        if document:
            by_doc.setdefault(document, set())
            if page:
                by_doc[document].add(page)
    if not by_doc:
        return "Source: none recorded"
    parts = [f"{doc}, {page_ranges(pages)}" if pages else doc for doc, pages in by_doc.items()]
    return "Source: " + "; ".join(parts)


def _small(paragraph_owner: DocxDoc | _Cell, text: str, color: RGBColor = _GREY) -> None:
    run = paragraph_owner.add_paragraph().add_run(text)
    run.font.size = Pt(7.5)
    run.font.color.rgb = color


def _fill(cell: _Cell, facts: list[ExportFact], *, labelled: bool = False) -> None:
    """Values in the cell, then where they came from. No facts: say it is not in the sources."""
    cell.text = ""
    if not facts:
        cell.paragraphs[0].add_run(tpl.UNAVAILABLE).italic = True
        return
    first = True
    for fact in facts:
        text = (
            f"{fact.spec.label}{' (' + fact.period + ')' if fact.period else ''}: "
            if labelled
            else ""
        )
        text += _value(fact)
        if first:
            cell.paragraphs[0].text = text
            first = False
        else:
            cell.add_paragraph(text)
    _small(cell, source_line((f.document, f.page) for f in facts))


def _table(doc: DocxDoc, header: Iterable[str] | None, cols: int) -> Table:
    table = doc.add_table(rows=0, cols=cols)
    table.style = "Table Grid"
    if header is not None:
        cells = table.add_row().cells
        for cell, text in zip(cells, header, strict=True):
            cell.text = text
            for run in cell.paragraphs[0].runs:
                run.bold = True
    return table


def _heading(doc: DocxDoc, text: str) -> None:
    doc.add_heading(text, level=1)


def _placeholder(doc: DocxDoc, what: str) -> None:
    doc.add_paragraph().add_run(f"{tpl.UNAVAILABLE} ({what}).").italic = True


def _header_footer(doc: DocxDoc) -> None:
    section = doc.sections[0]
    header = section.header.paragraphs[0]
    header.text = tpl.NOTE_HEADER
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in header.runs:
        run.bold = True
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    footer.add_run(" | Page")


def _metric(data: ExportData, key: str) -> str | None:
    metric = data.fresh_metrics.get(key)
    inputs = data.metric_facts(key)
    if not metric or not inputs:
        return None
    return f"{metric_display(metric)} (AURIS calculation)\n" + source_line(
        (f.document, f.page) for f in inputs
    )


_HEADROOM = {
    "exposure.limit_regulatory_pct_networth": (
        "exposure.headroom_regulatory_crore",
        "exposure.headroom_regulatory_pct",
    ),
    "exposure.limit_internal_pct_networth": (
        "exposure.headroom_internal_crore",
        "exposure.headroom_internal_pct",
    ),
}


def _headroom(data: ExportData, limit_key: str) -> str | None:
    """The room left under a limit, from the recorded calculations, with its sources."""
    keys = _HEADROOM.get(limit_key)
    if keys is None:
        return None
    crore, points = (data.fresh_metrics.get(k) for k in keys)
    if crore is None or points is None or crore.status != MetricStatus.COMPUTED:
        return None
    if points.status != MetricStatus.COMPUTED:
        return None
    amount = getattr(crore, "exact_value", None) or crore.value
    pct = getattr(points, "exact_value", None) or points.value
    lines = [f"₹ {amount} crore ({pct} percentage points of net worth) (AURIS calculation)"]
    if Decimal(str(amount)) < 0:
        lines.insert(0, "LIMIT EXCEEDED")
    inputs = data.metric_facts(keys[0])
    if inputs:
        lines.append(source_line((f.document, f.page) for f in inputs))
    return "\n".join(lines)


# --------------------------------------------------------------------------- AI analysis


def _narrative(doc: DocxDoc, data: ExportData, key: str) -> bool:
    row: NarrativeSection | None = next((n for n in data.narratives if n.section_key == key), None)
    if row is None:
        return False
    label = doc.add_paragraph().add_run(AI_LABEL)
    label.bold, label.italic = True, True
    label.font.color.rgb = _AI
    if row.status == "accepted":
        status = (
            f"ACCEPTED by {row.reviewed_by}"
            + (f" on {row.reviewed_at:%Y-%m-%d}" if row.reviewed_at else "")
            + f": {row.review_rationale}"
        )
    else:
        status = "DRAFT: not yet reviewed by an analyst"
    _small(doc, f"{status} · revision {row.revision} · {row.provider}"
           + (f" ({row.model})" if row.model else "") + f" · {row.prompt_version}", _AI)  # fmt: skip
    sources = row.sources or {}
    for paragraph in row.paragraphs or []:
        cited = [sources.get(c, {}) for c in paragraph.get("citations", [])]
        text = paragraph.get("text", "")
        if paragraph.get("risk_flag"):
            doc.add_paragraph(f"Risk flag: {text}", style="List Bullet")
        else:
            doc.add_paragraph(text)
        # A calculation is traced to the pages of its inputs, so every line names its pages.
        documents = [
            (s.get("document", ""), s.get("page")) for s in cited if s.get("type") == "field"
        ] + [
            (d.get("document", ""), d.get("page"))
            for s in cited
            if s.get("type") == "metric"
            for d in s.get("documents", [])
        ]
        calculations = sorted({s.get("key", "") for s in cited if s.get("type") == "metric"})
        line = source_line(documents) if documents else ""
        if calculations:
            line += ("; " if line else "Source: ") + "AURIS calculation " + ", ".join(calculations)
        _small(doc, line or "Source: none recorded")
    return True


def _ai_section(doc: DocxDoc, data: ExportData, key: str) -> None:
    if not _narrative(doc, data, key):
        _small(doc, "No reviewed or draft AI-generated analysis for this section.")


# --------------------------------------------------------------------------- sections


def _memo(doc: DocxDoc, data: ExportData) -> None:
    table = _table(doc, None, 2)
    subject = f"Approval for investment in IPO of {data.issuer}"
    for label, value in zip(
        tpl.MEMO_ROWS,
        (f"{data.generated_at:%d %B %Y} (draft generated)", tpl.MEMO_TO, tpl.MEMO_FROM, subject),
        strict=True,
    ):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, value


def _executive_summary(doc: DocxDoc, data: ExportData) -> None:
    doc.add_heading(tpl.EXECUTIVE_SUMMARY, level=1)
    eps = data.pe_eps
    issue_keys = (
        "issue.fresh_issue_shares", "issue.ofs_shares", "issue.total_shares",
        "issue.offer_size_cap", "issue.price_band_low", "issue.price_band_high",
        "issue.face_value", "issue.lot_size", "issue.employee_discount",
    )  # fmt: skip
    rows: list[tuple[str, list[ExportFact], bool]] = [
        ("Issuer", data.facts_for("issuer.name") + data.facts_for("issuer.cin"), True),
        ("Sector / Industry / Date of Inc.", data.facts_for("issuer.incorporation_date"), True),
        ("Business", data.facts_for("issuer.business_description"), False),
        ("Promoter/s", data.facts_for("issuer.promoters"), False),
        ("Reg. Office  & Corp Office", data.facts_for("issuer.registered_office"), False),
        ("Present Issue – Details", [f for k in issue_keys for f in data.facts_for(k)], True),
        ("EPS    &      P/E Ratio", [eps] if eps else [], True),
        (
            "Date of Issue Opening / Closure",
            data.facts_for("issue.date_open") + data.facts_for("issue.date_close"),
            True,
        ),
        ("Lead Manager / Book Runner", data.facts_for("issue.lead_managers"), False),
        ("Underwritten by", [], False),
        ("Listing Proposed", data.facts_for("issue.listing_exchanges"), False),
        ("Objects of Issue", data.facts_for("issue.objects") + data.facts_for("issue.offer_expenses"), True),
    ]  # fmt: skip
    table = _table(doc, None, 2)
    for label, facts, labelled in rows:
        cells = table.add_row().cells
        cells[0].text = label
        _fill(cells[1], facts, labelled=labelled)
        if label.startswith("EPS"):
            for side, band in (("cap", "upper"), ("floor", "lower")):
                result = _metric(data, f"valuation.pe_{side}_diluted")
                if result:
                    cells[1].add_paragraph(f"P/E at {band} band: {result}")
        if label.startswith("Sector"):
            cells[1].add_paragraph(
                "Sector / industry: analyst to complete (not a catalogued field)"
            )


def _facts_list(doc: DocxDoc, facts: list[ExportFact]) -> None:
    for fact in facts:
        doc.add_paragraph(_line(fact), style="List Bullet")


def _bullets_or_placeholder(doc: DocxDoc, facts: list[ExportFact], what: str) -> None:
    if facts:
        _facts_list(doc, facts)
    else:
        _placeholder(doc, what)


def _metrics_list(doc: DocxDoc, data: ExportData, prefixes: tuple[str, ...]) -> None:
    for metric in data.metrics:
        if (
            not metric.metric_key.startswith(prefixes)
            or metric.status == MetricStatus.STALE
            or metric.freshness_status != "fresh"
        ):
            continue
        reason = f" ({metric.blocked_reason})" if metric.blocked_reason else ""
        doc.add_paragraph(
            f"System calculation · {metric_formula(metric)} = {metric_display(metric)}{reason}",
            style="List Bullet",
        )


def _business(doc: DocxDoc, data: ExportData) -> None:
    _heading(doc, "Promoter Background")
    promoters = data.facts_for("issuer.promoters")
    _facts_list(doc, promoters)
    _placeholder(doc, "promoter and director biographies from the RHP 'Our Management' chapter")
    _heading(doc, "Background")
    background = [
        *data.facts_for("issuer.business_description"),
        *data.facts_for("issuer.incorporation_date"),
        *data.facts_for("issuer.cin"),
    ]
    if background:
        _facts_list(doc, background)
    else:
        _placeholder(doc, "business background")
    _heading(doc, "Business Overview")
    _ai_section(doc, data, "business")
    _heading(doc, "COMPETITIVE STRENGTHS")
    _bullets_or_placeholder(
        doc, data.facts_for("business.strength"), "competitive strengths as stated in the RHP"
    )
    _heading(doc, "Key Business Strategies")
    _bullets_or_placeholder(
        doc, data.facts_for("business.strategy"), "business strategies as stated in the RHP"
    )


def _analysis(doc: DocxDoc, data: ExportData) -> None:
    """Sections the brief requires that the sample does not carry as headings."""
    _heading(doc, "Financial Analysis")
    _metrics_list(doc, data, ("financial.",))
    _ai_section(doc, data, "financial")
    _small(doc, "Restated figures by period: Annexure 1, Key Financial Numbers.")
    _heading(doc, "Valuation")
    _facts_list(doc, data.group("valuation"))
    _metrics_list(doc, data, ("valuation.",))
    _ai_section(doc, data, "valuation")
    _heading(doc, "Anchor Assessment")
    for metric in data.metrics:
        if (
            metric.metric_key in {ALLOCATION, CONCENTRATION}
            and metric.status != MetricStatus.STALE
            and metric.freshness_status == "fresh"
        ):
            reason = f" ({metric.blocked_reason})" if metric.blocked_reason else ""
            doc.add_paragraph(
                f"System calculation · {metric_formula(metric)} = {metric_display(metric)}{reason}"
            )
    anchor = data.group("anchor")
    if anchor:
        _facts_list(doc, anchor)
    else:
        doc.add_paragraph("No facts extracted for this section.")
    _ai_section(doc, data, "anchor")
    _heading(doc, "Key Risks")
    risks = data.group("risk", "contingent", "rating")
    if risks:
        _facts_list(doc, risks)
    else:
        doc.add_paragraph("No facts extracted for this section.")
    _ai_section(doc, data, "risks")


def _limits(doc: DocxDoc, data: ExportData) -> None:
    _heading(doc, "Limits")
    table = _table(doc, tpl.LIMIT_COLUMNS, 6)
    current = data.fact("exposure.capital_market_total")
    limits = [
        f for k in ("exposure.limit_regulatory_pct_networth", "exposure.limit_internal_pct_networth")
        for f in data.facts_for(k)
    ]  # fmt: skip
    limit_rows: list[ExportFact | None] = list(limits) or [None]
    for fact in limit_rows:
        cells = table.add_row().cells
        cells[0].text = fact.spec.label if fact else "Capital market exposure"
        _fill(cells[1], [fact] if fact else [])
        cells[2].text = tpl.REVIEWER_INPUT
        _fill(cells[3], [current] if current else [])
        room = _headroom(data, fact.spec.key) if fact else None
        cells[4].text = room or tpl.REVIEWER_INPUT
        cells[5].text = tpl.REVIEWER_INPUT
    _heading(doc, "Current Exposure Summary")
    exposure = data.group("exposure")
    if not exposure:
        _placeholder(doc, "current portfolio exposure (internal capital market exposure report)")
    else:
        summary = _table(doc, None, 2)
        for fact in exposure:
            cells = summary.add_row().cells
            cells[0].text = fact.spec.label
            _fill(cells[1], [fact])
    _heading(doc, "Proposal")
    proposal = _table(doc, None, 2)
    for label in tpl.PROPOSAL_ROWS:
        cells = proposal.add_row().cells
        cells[0].text = label
        if label.startswith("Amount Reserved under QIB"):
            _fill(
                cells[1],
                data.facts_for("issue.qib_shares") + data.facts_for("issue.anchor_shares"),
                labelled=True,
            )
        else:
            cells[1].text = tpl.REVIEWER_INPUT


def _policy(doc: DocxDoc, data: ExportData) -> None:
    _heading(doc, "Investment Policy guidelines")
    table = _table(doc, (*tpl.POLICY_COLUMNS, data.issuer), 3)
    for row in data.policy_rows:
        cells = table.add_row().cells
        cells[0].text = row.rule_id
        cells[1].text = row.criterion
        cells[2].text = row.outcome
        if row.result:
            test = row.result
            cells[1].add_paragraph(
                f"{test.rule_version} · {test.actual_value or 'Unavailable'} "
                f"{test.operator} {test.threshold}\n{test.explanation}\n"
                + ", ".join(test.evidence_ids)
            )
            pages = [data.policy_sources[e] for e in test.evidence_ids if e in data.policy_sources]
            origin = (
                source_line(pages) if pages else f"Source: {test.rule_id} · {test.rule_version}"
            )
            _small(cells[1], origin)
            _small(cells[2], origin)
        note = tpl.POLICY_INPUT_NOTES.get(row.rule_id)
        if note:
            metric = data.fresh_metrics.get(note[0])
            if metric is None or metric.status != MetricStatus.COMPUTED:
                _small(cells[1], note[1])
    _heading(doc, "Deviation")
    deviations = [r for r in data.policy_rows if r.outcome != "PASS"]
    if not deviations:
        doc.add_paragraph("No deviation: every policy rule evaluated PASS.")
    for row in deviations:
        doc.add_paragraph(f"{row.rule_id}: {row.outcome} ({row.criterion})", style="List Bullet")
    _heading(doc, "Regulatory limits")
    table = _table(doc, tpl.REGULATORY_COLUMNS, 4)
    regulatory = data.facts_for("exposure.limit_regulatory_pct_networth")
    regulatory_rows: list[ExportFact | None] = list(regulatory) or [None]
    for fact in regulatory_rows:
        cells = table.add_row().cells
        cells[0].text = fact.spec.label if fact else "Capital market exposure (regulatory)"
        _fill(cells[1], [fact] if fact else [])
        cells[2].text = cells[3].text = tpl.REVIEWER_INPUT


def _exceptions(doc: DocxDoc, data: ExportData) -> None:
    _heading(doc, "Open Exceptions")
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


def _recommendation(doc: DocxDoc) -> None:
    _heading(doc, "Recommendation")
    note = doc.add_paragraph().add_run(
        "To be completed by the authorised reviewer. AURIS does not generate a recommendation, "
        "and no AI-generated text is used here."
    )
    note.italic = True
    doc.add_paragraph("Recommendation: ______________________________")
    doc.add_paragraph("Our rationale for investment is provided below (analyst to complete):")
    doc.add_paragraph("______________________________", style="List Bullet")
    for heading, role in (
        ("Proposed By", "(maker)"),
        ("Checked By", "(checker: TMO / Market Risk)"),
    ):
        doc.add_paragraph().add_run(heading).bold = True
        table = _table(doc, tpl.SIGNATURE_COLUMNS, 2)
        cells = table.add_row().cells
        cells[0].text, cells[1].text = role, ""
    doc.add_paragraph("Submitted for approval.")
    doc.add_paragraph("Approved by ____________________   Date: __________")


def _concerns(doc: DocxDoc, data: ExportData) -> None:
    """What the figures give reason to ask, each with its pages. Screening, never a view."""
    _heading(doc, "Key Concerns and Questions for Management")
    doc.add_paragraph().add_run(
        "Screening prompts worked out by code from cited figures, with fixed thresholds. "
        "They are not a recommendation, and no AI-generated text is used here."
    ).italic = True
    raised = [check for check in data.red_flags if check.status == "flag"]
    if not raised:
        doc.add_paragraph("No check that could run breached its threshold.")
    for number, check in enumerate(raised, start=1):
        level = "High" if check.severity == "high" else "Watch"
        doc.add_paragraph().add_run(f"{number}. {check.title} ({level})").bold = True
        for finding in check.findings:
            doc.add_paragraph(finding, style="List Bullet")
        if check.question:
            doc.add_paragraph(f"Question for management: {check.question}")
        cited = source_line((i.filename or "document", i.page) for i in check.inputs)
        pending = (
            " Includes figures awaiting review."
            if any(i.needs_review for i in check.inputs)
            else ""
        )
        _small(doc, f"Rule: {check.rule} {cited}.{pending}")
    clear = [check.topic for check in data.red_flags if check.status == "clear"]
    if clear:
        doc.add_paragraph(f"Within thresholds: {', '.join(clear)}.")
    unchecked = [c for c in data.red_flags if c.status == "not_checked"]
    if unchecked:
        doc.add_paragraph("Not checked, so no comfort should be taken from their absence above:")
        for check in unchecked:
            doc.add_paragraph(f"{check.topic}: {check.reason}", style="List Bullet")


def _period_columns(periods: Iterable[str]) -> list[tuple[str, set[str]]]:
    """One column per closing date, newest first: a year's flows and its balance sheet together.

    Returns (heading, the period labels that belong in it). Financial years end on 31 March.
    """
    columns: dict[date, set[str]] = defaultdict(set)
    other: set[str] = set()
    for period in {p for p in periods if p}:
        year = re.fullmatch(r"FY(\d{4})", period)
        dated = re.fullmatch(r"(?:AS_AT_|\d{1,2}M_to_)(\d{4}-\d{2}-\d{2})", period)
        if year:
            columns[date(int(year[1]), 3, 31)].add(period)
        elif dated:
            columns[date.fromisoformat(dated[1])].add(period)
        else:
            other.add(period)
    named = []
    for end in sorted(columns, reverse=True):
        labels = columns[end]
        year_label = next((p for p in labels if p.startswith("FY")), None)
        part = next((p for p in labels if "M_to_" in p), None)
        if year_label:
            name = year_label
        elif part:
            name = f"{part.split('M_to_')[0]}M to {end:%d %b %Y}"
        else:
            name = f"As at {end:%d %b %Y}"
        named.append((name, labels))
    return named + [(p, {p}) for p in sorted(other)]


def _annexure(doc: DocxDoc, data: ExportData) -> None:
    _heading(doc, "Annexure 1")
    doc.add_paragraph(data.issuer).runs[0].bold = True
    doc.add_paragraph().add_run("Brief Biographies of Other Directors").bold = True
    directors = data.facts_for("director.designation")
    if directors:
        table = _table(doc, tpl.DIRECTOR_COLUMNS, 2)
        for fact in directors:
            cells = table.add_row().cells
            cells[0].text = fact.entity or "(name not extracted)"
            _small(cells[0], source_line([(fact.document, fact.page)]))
            _fill(cells[1], [fact])
    else:
        _placeholder(doc, "board of directors")

    doc.add_paragraph().add_run("Key Financial Numbers (In Rs crores)").bold = True
    rows = [(label, data.facts_for(key)) for label, key in tpl.KEY_FINANCIALS]
    columns = _period_columns(f.period for _, facts in rows for f in facts if not f.entity)
    if columns:
        table = _table(doc, ("Particulars", *(name for name, _ in columns)), len(columns) + 1)
        for label, facts in rows:
            cells = table.add_row().cells
            cells[0].text = label
            for cell, (_, periods) in zip(cells[1:], columns, strict=True):
                matches = [f for f in facts if not f.entity and f.period in periods]
                if len(matches) <= 1:
                    _fill(cell, matches)
                else:
                    # Multiple bases for a period must not overwrite each other.
                    for i, fact in enumerate(matches):
                        line = cell.add_paragraph() if i else cell.paragraphs[0]
                        line.text = f"{fact.basis or 'Unspecified basis'}: {_value(fact)}"
                        _small(cell, source_line([(fact.document, fact.page)]))
    else:
        _placeholder(doc, "restated financial statements")

    doc.add_paragraph().add_run("Issued Share Capital (Rs crores)").bold = True
    for label, key in (
        ("Pre-Issue equity shares", "capital.pre_offer_shares"),
        ("Post-Issue equity shares", "capital.post_offer_shares"),
        ("Face value", "issue.face_value"),
        ("Promoter & Promoter Group, Pre-Issue", "holding.promoter_pre_pct"),
        ("Public, Pre-Issue", "holding.public_pre_pct"),
    ):
        held = data.fact(key)
        doc.add_paragraph(
            f"{label}: {_value(held)}. Source: {held.citation}."
            if held
            else f"{label}: {tpl.UNAVAILABLE}."
        )
    doc.add_paragraph(f"Post-Issue promoter and public holding: {tpl.UNAVAILABLE}.")

    doc.add_paragraph().add_run("Post Issue P/E").bold = True
    eps = data.pe_eps
    table = _table(doc, ("Share Capital: (Post Issue)", "EPS", "P/E"), 3)
    for label, key in (("at Upper End of the Price", "valuation.pe_cap_diluted"),
                       ("at Lower End of the Price", "valuation.pe_floor_diluted")):  # fmt: skip
        cells = table.add_row().cells
        cells[0].text = label
        _fill(cells[1], [eps] if eps else [])
        cells[2].text = _metric(data, key) or tpl.UNAVAILABLE

    doc.add_paragraph().add_run("Peer Comparison").bold = True
    peers = sorted(
        {f.entity for f in data.group("valuation") if f.spec.key.startswith("peer.") and f.entity}
    )
    table = _table(doc, tpl.PEER_COLUMNS, 6)
    issuer_row = table.add_row().cells
    _fill(issuer_row[0], data.facts_for("issuer.name"))
    _fill(issuer_row[1], data.facts_for("issue.face_value"))
    _fill(issuer_row[2], [eps] if eps else [])
    issuer_row[3].text = _metric(data, "valuation.pe_cap_diluted") or tpl.UNAVAILABLE
    for index, metric_key in ((4, "kpi.ronw"), (5, "kpi.nav_per_share")):
        latest = data.latest(metric_key)
        _fill(issuer_row[index], [latest] if latest else [])
    for peer in peers:
        cells = table.add_row().cells
        cells[0].text = peer
        peer_facts = [f for f in data.group("valuation") if f.entity == peer]
        _small(cells[0], source_line((f.document, f.page) for f in peer_facts))
        for cell, key in zip(
            cells[1:],
            ("peer.face_value", "peer.eps_diluted", "peer.pe", "peer.ronw", "peer.nav_per_share"),
            strict=True,
        ):
            _fill(cell, [f for f in peer_facts if f.spec.key == key])


def build_ic_note(data: ExportData) -> bytes:
    doc = DocxDocument()
    doc.core_properties.title = f"IC Note (DRAFT): {data.issuer}"
    doc.core_properties.keywords = "DRAFT" + (" SYNTHETIC" if data.synthetic else "")
    _header_footer(doc)
    for line in data.labels:
        run = doc.add_paragraph().add_run(line)
        run.bold = True
        run.font.color.rgb = _RED
    _small(
        doc,
        f"Run {data.run.id} · generated {data.generated_at:%Y-%m-%d %H:%M} UTC · {TEMPLATE_VERSION}",
    )
    doc.add_paragraph(
        "Every value below is an extracted fact or a system calculation, with its source. "
        f'Paragraphs marked "{AI_LABEL}" are written by a model from verified facts only, '
        "checked by code, and shown with their review status. "
        "Fields marked 'analyst to complete' are not in the sources."
    )

    _memo(doc, data)
    _executive_summary(doc, data)
    _business(doc, data)
    _analysis(doc, data)
    _limits(doc, data)
    _policy(doc, data)
    _exceptions(doc, data)
    _recommendation(doc)
    _concerns(doc, data)
    _annexure(doc, data)

    _heading(doc, "Annexure 2: Cited Facts Register")
    if not data.facts:
        doc.add_paragraph("No facts extracted.")
    _facts_list(doc, data.facts)

    if data.metrics:
        _heading(doc, "System Calculations")
        for metric in data.metrics:
            doc.add_paragraph(
                f"{metric.metric_key}  {metric_display(metric)}  ·  {metric.formula} "
                f"({metric.engine_version})  ·  {metric.id}  {metric.blocked_reason or ''}",
                style="List Bullet",
            )

    _heading(doc, "Sources")
    for source in data.documents:
        flag = " (SYNTHETIC)" if source.is_synthetic else ""
        doc.add_paragraph(
            f"{source.filename}{flag}: {source.doc_type.value}, SHA-256 {source.sha256}",
            style="List Bullet",
        )

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
