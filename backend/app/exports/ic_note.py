"""Investment Committee Note (DOCX) in the approved "INVESTMENT APPROVAL NOTE" layout.

Section order, tables and labels follow the bank's sample (app/exports/templates.py). Every value
is a cited fact or a recorded calculation, with its source under it in small grey type; a value
the sources do not give says so ("analyst to complete"). AI-generated analysis appears only where
a reviewer can see it is AI-written, with its own sources and review status. The recommendation,
the rationale for investment and every signature are left for people.
"""

from __future__ import annotations

import io
from collections import defaultdict
from collections.abc import Iterable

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
    return metric_display(metric) if metric is not None else None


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
    eps = data.latest("fin.eps_diluted")
    pe = [
        f"P/E at upper band: {_metric(data, 'valuation.pe_cap_diluted')} (AURIS calculation)"
        if _metric(data, "valuation.pe_cap_diluted") else None,
        f"P/E at lower band: {_metric(data, 'valuation.pe_floor_diluted')} (AURIS calculation)"
        if _metric(data, "valuation.pe_floor_diluted") else None,
    ]  # fmt: skip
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
            for line in filter(None, pe):
                cells[1].add_paragraph(line)
        if label.startswith("Sector"):
            cells[1].add_paragraph(
                "Sector / industry: analyst to complete (not a catalogued field)"
            )


def _facts_list(doc: DocxDoc, facts: list[ExportFact]) -> None:
    for fact in facts:
        doc.add_paragraph(_line(fact), style="List Bullet")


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
    _placeholder(doc, "competitive strengths as stated in the RHP")
    _heading(doc, "Key Business Strategies")
    _placeholder(doc, "business strategies as stated in the RHP")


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
        cells[4].text = cells[5].text = tpl.REVIEWER_INPUT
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
        if row.result:
            test = row.result
            cells[1].add_paragraph(
                f"{test.rule_version} · {test.actual_value or 'Unavailable'} "
                f"{test.operator} {test.threshold}\n{test.explanation}\n"
                + ", ".join(test.evidence_ids)
            )
        cells[2].text = row.outcome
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
            _fill(cells[1], [fact])
    else:
        _placeholder(doc, "board of directors")

    doc.add_paragraph().add_run("Key Financial Numbers (In Rs crores)").bold = True
    rows = [(label, data.facts_for(key)) for label, key in tpl.KEY_FINANCIALS]
    periods = sorted(
        {f.period for _, facts in rows for f in facts if f.period and not f.entity},
        key=lambda p: (p.startswith("FY"), p),
        reverse=True,
    )
    if periods:
        table = _table(doc, ("Particulars", *periods), len(periods) + 1)
        cited: list[ExportFact] = []
        for label, facts in rows:
            cells = table.add_row().cells
            cells[0].text = label
            by_period = {f.period: f for f in facts if not f.entity}
            for cell, period in zip(cells[1:], periods, strict=True):
                found = by_period.get(period)
                if found is None:
                    cell.text = "–"
                    continue
                cited.append(found)
                shown = found.number if found.number is not None else found.value
                cell.text = f"{shown}{'*' if found.status == 'needs_review' else ''}"
        _small(doc, source_line((f.document, f.page) for f in cited)
               + ". * needs review. – not in the sources.")  # fmt: skip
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
    eps = data.latest("fin.eps_diluted")
    table = _table(doc, ("Share Capital: (Post Issue)", "EPS", "P/E"), 3)
    for label, key in (("at Upper End of the Price", "valuation.pe_cap_diluted"),
                       ("at Lower End of the Price", "valuation.pe_floor_diluted")):  # fmt: skip
        cells = table.add_row().cells
        cells[0].text = label
        cells[1].text = _value(eps) if eps else tpl.UNAVAILABLE
        cells[2].text = _metric(data, key) or "Not calculated"
    if eps:
        _small(doc, f"EPS: {eps.citation}. P/E: AURIS calculation (price band / diluted EPS).")

    doc.add_paragraph().add_run("Peer Comparison").bold = True
    peers = sorted(
        {f.entity for f in data.group("valuation") if f.spec.key.startswith("peer.") and f.entity}
    )
    table = _table(doc, tpl.PEER_COLUMNS, 6)
    issuer_row = table.add_row().cells
    issuer_row[0].text = data.issuer
    issuer_values: tuple[tuple[_Cell, ExportFact | None, str | None], ...] = (
        (issuer_row[1], data.fact("issue.face_value"), None),
        (issuer_row[2], eps, None),
        (issuer_row[3], None, _metric(data, "valuation.pe_cap_diluted")),
        (issuer_row[4], data.latest("kpi.ronw"), None),
        (issuer_row[5], data.latest("kpi.nav_per_share"), None),
    )
    for cell, value, fallback in issuer_values:
        cell.text = _value(value) if value else (fallback or "–")
    peer_facts: list[ExportFact] = []
    for peer in peers:
        cells = table.add_row().cells
        cells[0].text = peer
        for cell, key in zip(
            cells[1:],
            ("peer.face_value", "peer.eps_diluted", "peer.pe", "peer.ronw", "peer.nav_per_share"),
            strict=True,
        ):
            peer_fact = data.fact(key, peer)
            cell.text = _value(peer_fact) if peer_fact else "–"
            if peer_fact:
                peer_facts.append(peer_fact)
    if peer_facts:
        _small(doc, source_line((f.document, f.page) for f in peer_facts))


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
