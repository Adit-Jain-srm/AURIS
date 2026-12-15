"""The Red Herring Prospectus: issuer, offer terms, shareholding, restated financials, ratios.

The RHP is the primary source for issuer and offer facts, but it is a *draft* offer document:
anything fixed only at pricing (price band, offer size, P/E at the band) is printed as a blank
[●]. Those blanks are recorded as placeholders, not values and not errors, so the advertisement
and NSE sheets can supply them and the audit trail shows why the RHP did not.

Page targeting uses the printed table of contents (`ctx.sections`); each fact is read from the
chapter that owns it, never from a lucky match elsewhere in 550 pages.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.catalog import get_spec
from app.extraction.context import DocumentContext, RuledCell, RuledTable
from app.extraction.extractors.common import (
    Finder,
    number_of,
    ref_for_ruled_cell,
    ref_for_ruled_cells,
)
from app.extraction.numbers import ParsedNumber, parse_cell
from app.extraction.pages import ref_for_cells
from app.extraction.periods import (
    Period,
    as_at,
    columns_from_header,
    find_dates,
    parse_date,
)
from app.extraction.tables import StatementTable, extract_statement_tables
from app.extraction.units import Unit
from app.models import DocumentType

BASIS = "consolidated_restated"
_COUNT = r"\d{1,3}(?:,\d{2,3})*"
_APOS = "'’"

_RHP_DATE = re.compile(
    r"RED\s+HERRING\s+PROSPECTUS\s+Dated\s+(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})", re.I
)
_ISSUER = re.compile(
    r"\n(?P<v>[A-Z][A-Z0-9 &.\-]{2,60}\sLIMITED)\s*\n\s*CORPORATE\s+IDENTITY\s+NUMBER", re.I
)
_CIN = re.compile(
    r"CORPORATE\s+IDENTITY\s+NUMBER:\s*(?P<v>[A-Z]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})", re.I
)
_PROMOTERS = re.compile(rf"OUR\s+PROMOTERS?:\s*(?P<v>[A-Z][A-Z ,.{_APOS}]+?)\s*\n", re.I)
_INCORPORATED = re.compile(
    r"originally\s+incorporated.*?certificate\s+of\s+incorporation\s+dated\s+"
    r"(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})",
    re.I | re.S,
)
_OFFICE = re.compile(r"Registered\s+Office:\s*(?P<v>.+?)\s*Corporate\s+Office:", re.I | re.S)
_TOTAL = re.compile(
    rf"INITIAL\s+PUBLIC\s+OFFER\s+OF\s+UP\s+TO\s+(?P<n>{_COUNT})\s+EQUITY\s+SHARES\s+OF\s+FACE\s+VALUE"
    r"\s+OF\s+(?:Rs\.?|INR|\W)?\s*(?P<fv>\d+(?:\.\d+)?)\s+EACH",
    re.I,
)
_OFS_COVER = re.compile(
    rf"THROUGH\s+AN\s+OFFER\s+FOR\s+SALE\s+OF\s+UP\s+TO\s+(?P<n>{_COUNT})\s+EQUITY\s+SHARES", re.I
)
_BID_DATES = (
    (
        "issue.date_anchor",
        re.compile(
            r"Anchor\s+Investor\s+Bidding\s+Date\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})", re.I
        ),
    ),
    (
        "issue.date_open",
        re.compile(r"Bid/Offer\s+opens\s+on\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})", re.I),
    ),
    (
        "issue.date_close",
        re.compile(
            r"Bid/Offer\s+closes\s+on(?:\(\d\))?\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})", re.I
        ),
    ),
)
_BRLM_BLOCK = re.compile(
    r"NAME\s+AND\s+LOGO\s+OF\s+THE\s+BOOK\s+RUNNING\s+LEAD\s+MANAGERS(?P<v>.*?)REGISTRAR\s+TO\s+THE\s+OFFER",
    re.S,
)
_REGISTRAR = re.compile(
    r"REGISTRAR\s+TO\s+THE\s+OFFER\s+NAME\s+OF\s+THE\s+REGISTRAR\s+"
    r"(?P<v>[A-Z][A-Za-z&. ]+?\sLimited)",
    re.I,
)
_COMPANY_NAME = re.compile(r"[A-Z][A-Za-z&.\- ]{3,60}?\s(?:Limited|Ltd\.?)")

_OFS = re.compile(
    rf"Offer\s+for\s+Sale\s*(?:\(\d\))?\s+Up\s+to\s+(?P<n>{_COUNT})\s+Equity\s+Shares", re.I
)
_EMPLOYEE = re.compile(
    rf"Employee\s+Reservation\s+Portion\s*(?:\(\d\))?\s+Up\s+to\s+(?P<n>{_COUNT})\s+Equity\s+Shares",
    re.I,
)
_PRE_POST = re.compile(
    rf"Equity\s+Shares\s+outstanding\s+prior\s+to\s+and\s+after\s+the\s+Offer.*?(?P<n>{_COUNT})\s+Equity\s+Shares",
    re.I | re.S,
)
_NO_PROCEEDS = re.compile(
    r"Our\s+Company\s+will\s+not\s+receive\s+any\s+portion\s+of\s+the\s+proceeds\s+from\s+the\s+Offer",
    re.I,
)
_PRICE_BAND_BLANK = re.compile(
    r"Price\s+Band\s+of\s+(?:Rs\.?|INR|\W)?\s*(?P<lo>\[\W*\])\s+to\s+(?:Rs\.?|INR|\W)?\s*(?P<hi>\[\W*\])",
    re.I,
)
_PROMOTER_PATTERN = re.compile(
    rf"\(A\)\s+Promoters(?:\s+and\s+Promoter\s+Group)?\s+(?P<holders>\d+)\s+(?P<shares>{_COUNT})\s+-\s+-\s+{_COUNT}\s+(?P<pct>\d+\.\d+)",
    re.I,
)
_PUBLIC_PATTERN = re.compile(
    rf"\(B\)\s+Public\s+(?P<holders>\d+)\s+(?P<shares>{_COUNT})\s+-\s+-\s+{_COUNT}\s+(?P<pct>\d+\.\d+)",
    re.I,
)
_PEER_RANGE = re.compile(
    r"highest\s+P/E\s+ratio\s+is\s+(?P<hi>\d+(?:\.\d+)?),\s+the\s+lowest\s+P/E\s+ratio\s+is\s+(?P<lo>\d+(?:\.\d+)?)"
    r"\s+and\s+the\s+average\s+P/E\s+ratio\s+is\s+(?P<avg>\d+(?:\.\d+)?)",
    re.I,
)

# --- statement line items -----------------------------------------------------------------

_BALANCE: tuple[tuple[str, str], ...] = (
    (r"^Total Assets$", "fin.total_assets"),
    (r"^Total Equity$", "fin.total_equity"),
    (r"^Equity Share Capital$", "fin.equity_share_capital"),
    (r"^Other Equity\b", "fin.other_equity"),
    (r"^Long Term Borrowings$", "fin.borrowings_long_term"),
    (r"^Short Term Borrowings$", "fin.borrowings_short_term"),
    (r"^Long Term Lease Liabilities$", "fin.lease_liabilities_long_term"),
    (r"^Short Term Lease Liabilities$", "fin.lease_liabilities_short_term"),
    (r"^Cash and Bank Balances$", "fin.cash_and_bank"),
    (r"^Other Bank Balances$", "fin.other_bank_balances"),
    (r"^Inventories$", "fin.inventories"),
    (r"^Trade Receivables$", "fin.trade_receivables"),
    (r"^Total Current Assets$", "fin.total_current_assets"),
    (r"^Total Current Liabilities$", "fin.total_current_liabilities"),
    (r"^Total Liabilities$", "fin.total_liabilities"),
)
_PNL: tuple[tuple[str, str], ...] = (
    (r"^Revenue from Operations$", "fin.revenue_from_operations"),
    (r"^Other Income$", "fin.other_income"),
    (r"^Total Income$", "fin.total_income"),
    (r"^Cost of Materials Consumed$", "fin.cost_of_materials"),
    (r"^Employee Benefits? Expenses?$", "fin.employee_benefit_expenses"),
    (r"^Finance Costs$", "fin.finance_costs"),
    (r"^Depreciation and Amortisation Expenses?$", "fin.depreciation_amortisation"),
    (r"^Other expenses$", "fin.other_expenses"),
    (r"^Total expenses$", "fin.total_expenses"),
    (
        r"^Profit / \(Loss\) before exceptional and extraordinary items and tax$",
        "fin.pbt_before_exceptional",
    ),
    (r"^Exceptional items$", "fin.exceptional_items"),
    (r"^Restated Profit before tax$", "fin.pbt"),
    (r"^Current tax$", "fin.tax_current"),
    (r"^Deferred tax$", "fin.tax_deferred"),
    (r"^Restated Profit for the year, net of Tax$", "fin.pat"),
    (r"^Total Comprehensive Income for the period$", "fin.total_comprehensive_income"),
    (r"^Basic earnings per share", "fin.eps_basic"),
    (r"^Diluted earnings per share", "fin.eps_diluted"),
)
_CASHFLOW: tuple[tuple[str, str], ...] = (
    (r"^Net Cash from Operating Activities", "fin.operating_cash_flow"),
)
_PER_SHARE = {"fin.eps_basic", "fin.eps_diluted"}

_KPI_ROWS: tuple[tuple[str, str, Unit | None], ...] = (
    (r"^EBITDA$", "kpi.ebitda", None),  # unit read from the row ("₹ million")
    (r"^EBITDA Margin", "kpi.ebitda_margin", Unit.PERCENT),
    (r"^PAT Margin", "kpi.pat_margin", Unit.PERCENT),
    (r"^ROCE", "kpi.roce", Unit.PERCENT),
    (r"^ROE", "kpi.roe", Unit.PERCENT),
)


class RhpExtractor:
    name = "rhp-0.1.0"
    doc_types = (DocumentType.RHP,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.RHP)
        self._cover(em, ctx)
        self._offer(em, ctx)
        self._shareholding(em, ctx)
        self._summary_financials(em, ctx)
        self._basis_for_offer_price(em, ctx)
        return em.output()

    # ------------------------------------------------------------------ page targeting

    @staticmethod
    def _chapter(ctx: DocumentContext, title: str, fallback: tuple[int, int]) -> list[int]:
        """Physical pages of a chapter, from the printed contents; a stated window otherwise."""
        pattern = re.compile(title, re.I)
        for section in ctx.sections:
            if pattern.search(section["title"]):
                return list(
                    range(section["start_page"], min(section["end_page"], ctx.page_count) + 1)
                )
        start, end = fallback
        return list(range(min(start, ctx.page_count), min(end, ctx.page_count) + 1))

    # ------------------------------------------------------------------ cover and offer terms

    def _cover(self, em: Emitter, ctx: DocumentContext) -> None:
        finder = Finder(ctx, pages=range(1, min(ctx.page_count, 6) + 1))
        dated = finder.first(_RHP_DATE)
        found = find_dates(dated.group("d")) if dated else []
        if dated and found:
            em.date("issue.rhp_date", found[0].value, dated.group("d"), dated.ref("d"))
        issuer = finder.first(_ISSUER)
        if issuer:
            em.text("issuer.name", issuer.group("v"), issuer.ref("v"))
        else:
            em.not_found("issuer.name", "no company-name line above 'CORPORATE IDENTITY NUMBER'")
        cin = finder.first(_CIN)
        if cin:
            em.text("issuer.cin", cin.group("v"), cin.ref("v"))
        promoters = finder.first(_PROMOTERS)
        if promoters:
            for person in re.split(r"\s+AND\s+|,\s*", promoters.group("v"), flags=re.I):
                if person.strip():
                    em.text("issuer.promoters", person.strip(), promoters.ref("v"))
        incorporated = finder.first(_INCORPORATED)
        inc_dates = find_dates(incorporated.group("d")) if incorporated else []
        if incorporated and inc_dates:
            em.date(
                "issuer.incorporation_date",
                inc_dates[0].value,
                incorporated.group("d"),
                incorporated.ref("d"),
            )
        office = finder.first(_OFFICE)
        if office:
            em.text("issuer.registered_office", office.group("v"), office.ref("v"))
        total = finder.first(_TOTAL)
        if total:
            em.number("issue.total_shares", total.number("n"), Unit.SHARES, total.ref("n"))
            em.number("issue.face_value", total.number("fv"), Unit.INR_PER_SHARE, total.ref("fv"))
        cover_ofs = finder.first(_OFS_COVER)
        if cover_ofs:
            em.number("issue.ofs_shares", cover_ofs.number("n"), Unit.SHARES, cover_ofs.ref("n"))
        for key, pattern in _BID_DATES:
            hit = finder.first(pattern)
            parsed = find_dates(hit.group("d")) if hit else []
            if hit and parsed:
                em.date(key, parsed[0].value, hit.group("d"), hit.ref("d"))
            else:
                em.not_found(key, "bid programme date not found")
        self._managers(em, finder)
        self._listing(em, finder)
        self._sellers(em, ctx)

    def _managers(self, em: Emitter, finder: Finder) -> None:
        block = finder.first(_BRLM_BLOCK)
        if block:
            text = re.sub(r"\([^)]*\)", " ", block.group("v"))  # drop "(formerly known as ...)"
            names = dict.fromkeys(m.group(0).strip() for m in _COMPANY_NAME.finditer(text))
            for name in (n for n in names if not re.search(r"Exchange|Board", n)):
                em.text("issue.lead_managers", name, block.ref("v"))
        else:
            em.not_found("issue.lead_managers", "no BOOK RUNNING LEAD MANAGERS block on the cover")
        registrar = finder.first(_REGISTRAR)
        if registrar:
            em.text("issue.registrar", registrar.group("v"), registrar.ref("v"))

    def _listing(self, em: Emitter, finder: Finder) -> None:
        hit = finder.first(
            r"proposed\s+to\s+be\s+listed\s+on\s+the\s+Stock\s+Exchanges,\s+being\s+(?P<a>BSE\s+Limited)"
            r".{0,40}?\s+and\s+(?P<b>National\s+Stock\s+Exchange\s+of\s+India\s+Limited)",
            flags=re.I | re.S,
        )
        if hit:
            em.text("issue.listing_exchanges", "BSE", hit.ref("a"))
            em.text("issue.listing_exchanges", "NSE", hit.ref("b"))
        else:
            em.not_found(
                "issue.listing_exchanges",
                "no 'proposed to be listed on the Stock Exchanges' sentence",
            )

    def _sellers(self, em: Emitter, ctx: DocumentContext) -> None:
        """The cover table of selling shareholders: name, type, shares offered, cost per share."""
        for table in ctx.ruled_tables(1):
            for r_index, texts in enumerate(table.texts()):
                cells = [t for t in texts if t]
                if len(cells) < 4 or not re.search(r"Selling\s+Shareholder", " ".join(cells), re.I):
                    continue
                name = re.sub(r"[*#^]+$", "", cells[0]).strip()
                shares = re.search(rf"Up\s+to\s+(?P<n>{_COUNT})\s+Equity\s+Shares", cells[2], re.I)
                row = [c for c in table.rows[r_index] if c is not None and c.text.strip()]
                if not shares:
                    continue
                ref = ref_for_ruled_cells(table.page, row)
                em.number(
                    "issue.selling_shareholder_shares",
                    number_of(shares.group("n")),
                    Unit.SHARES,
                    ref,
                    entity=name,
                    details={"kind": cells[1]},
                )
                waca = cells[3].rstrip("^* ").strip()
                parsed = parse_cell("-" if waca.lower() == "nil" else waca)
                if parsed is not None and parsed.is_value:
                    em.number(
                        "issue.selling_shareholder_waca",
                        parsed,
                        Unit.INR_PER_SHARE,
                        ref,
                        entity=name,
                        details={"printed": cells[3]},
                    )
                else:
                    em.note(
                        "skipped",
                        f"{name}: cost of acquisition printed as {cells[3]!r}",
                        key="issue.selling_shareholder_waca",
                        page=table.page,
                    )

    # ------------------------------------------------------------------ the offer, capital

    def _offer(self, em: Emitter, ctx: DocumentContext) -> None:
        finder = Finder(ctx, pages=self._chapter(ctx, r"^THE OFFER$", (85, 95)))
        ofs = finder.first(_OFS)
        if ofs:
            em.number("issue.ofs_shares", ofs.number("n"), Unit.SHARES, ofs.ref("n"))
        employee = finder.first(_EMPLOYEE)
        if employee:
            em.number(
                "issue.employee_reservation_shares",
                employee.number("n"),
                Unit.SHARES,
                employee.ref("n"),
            )
        outstanding = finder.first(_PRE_POST)
        if outstanding:
            for key in ("capital.pre_offer_shares", "capital.post_offer_shares"):
                em.number(
                    key,
                    outstanding.number("n"),
                    Unit.SHARES,
                    outstanding.ref("n"),
                    details={"note": "the RHP states one figure 'prior to and after the Offer'"},
                )
        else:
            em.not_found(
                "capital.pre_offer_shares",
                "no 'Equity Shares outstanding prior to and after the Offer'",
            )
        no_proceeds = finder.first(_NO_PROCEEDS)
        if no_proceeds:
            em.decimal(
                "issue.fresh_issue_shares",
                Decimal(0),
                Unit.SHARES,
                "nil",
                no_proceeds.ref(),
                details={
                    "derived": True,
                    "reason": "the offer is sale-only: the company receives no proceeds",
                },
            )

    def _shareholding(self, em: Emitter, ctx: DocumentContext) -> None:
        finder = Finder(ctx, pages=self._chapter(ctx, r"^CAPITAL STRUCTURE$", (105, 140)))
        for pattern, shares_key, pct_key in (
            (_PROMOTER_PATTERN, "holding.promoter_pre_shares", "holding.promoter_pre_pct"),
            (_PUBLIC_PATTERN, "holding.public_pre_shares", "holding.public_pre_pct"),
        ):
            hit = finder.first(pattern)
            if hit:
                em.number(
                    shares_key,
                    hit.number("shares"),
                    Unit.SHARES,
                    hit.ref("shares"),
                    details={"holders": hit.group("holders")},
                )
                em.number(
                    pct_key,
                    hit.number("pct"),
                    Unit.PERCENT,
                    hit.ref("pct"),
                    details={"basis": "as a % of total shares, SCRR basis, as printed"},
                )
            else:
                em.not_found(shares_key, "no shareholding-pattern row (A)/(B)")

    # ------------------------------------------------------------------ restated statements

    def _summary_financials(self, em: Emitter, ctx: DocumentContext) -> None:
        pages = self._chapter(ctx, r"^SUMMARY FINANCIAL INFORMATION$", (88, 100))
        carried_unit: Unit | None = None
        for number in pages:
            for table in extract_statement_tables(ctx.page(number)):
                unit = table.unit.unit if table.unit else carried_unit
                carried_unit = unit or carried_unit
                self._statement(em, ctx, table, unit)

    @staticmethod
    def _kind(table: StatementTable) -> str:
        kinds = {p.kind for p in table.periods if p is not None}
        labels = [r.label for r in table.rows]
        if kinds == {"AS_AT"}:
            return "bs"
        if any(re.search(r"Operating Activities", label, re.I) for label in labels):
            return "cf"
        if any(re.match(r"^Revenue from Operations$", label, re.I) for label in labels):
            return "pnl"
        return "unknown"

    def _statement(
        self, em: Emitter, ctx: DocumentContext, table: StatementTable, unit: Unit | None
    ) -> None:
        kind = self._kind(table)
        mapping = {"bs": _BALANCE, "pnl": _PNL, "cf": _CASHFLOW}.get(kind)
        if mapping is None:
            return
        for row in table.rows:
            label = re.sub(r"^[-–\s]+", "", row.label)
            for pattern, key in mapping:
                if not re.search(pattern, label, re.I):
                    continue
                per_share = key in _PER_SHARE
                row_unit = Unit.INR_PER_SHARE if per_share else unit
                if row_unit is None:
                    em.note(
                        "skipped",
                        f"{key}: table has no stated unit (nor one carried from above)",
                        key=key,
                        page=table.page,
                    )
                    break
                for cell in row.cells:
                    if cell.period is None:
                        em.note(
                            "skipped",
                            f"{key}: column {cell.column} has no readable period",
                            key=key,
                            page=table.page,
                        )
                        continue
                    spec = get_spec(key)
                    want_point = spec.periodic == "point"
                    if want_point != (cell.period.kind == "AS_AT"):
                        continue
                    refs = [*row.row.label_cells(), cell.cell]
                    em.number(
                        key,
                        cell.number,
                        row_unit,
                        ref_for_cells(refs, table.page, row.row.method),
                        period=cell.period,
                        basis=BASIS,
                        details={"row_label": row.label},
                    )
                break

    # ------------------------------------------------------------------ basis for offer price

    def _basis_for_offer_price(self, em: Emitter, ctx: DocumentContext) -> None:
        pages = self._chapter(ctx, r"^BASIS FOR OFFER PRICE$", (138, 160))
        finder = Finder(ctx, pages=pages)
        blank = finder.first(_PRICE_BAND_BLANK)
        if blank:
            for group, key in (("lo", "issue.price_band_low"), ("hi", "issue.price_band_high")):
                parsed = parse_cell(blank.group(group))
                if parsed is not None:
                    em.number(key, parsed, Unit.INR_PER_SHARE, blank.ref(group))
        peers = finder.first(_PEER_RANGE)
        if peers:
            em.number("valuation.peer_pe_high", peers.number("hi"), Unit.TIMES, peers.ref("hi"))
            em.number("valuation.peer_pe_low", peers.number("lo"), Unit.TIMES, peers.ref("lo"))
            em.number(
                "valuation.peer_pe_average", peers.number("avg"), Unit.TIMES, peers.ref("avg")
            )
        for number in pages:
            tables = ctx.ruled_tables(number)
            for table in sorted(tables, key=lambda t: t.bbox[1]):
                self._ruled_basis_table(em, table)

    def _ruled_basis_table(self, em: Emitter, table: RuledTable) -> None:
        grid = table.texts()
        head = " ".join(" ".join(r) for r in grid[:3]).lower()
        if "name of the company" in head:  # before the RoNW test: its header has "RoNW (%)" too
            self._peers(em, table)
        elif "basic eps" in head and "diluted eps" in head:
            self._weighted(
                em, table, "valuation.eps_weighted_diluted", Unit.INR_PER_SHARE, take_last=True
            )
        elif "ronw (%)" in head:
            self._weighted(em, table, "valuation.ronw_weighted", Unit.PERCENT, take_last=True)
        elif "p/e at the floor price" in head:
            self._pe_blanks(em, table)
        elif "amount" in head and any("As on" in " ".join(r) for r in grid):
            self._nav(em, table)
        elif "key performance" in head and "for the period ended" in head:
            self._kpis(em, table)

    @staticmethod
    def _non_empty(cells: Iterable[RuledCell | None]) -> list[RuledCell]:
        return [c for c in cells if c is not None and c.text.strip()]

    def _weighted(
        self, em: Emitter, table: RuledTable, key: str, unit: Unit, *, take_last: bool
    ) -> None:
        for r_index, texts in enumerate(table.texts()):
            if texts and texts[0].lower().startswith("weighted average"):
                cells = self._non_empty(table.rows[r_index])[1:]
                numeric: list[tuple[RuledCell, ParsedNumber]] = []
                for c in cells:
                    parsed_cell = parse_cell(c.text)
                    if parsed_cell is not None and parsed_cell.is_value:
                        numeric.append((c, parsed_cell))
                if numeric:
                    cell, parsed = numeric[-1] if take_last else numeric[0]
                    em.number(key, parsed, unit, ref_for_ruled_cell(table.page, cell))

    def _pe_blanks(self, em: Emitter, table: RuledTable) -> None:
        for r_index, texts in enumerate(table.texts()):
            if "diluted eps" in " ".join(texts).lower():
                cells = self._non_empty(table.rows[r_index])[1:]
                for cell, key in zip(
                    cells,
                    ("valuation.pe_floor_reported", "valuation.pe_cap_reported"),
                    strict=False,
                ):
                    parsed = parse_cell(cell.text)
                    if parsed is not None:
                        em.number(key, parsed, Unit.TIMES, ref_for_ruled_cell(table.page, cell))

    def _nav(self, em: Emitter, table: RuledTable) -> None:
        for r_index, texts in enumerate(table.texts()):
            if not texts or not texts[0].startswith("As on"):
                continue
            when = parse_date(texts[0])
            cells = self._non_empty(table.rows[r_index])
            parsed = parse_cell(cells[-1].text) if len(cells) > 1 else None
            if when and parsed is not None and parsed.is_value:
                em.number(
                    "kpi.nav_per_share",
                    parsed,
                    Unit.INR_PER_SHARE,
                    ref_for_ruled_cells(table.page, cells),
                    period=as_at(when),
                )

    def _peers(self, em: Emitter, table: RuledTable) -> None:
        header = " ".join(" ".join(r) for r in table.texts()[:4]).lower()
        if any(word not in header for word in ("revenue", "closing price", "p/e", "nav")):
            em.note("skipped", "peer table header not as expected", page=table.page)
            return
        for row in table.rows:
            cells = self._non_empty(row)
            if len(cells) != 10 or not parse_cell(cells[2].text):
                continue
            name = " ".join(cells[0].text.split())
            if name.lower().startswith("our company"):
                continue
            # cells: name, basis, revenue, face value, price, P/E, EPS basic, EPS diluted, RoNW, NAV
            fields = (
                "peer.revenue",
                "peer.face_value",
                "peer.closing_price",
                "peer.pe",
                None,
                "peer.eps_diluted",
                "peer.ronw",
                "peer.nav_per_share",
            )
            units = (
                Unit.INR_MILLION,
                Unit.INR_PER_SHARE,
                Unit.INR_PER_SHARE,
                Unit.TIMES,
                None,
                Unit.INR_PER_SHARE,
                Unit.PERCENT,
                Unit.INR_PER_SHARE,
            )
            for cell, key, unit in zip(cells[2:], fields, units, strict=True):
                if key is None or unit is None:
                    continue
                parsed = parse_cell(cell.text)
                if parsed is not None:
                    em.number(key, parsed, unit, ref_for_ruled_cell(table.page, cell), entity=name)

    def _kpis(self, em: Emitter, table: RuledTable) -> None:
        """The company's own KPI table: one row per KPI, one column per period.

        The comparison tables against listed peers repeat these figures one period at a time;
        they are not read, so nothing is stated twice.
        """
        grid = table.texts()
        date_row = next(
            (r for r in grid[:3] if sum(bool(re.search(r"20\d\d", c)) for c in r) >= 3), None
        )
        if date_row is None:
            em.note("skipped", "KPI table: no row of period dates", page=table.page)
            return
        dates = [c.rstrip("#* ") for c in date_row if re.search(r"20\d\d", c)]
        periods: list[Period | None] = []
        for d in dates:
            found = columns_from_header(f"For the period ended {d}")
            periods.append(found[-1] if found else None)
        units = {"%", "times", "no of days"}
        for row in table.rows:
            cells = self._non_empty(row)
            if len(cells) < 4 or not cells[0].text.strip().isdigit():
                continue
            # The unit cell ("%", "INR million") splits the wrapped label from the figures.
            unit_at = next(
                (
                    k
                    for k in range(2, len(cells))
                    if cells[k].text.strip().lower() in units or "million" in cells[k].text.lower()
                ),
                None,
            )
            if unit_at is None or len(cells) - unit_at - 1 != len(periods):
                continue
            label = " ".join(" ".join(c.text for c in cells[1:unit_at]).split())
            label = re.sub(r"\s*\(\d+\)", "", label).strip()  # footnote numbers: "EBITDA(5)"
            unit_text = cells[unit_at].text.lower()
            for pattern, key, unit in _KPI_ROWS:
                if not re.match(pattern, label, re.I):
                    continue
                row_unit = unit
                if row_unit is None and "million" in unit_text:
                    row_unit = Unit.INR_MILLION
                if row_unit is None:
                    em.note(
                        "skipped",
                        f"{key}: KPI unit {unit_text!r} not understood",
                        key=key,
                        page=table.page,
                    )
                    break
                for cell, period in zip(cells[unit_at + 1 :], periods, strict=True):
                    parsed = parse_cell(cell.text)
                    if period is None or parsed is None or not parsed.is_value:
                        continue
                    refs = [*cells[1:unit_at], cell]
                    em.number(
                        key,
                        parsed,
                        row_unit,
                        ref_for_ruled_cells(table.page, refs),
                        period=period,
                        basis=BASIS,
                        details={"kpi": label},
                    )
                break
