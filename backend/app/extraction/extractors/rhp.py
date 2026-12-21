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
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pymupdf

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.catalog import get_spec
from app.extraction.context import DocumentContext, PageSource, RuledCell, RuledTable
from app.extraction.extractors.common import (
    Finder,
    number_of,
    ref_for_ruled_cell,
    ref_for_ruled_cells,
)
from app.extraction.numbers import ParsedNumber, parse_cell
from app.extraction.pages import Cell, EvidenceRef, ref_for_cells
from app.extraction.periods import (
    Period,
    as_at,
    columns_from_header,
    find_dates,
    parse_date,
)
from app.extraction.tables import StatementTable, extract_statement_tables
from app.extraction.units import Unit, detect_money_unit, unit_after_number
from app.models import DocumentType, ExtractionMethod, ValidationStatus

BASIS = "consolidated_restated"  # what the Summary Financial Information chapter presents
# Accounting basis as printed in a statement's heading. Most specific first.
_BASIS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"restated\s+(?:summary\s+)?consolidated", re.I), "consolidated_restated"),
    (re.compile(r"restated\s+(?:summary\s+)?standalone", re.I), "standalone_restated"),
    (re.compile(r"\bconsolidated\b", re.I), "consolidated"),
    (re.compile(r"\bstandalone\b", re.I), "standalone"),
)
_COUNT = r"\d{1,3}(?:,\d{2,3})*"
_APOS = "'’"

_RHP_DATE = re.compile(
    r"RED\s+HERRING\s+PROSPECTUS\s+Dated:?\s+(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})", re.I
)
_ISSUER = re.compile(
    r"\n(?P<v>[A-Z][A-Z0-9 &.\-]{2,60}\sLIMITED)\s*\n\s*"
    r"CORPORATE\s+IDENTI(?:TY|FICATION)\s+NUMBER",
    re.I,
)
_CIN = re.compile(
    r"CORPORATE\s+IDENTI(?:TY|FICATION)\s+NUMBER:\s*(?P<v>[A-Z]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})",
    re.I,
)
_PROMOTERS = re.compile(
    rf"(?:THE\s+|OUR\s+)?PROMOTERS?(?:\s+OF\s+OUR\s+COMPANY)?:"
    rf"\s*(?P<v>[A-Z][A-Z ,.{_APOS}]+?)\s*\n",
    re.I,
)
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
_LISTING_SENTENCE = re.compile(
    r"proposed\s+to\s+be\s+listed\s+on\s+(?:the\s+)?(?:Stock\s+Exchanges,\s+being\s+)?"
    r"(?P<a>BSE\s+Limited).{0,40}?\s+and\s+(?:the\s+)?"
    r"(?P<b>National\s+Stock\s+Exchange\s+of\s+India\s+Limited)",
    re.I | re.S,
)
_FACE_VALUE = re.compile(
    r"Equity\s+Shares\s+of\s+(?:the\s+)?face\s+value\s+of\s+(?:Rs\.?|INR|₹)\s*(?P<fv>\d+(?:\.\d+)?)"
    r"\s+each",
    re.I,
)
_OFS_COVER = re.compile(
    rf"THROUGH\s+AN\s+OFFER\s+FOR\s+SALE\s+OF\s+UP\s+TO\s+(?P<n>{_COUNT})\s+EQUITY\s+SHARES", re.I
)
_BID_DATES = (
    (
        "issue.date_anchor",
        re.compile(
            r"Anchor\s+Investor\s+Bidding\s+Date(?:\s*\(\d\))?\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})",
            re.I,
        ),
    ),
    (
        "issue.date_open",
        re.compile(
            r"Bid\s*/\s*Offer\s+opens\s+on(?:\s*\(\d\))?\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})",
            re.I,
        ),
    ),
    (
        "issue.date_close",
        re.compile(
            r"Bid\s*/\s*Offer\s+closes\s+on(?:\s*\(\d\))?\s+\w+,\s*(?P<d>[A-Za-z]+\s+\d{1,2},\s*\d{4})",
            re.I,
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
_PRE_ONLY = re.compile(
    rf"Equity\s+Shares\s+outstanding\s+prior\s+to\s+the\s+Offer(?:(?!\[●\]).){{0,120}}?"
    rf"(?P<n>{_COUNT})\s+Equity\s+Shares",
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
_OBJECTS = re.compile(
    r"(?P<v>The\s+objects\s+of\s+the\s+(?:Offer|Issue)\s+are\s+.{20,900}?\.)(?=\s+[A-Z]|\s*$)",
    re.I | re.S,
)
_OFFER_EXPENSES = re.compile(
    r"Offer\s+expenses\s+are\s+estimated\s+to\s+be\s+(?:approximately\s+)?(?:₹|Rs\.?|INR)\s*"
    r"(?P<n>\[\W*\]|\d[\d,]*(?:\.\d+)?)\s*(?P<u>million|crore|lakhs?)",
    re.I,
)
_PERIOD_WORD = (
    r"(?P<m>\d{1,2}|one|two|three|six|nine|twelve|eighteen|twenty[\s-]+four|thirty[\s-]+six)"
)
_LOCKIN_PATTERNS = (
    (
        "lockin.promoter_contribution_months",
        re.compile(
            r"aggregate\s+of\s+(?P<pct>\d+(?:\.\d+)?)\s*%\s+of\s+the\s+fully\s+diluted\s+post-?\s*Offer"
            rf".{{0,200}}?minimum\s+promoters?\W{{0,2}}\s+contribution\s+and\s+locked-?\s*in\s+for\s+a\s+period\s+of\s+{_PERIOD_WORD}\s+months",
            re.I | re.S,
        ),
    ),
    (
        "lockin.promoter_excess_months",
        re.compile(
            r"in\s+excess\s+of\s+(?:the\s+)?(?:minimum\s+)?Promoters?\W{0,2}\s+Contribution,?\s+shall\s+be\s+"
            rf"locked\s*-?\s*in\s+for\s+a\s+period\s+of\s+{_PERIOD_WORD}\s+months",
            re.I | re.S,
        ),
    ),
    (
        "lockin.pre_offer_others_months",
        re.compile(
            r"pre-?\s*Offer\s+Equity\s+Share\s+capital\s+of\s+our\s+Company\s+held\s+by\s+persons\s+other\s+than"
            rf"\s+our\s+Promoters.{{0,160}}?locked\s*-?\s*in\s+for\s+a\s+period\s+of\s+{_PERIOD_WORD}\s+months",
            re.I | re.S,
        ),
    ),
)
_ANCHOR_LOCKIN = re.compile(
    r"50\s*%\s+of\s+the\s+Equity\s+Shares\s+Allotted\s+to\s+Anchor\s+Investors.{0,80}?locked\s*-?\s*in\s+for"
    r"\s+a\s+period\s+(?:of\s+)?(?P<a>\d{1,3})\s+days.{0,200}?remaining\s+50\s*%.{0,160}?"
    r"period\s+(?:of\s+)?(?P<b>\d{1,3})\s+days",
    re.I | re.S,
)
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "six": 6, "nine": 9, "twelve": 12, "eighteen": 18,
    "twenty four": 24, "thirty six": 36,
}  # fmt: skip
_STRENGTHS_TITLE = re.compile(r"^OUR\s+(COMPETITIVE\s+)?STRENGTHS$", re.I)
_STRATEGIES_TITLE = re.compile(r"^OUR\s+(BUSINESS\s+)?STRATEGIES$", re.I)
_RISK_HEADING = re.compile(r"^(?P<n>\d{1,3})\.$")
_RISK_CATEGORY = re.compile(
    r"^(?:(?:internal|external)\s+risk\s+factors?|risks?\s+(?:relat\w+|in\s+relation)\s+to\s+.{3,70})$",
    re.I,
)
_SELLER_SHARES = re.compile(rf"Up\s+to\s+(?P<n>{_COUNT})\s+Equity\s+Shares", re.I)
_COVER_SELLER_ROW = re.compile(
    rf"^(?P<name>.+?)\s+(?P<kind>(?:Promoter(?:\s+Group)?|Investor)\s+Selling\s+Shareholder)"
    rf"\s+Up\s+to\s+(?P<n>{_COUNT})\s+Equity\s+Shares\b",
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
    (r"(?:^|\b)Equity Share Capital$", "fin.equity_share_capital"),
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
    (r"^Finance Costs?$", "fin.finance_costs"),
    (r"^Depreciation (?:and|&) Amorti[sz]ation(?: Expenses?)?$", "fin.depreciation_amortisation"),
    (r"^Other expenses$", "fin.other_expenses"),
    (r"^Total expenses$", "fin.total_expenses"),
    (
        r"^Profit / \(Loss\) before exceptional and extraordinary items and tax$",
        "fin.pbt_before_exceptional",
    ),
    (r"^Exceptional items$", "fin.exceptional_items"),
    (r"^Restated Profit(?: */ *\(Loss\))? before tax$", "fin.pbt"),
    (r"^Current tax$", "fin.tax_current"),
    (r"^Deferred tax$", "fin.tax_deferred"),
    (r"^Restated Profit for the year, net of Tax$", "fin.pat"),
    (r"^Restated Profit(?: */ *\(Loss\))? After Tax(?: for the (?:year|period))?$", "fin.pat"),
    (r"^Total Comprehensive Income for the period$", "fin.total_comprehensive_income"),
    (r"^Basic earnings per share", "fin.eps_basic"),
    (r"^Basic(?: \(in ₹\))?$", "fin.eps_basic"),
    (r"^Diluted earnings per share", "fin.eps_diluted"),
    (r"^Diluted(?: \(in ₹\))?$", "fin.eps_diluted"),
)
_CASHFLOW: tuple[tuple[str, str], ...] = (
    (r"^Net Cash from Operating Activities", "fin.operating_cash_flow"),
    (r"^Net cash (?:flows? )?.*operating activities$", "fin.operating_cash_flow"),
)
_PER_SHARE = {"fin.eps_basic", "fin.eps_diluted"}

_KPI_ROWS: tuple[tuple[str, str, Unit | None], ...] = (
    (r"^EBITDA$", "kpi.ebitda", None),  # unit read from the row ("₹ million")
    (r"^EBITDA Margin", "kpi.ebitda_margin", Unit.PERCENT),
    (r"^PAT Margin", "kpi.pat_margin", Unit.PERCENT),
    (r"^ROCE", "kpi.roce", Unit.PERCENT),
    (r"^ROE", "kpi.roe", Unit.PERCENT),
)


_ENUMERATOR = re.compile(r"^\s*(?:\(?[ivxlcdm]+\)|[ivxlcdm]+\.|\(?[a-z]\)|\d+\.)\s+", re.I)
_FORMULA_TAIL = re.compile(r"\s*\((?:[IVXA-D]+(?:\s*[+\-]\s*[IVXA-D]+)*|\d+)\)\s*$")


def statement_label(label: str) -> str:
    """A statement row's name without its numbering: "I. Total Income (I+II)" -> "Total Income".

    Prospectuses number rows ("I.", "(i)", "a)") and footnote them ("(1)"); the readers match
    on the name alone.
    """
    cleaned = re.sub(r"^[-–\s]+", "", label)
    for _ in range(2):
        cleaned = _ENUMERATOR.sub("", cleaned)
    return _FORMULA_TAIL.sub("", cleaned).strip()


class RhpExtractor:
    name = "rhp-0.1.0"
    doc_types = (DocumentType.RHP,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.RHP)
        steps = (
            self._cover,
            self._offer,
            self._shareholding,
            self._summary_financials,
            self._basis_for_offer_price,
            self._authority_sellers,
            self._seller_costs,
            self._objects,
            self._lockin,
            self._contingent,
            self._directors,
            self._risk_factors,
            self._strengths_and_strategies,
        )
        for step in steps:
            self._guarded(step, em, ctx)
        return em.output()

    @staticmethod
    def _guarded(
        step: Callable[[Emitter, DocumentContext], None], em: Emitter, ctx: DocumentContext
    ) -> None:
        """Run one reading step so a layout it does not expect costs only that step's facts.

        A prospectus it has never seen can print a number the readers cannot parse (a digit lost
        to OCR) or lay a table out differently. That must leave the other steps' facts intact and
        say what was skipped, never fail the whole document.
        """
        before = (len(em.candidates), len(em.notes))
        try:
            step(em, ctx)
        except (ValueError, ArithmeticError, IndexError, KeyError, AttributeError) as exc:
            del em.candidates[before[0] :]  # keep nothing half-read from the failed step
            name = step.__name__.lstrip("_").replace("_", " ")
            em.note("skipped", f"{name}: could not be read ({type(exc).__name__}: {str(exc)[:80]})")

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
        else:
            # A prospectus whose offer size is still blank ([●]) still prints the face value.
            face = finder.first(_FACE_VALUE)
            if face:
                em.number("issue.face_value", face.number("fv"), Unit.INR_PER_SHARE, face.ref("fv"))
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
        elif not self._managers_by_column(em, finder.ctx):
            em.not_found("issue.lead_managers", "no BOOK RUNNING LEAD MANAGERS block on the cover")
        registrar = finder.first(_REGISTRAR)
        if registrar:
            em.text("issue.registrar", registrar.group("v"), registrar.ref("v"))

    @staticmethod
    def _managers_by_column(em: Emitter, ctx: PageSource) -> bool:
        """Lead managers from the first column of the cover table.

        When the table also holds contact persons and phone numbers on the same lines, the
        names cannot be cut out of the flat text. Their first column can: each name wraps over
        a few lines and ends in "Limited".
        """
        for number in range(1, min(ctx.page_count, 6) + 1):
            page = ctx.page(number)
            heading = next(
                (
                    i
                    for i, r in enumerate(page.rows)
                    if re.fullmatch(r"BOOK RUNNING LEAD MANAGERS", r.text.strip(), re.I)
                ),
                None,
            )
            if heading is None:
                continue
            body = []
            edge: float | None = None  # where the contact-person column starts
            for row in page.rows[heading + 1 : heading + 40]:
                contact = next(
                    (c for c in row.cells if re.match(r"CONTACT PERSON", c.text, re.I)), None
                )
                if contact is not None:
                    edge = contact.bbox[0] - 5
                    continue
                if re.search(r"REGISTRAR|LEGAL COUNSEL|SYNDICATE|BANKER|^[A-Z ]{12,}$", row.text):
                    break
                body.append(row)
            if edge is None:
                continue
            names = [
                [
                    c
                    for c in r.cells
                    if c.bbox[0] < edge
                    and not re.match(r"^(?:NAMES? AND LOGOS?|MANAGERS?)\b", c.text.strip(), re.I)
                ]
                for r in body
            ]
            found = 0
            parts: list[str] = []
            cells: list[Cell] = []
            for line in names:
                if not line:
                    continue
                parts.append(" ".join(c.text.strip() for c in line))
                cells.extend(line)
                if re.search(r"\b(?:Limited|Ltd\.?)$", parts[-1]):
                    name = re.sub(r"\s+", " ", " ".join(parts)).strip()
                    em.text("issue.lead_managers", name, ref_for_cells(cells, number, page.method))
                    found += 1
                    parts, cells = [], []
            if found:
                return True
        return False

    def _listing(self, em: Emitter, finder: Finder) -> None:
        hit = finder.first(_LISTING_SENTENCE.pattern, flags=re.I | re.S)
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
        self._sellers_from_cover_rows(em, ctx)

    @staticmethod
    def _sellers_from_cover_rows(em: Emitter, ctx: DocumentContext) -> None:
        """Recover cover sellers when PDF table detection misses the table's ruling lines."""
        existing_shares = {
            _norm_name(c.entity)
            for c in em.candidates
            if c.field_key == "issue.selling_shareholder_shares" and c.entity
        }
        existing_costs = {
            _norm_name(c.entity)
            for c in em.candidates
            if c.field_key == "issue.selling_shareholder_waca" and c.entity
        }
        for row in ctx.page(1).rows:
            match = _COVER_SELLER_ROW.search(row.text)
            if not match:
                continue
            name = match.group("name").strip()
            normalized = _norm_name(name)
            ref = ref_for_cells(row.cells, row.page, row.method)
            if normalized not in existing_shares:
                em.number(
                    "issue.selling_shareholder_shares",
                    number_of(match.group("n")),
                    Unit.SHARES,
                    ref,
                    entity=name,
                    details={"kind": match.group("kind")},
                )
                existing_shares.add(normalized)
            if normalized in existing_costs:
                continue
            share_cell = next(
                (index for index, cell in enumerate(row.cells) if _SELLER_SHARES.search(cell.text)),
                None,
            )
            if share_cell is None:
                continue
            for cell in reversed(row.cells[share_cell + 1 :]):
                printed = cell.text.strip()
                waca = re.sub(r"[&*^#]+$", "", printed).strip()
                parsed = parse_cell("-" if waca.lower() == "nil" else waca)
                if parsed is None or not parsed.is_value:
                    continue
                em.number(
                    "issue.selling_shareholder_waca",
                    parsed,
                    Unit.INR_PER_SHARE,
                    ref,
                    entity=name,
                    details={"printed": printed},
                )
                existing_costs.add(normalized)
                break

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
            before = finder.first(_PRE_ONLY)
            if before:
                em.number(
                    "capital.pre_offer_shares",
                    before.number("n"),
                    Unit.SHARES,
                    before.ref("n"),
                    details={"note": "the RHP states the count before the Offer; after is blank"},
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
                try:
                    em.number(
                        shares_key,
                        hit.number("shares"),
                        Unit.SHARES,
                        hit.ref("shares"),
                        details={"holders": hit.group("holders")},
                    )
                except ValueError:
                    # A digit lost in the PDF itself: say so rather than guess, and still
                    # read the percentage on the same row.
                    em.note(
                        "skipped",
                        f"{shares_key}: the printed share count '{hit.group('shares')}' is not a "
                        "valid number",
                        key=shares_key,
                        page=hit.ref("shares").page,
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

    @staticmethod
    def statement_basis(text: str) -> tuple[str, str]:
        """The accounting basis a page's statements are on, and how that was decided."""
        found: list[str] = []
        remaining = text
        for pattern, basis in _BASIS_PATTERNS:
            if pattern.search(remaining):
                found.append(basis)
                remaining = pattern.sub(" ", remaining)
        if not found:
            return BASIS, "chapter default: the page does not print a basis"
        if len({b.replace("_restated", "") for b in found}) > 1:
            return found[0], "ambiguous: the page names " + " and ".join(found)
        return found[0], "printed on the page"

    def _summary_financials(self, em: Emitter, ctx: DocumentContext) -> None:
        pages = self._chapter(
            ctx,
            r"^SUMMARY(?: OF)?(?: RESTATED)?(?: CONSOLIDATED)? FINANCIAL INFORMATION$",
            (88, 100),
        )
        carried_unit: Unit | None = None
        for number in pages:
            view = ctx.page(number)
            basis, how = self.statement_basis(view.text)
            for table in extract_statement_tables(view):
                unit = table.unit.unit if table.unit else carried_unit
                carried_unit = unit or carried_unit
                self._statement(em, ctx, table, unit, basis, how)

    @staticmethod
    def _kind(table: StatementTable) -> str:
        kinds = {p.kind for p in table.periods if p is not None}
        labels = [r.label for r in table.rows]
        if kinds == {"AS_AT"}:
            return "bs"
        if any(re.search(r"Operating Activities", label, re.I) for label in labels):
            return "cf"
        if any(
            re.match(r"^Revenue from Operations$", statement_label(label), re.I) for label in labels
        ):
            return "pnl"
        return "unknown"

    def _statement(
        self,
        em: Emitter,
        ctx: DocumentContext,
        table: StatementTable,
        unit: Unit | None,
        basis: str = BASIS,
        basis_source: str = "chapter default",
    ) -> None:
        kind = self._kind(table)
        mapping = {"bs": _BALANCE, "pnl": _PNL, "cf": _CASHFLOW}.get(kind)
        if mapping is None:
            return
        borrowings_rows = 0
        cash_rows: dict[str, Any] = {}
        for row in table.rows:
            label = statement_label(row.label)
            if kind == "bs" and re.fullmatch(r"Cash and cash equivalents", label, re.I):
                cash_rows["cash"] = row
            elif kind == "bs" and re.fullmatch(
                r"Bank balances other than cash and cash equivalents", label, re.I
            ):
                cash_rows["bank"] = row
            rows_mapping = mapping
            if kind == "bs" and re.fullmatch(r"Borrowings", label, re.I):
                # Schedule III lists "Borrowings" under non-current, then again under current.
                borrowings_rows += 1
                forced = {1: "fin.borrowings_long_term", 2: "fin.borrowings_short_term"}.get(
                    borrowings_rows
                )
                if forced is None:
                    continue
                rows_mapping = ((r".*", forced),)
            for pattern, key in rows_mapping:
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
                    candidate = em.number(
                        key,
                        cell.number,
                        row_unit,
                        ref_for_cells(refs, table.page, row.row.method),
                        period=cell.period,
                        basis=basis,
                        details={"row_label": row.label, "basis_source": basis_source},
                    )
                    if (
                        candidate is not None
                        and basis_source.startswith("ambiguous")
                        and not candidate.is_placeholder
                    ):
                        candidate.status = ValidationStatus.NEEDS_REVIEW
                break
        self._cash_and_bank(em, table, cash_rows, unit, basis, basis_source)

    @staticmethod
    def _cash_and_bank(
        em: Emitter,
        table: StatementTable,
        rows: dict[str, Any],
        unit: Unit | None,
        basis: str,
        basis_source: str,
    ) -> None:
        """Cash and bank balances, when the statement prints them as two rows.

        The catalogue field is their total. Adding two printed figures is arithmetic the code
        does exactly; the fact cites both cells and is marked for the reviewer to confirm.
        """
        if "cash" not in rows or "bank" not in rows or unit is None:
            return
        if em.has("fin.cash_and_bank"):
            return  # the statement prints the total itself
        for cash, bank in zip(rows["cash"].cells, rows["bank"].cells, strict=False):
            if cash.period is None or cash.period != bank.period:
                continue
            if (
                cash.period.kind != "AS_AT"
                or cash.number.value is None
                or bank.number.value is None
            ):
                continue
            total = cash.number.value + bank.number.value
            refs = [
                *rows["cash"].row.label_cells(),
                cash.cell,
                *rows["bank"].row.label_cells(),
                bank.cell,
            ]
            candidate = em.decimal(
                "fin.cash_and_bank",
                total,
                unit,
                f"{cash.number.raw} + {bank.number.raw}",
                ref_for_cells(refs, table.page, rows["cash"].row.method),
                period=cash.period,
                basis=basis,
                decimals=max(cash.number.decimals or 0, bank.number.decimals or 0),
                details={
                    "derived": True,
                    "reason": "cash and cash equivalents plus other bank balances, two rows",
                    "basis_source": basis_source,
                },
            )
            candidate.status = ValidationStatus.NEEDS_REVIEW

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

    # ------------------------------------------------------------------ the full seller list

    def _authority_sellers(self, em: Emitter, ctx: DocumentContext) -> None:
        """Selling shareholders the cover leaves out, from "Authority for the Offer".

        The cover table may list only some sellers and point to the complete list. Its rows are
        matched to the cover by name, or (for a short defined name such as "XYZ India") by a
        share count no other unmatched seller has. A matched seller with the same count is not
        stated twice; a different count is emitted under the cover's name, so it is flagged as a
        conflict. Sellers not on the cover are added.
        """
        pages = self._chapter(ctx, r"OTHER REGULATORY AND STATUTORY DISCLOSURES", (455, 480))
        rows: list[tuple[str, ParsedNumber, int, list[RuledCell]]] = []
        for number in pages:
            for table in ctx.ruled_tables(number):
                grid = table.texts()
                head = " ".join(" ".join(r) for r in grid[:2]).lower()
                if "selling shareholder" not in head or "offered shares" not in head:
                    continue
                for r_index, texts in enumerate(grid[1:], start=1):
                    shares = _SELLER_SHARES.search(texts[1]) if len(texts) > 1 else None
                    name = _clean_name(texts[0]) if texts else ""
                    if not shares or not name:
                        continue
                    cells = self._non_empty(table.rows[r_index])[:2]
                    rows.append((name, number_of(shares.group("n")), table.page, cells))
        if not rows:
            em.not_found("issue.selling_shareholder_shares", "no 'Authority for the Offer' table")
            return
        cover = {
            _norm_name(c.entity or ""): c
            for c in em.candidates
            if c.field_key == "issue.selling_shareholder_shares" and c.entity
        }
        unmatched_cover = dict(cover)
        pending: list[tuple[str, ParsedNumber, int, list[RuledCell]]] = []
        for row in rows:
            found = unmatched_cover.pop(_norm_name(row[0]), None)
            if found is None:
                pending.append(row)
            elif found.value != row[1].value:
                self._emit_seller(em, row, entity=found.entity or row[0])
        for row in pending:
            same_count = [c for c in unmatched_cover.values() if c.value == row[1].value]
            rivals = [r for r in pending if r[1].value == row[1].value]
            if len(same_count) == 1 and len(rivals) == 1:
                match = same_count[0]
                unmatched_cover.pop(_norm_name(match.entity or ""))
                em.note(
                    "matched",
                    f"'{row[0]}' in Authority for the Offer is '{match.entity}' on the cover "
                    "(same offered shares)",
                    key="issue.selling_shareholder_shares",
                    page=row[2],
                )
                continue
            self._emit_seller(em, row, entity=row[0])

    @staticmethod
    def _emit_seller(
        em: Emitter,
        row: tuple[str, ParsedNumber, int, list[RuledCell]],
        *,
        entity: str,
    ) -> None:
        name, shares, page, cells = row
        details: dict[str, object] = {"table": "Authority for the Offer", "complete_list": True}
        if entity != name:
            details["printed_name"] = name
        em.number(
            "issue.selling_shareholder_shares",
            shares,
            Unit.SHARES,
            ref_for_ruled_cells(page, cells),
            entity=entity,
            details=details,
        )

    def _seller_costs(self, em: Emitter, ctx: DocumentContext) -> None:
        """Cost of acquisition for sellers that have none yet, from the Capital Structure table."""
        sellers = {
            c.entity: c
            for c in em.candidates
            if c.field_key == "issue.selling_shareholder_shares" and c.entity
        }
        costed = {
            c.entity for c in em.candidates if c.field_key == "issue.selling_shareholder_waca"
        }
        wanted = {name for name in sellers if name not in costed}
        if not wanted:
            return
        for number in self._chapter(ctx, r"^CAPITAL STRUCTURE$", (105, 140)):
            for table in ctx.ruled_tables(number):
                grid = table.texts()
                head = " ".join(" ".join(r) for r in grid[:9]).lower()
                if "name" not in head or "weighted average" not in head:
                    continue
                if "cost of acquisition" not in " ".join(head.split()):
                    continue
                for row in table.rows:
                    cells = self._non_empty(row)
                    if len(cells) < 4 or not re.fullmatch(r"\d{1,3}\.", cells[0].text.strip()):
                        continue
                    name = _clean_name(cells[1].text)
                    entity = next((w for w in wanted if _same_party(w, name)), None)
                    if entity is None:
                        continue
                    printed = cells[3].text.strip()
                    waca = re.sub(r"[&*^#]+$", "", printed).strip()
                    parsed = parse_cell("-" if waca.lower() == "nil" else waca)
                    if parsed is None or not parsed.is_value:
                        em.note(
                            "skipped",
                            f"{entity}: cost of acquisition printed as {printed!r}",
                            key="issue.selling_shareholder_waca",
                            page=table.page,
                        )
                        continue
                    em.number(
                        "issue.selling_shareholder_waca",
                        parsed,
                        Unit.INR_PER_SHARE,
                        ref_for_ruled_cells(table.page, [cells[1], cells[3]]),
                        entity=entity,
                        details={"printed": printed, "printed_name": name},
                    )
                    wanted.discard(entity)

    # ------------------------------------------------------------------ objects, lock-in

    def _objects(self, em: Emitter, ctx: DocumentContext) -> None:
        finder = Finder(
            ctx, pages=self._chapter(ctx, r"^OBJECTS OF THE (?:OFFER|ISSUE)$", (135, 145))
        )
        objects = finder.first(_OBJECTS)
        if objects:
            em.text("issue.objects", objects.group("v"), objects.ref("v"))
        else:
            em.not_found("issue.objects", "no 'The objects of the Offer are' sentence")
        expenses = finder.first(_OFFER_EXPENSES)
        if expenses:
            unit = unit_after_number(" " + expenses.group("u"))
            parsed = parse_cell(expenses.group("n"))
            if unit is not None and parsed is not None:
                em.number("issue.offer_expenses", parsed, unit, expenses.ref("n", "u"))

    def _lockin(self, em: Emitter, ctx: DocumentContext) -> None:
        finder = Finder(ctx, pages=self._chapter(ctx, r"^CAPITAL STRUCTURE$", (105, 140)))
        for key, pattern in _LOCKIN_PATTERNS:
            hit = finder.first(pattern)
            months = _period_number(hit.group("m")) if hit else None
            if hit is None or months is None:
                em.not_found(key, "lock-in sentence not found in Capital Structure")
                continue
            em.decimal(key, Decimal(months), Unit.MONTHS, hit.group("m"), hit.ref("m"))
            if key == "lockin.promoter_contribution_months":
                em.number(
                    "lockin.promoter_contribution_pct",
                    hit.number("pct"),
                    Unit.PERCENT,
                    hit.ref("pct"),
                    details={"basis": "fully diluted post-offer equity share capital"},
                )
        anchor = finder.first(_ANCHOR_LOCKIN)
        if anchor:
            for group, key in (
                ("a", "lockin.anchor_first_half_days"),
                ("b", "lockin.anchor_second_half_days"),
            ):
                em.number(key, anchor.number(group), Unit.DAYS, anchor.ref(group))
        else:
            em.not_found("lockin.anchor_first_half_days", "no anchor lock-in sentence")

    # ------------------------------------------------------------------ contingent liabilities

    def _contingent(self, em: Emitter, ctx: DocumentContext) -> None:
        """The summary table, the disputed dues in its notes, and the commitments below it.

        Each table carries its own unit; the 'as at' date is the one printed on the summary.
        """
        pages = self._chapter(ctx, r"^SUMMARY OF CONTINGENT LIABILITIES$", (95, 100))
        when: Period | None = None
        found = False
        for number in pages:
            page_unit = detect_money_unit(Finder(ctx, pages=[number]).text(number).text)
            for table in sorted(ctx.ruled_tables(number), key=lambda t: t.bbox[1]):
                grid = table.texts()
                head = " ".join(" ".join(r) for r in grid[:3])
                detected = detect_money_unit(head)
                unit = detected.unit if detected else (page_unit.unit if page_unit else None)
                labels = " ".join(r[1] if len(r) > 1 else "" for r in grid).lower()
                dates = find_dates(head)
                if dates and when is None:
                    when = as_at(dates[0].value)
                if unit is None or when is None:
                    continue
                if "name of the statute" in head.lower():
                    found |= self._disputed_dues(em, table, unit, when)
                elif "commitments" in labels:
                    found |= self._commitments(em, table, unit, when)
                elif "particulars" in head.lower():
                    found |= self._contingent_summary(em, table, unit, when)
        if not found:
            em.not_found("contingent.total", "no contingent liabilities summary table")

    def _contingent_summary(self, em: Emitter, table: RuledTable, unit: Unit, when: Period) -> bool:
        emitted = False
        for r_index, _texts in enumerate(table.texts()):
            cells = self._non_empty(table.rows[r_index])
            if len(cells) < 2:
                continue
            label = " ".join(cells[0].text.split())
            parsed = parse_cell(cells[-1].text)
            if parsed is None or not parsed.is_value or parse_cell(label) is not None:
                continue
            ref = ref_for_ruled_cells(table.page, [cells[0], cells[-1]])
            if re.fullmatch(r"total", label, re.I):
                em.number("contingent.total", parsed, unit, ref, period=when)
            else:
                em.number("contingent.item", parsed, unit, ref, period=when, entity=label)
            emitted = True
        return emitted

    def _disputed_dues(self, em: Emitter, table: RuledTable, unit: Unit, when: Period) -> bool:
        """Disputed dues not provided for, one row per statute and period; columns by header."""
        grid = table.texts()
        width = max(len(r) for r in grid)
        header = [
            " ".join(" ".join(r[c] for r in grid[:2] if c < len(r)).split()).lower()
            for c in range(width)
        ]

        def column(word: str) -> int | None:
            return next((c for c, h in enumerate(header) if word in h), None)

        at = {w: column(w) for w in ("statute", "amount", "nature", "period", "forum")}
        statute_at, amount_at = at["statute"], at["amount"]
        if statute_at is None or amount_at is None:
            em.note("skipped", "disputed dues table: no statute / amount column", page=table.page)
            return False

        def text_at(texts: list[str], key: str) -> str:
            index = at[key]
            return (
                " ".join(texts[index].split()) if index is not None and index < len(texts) else ""
            )

        emitted = False
        for r_index, texts in enumerate(grid):
            if amount_at >= len(texts):
                continue
            parsed = parse_cell(texts[amount_at])
            statute = text_at(texts, "statute")
            if parsed is None or not parsed.is_value or not statute:
                continue
            relates_to = text_at(texts, "period")
            cells = [c for c in table.rows[r_index] if c is not None and c.text.strip()]
            em.number(
                "contingent.disputed_dues",
                parsed,
                unit,
                ref_for_ruled_cells(table.page, cells),
                period=when,
                entity=f"{statute} ({relates_to})" if relates_to else statute,
                details={"nature": text_at(texts, "nature"), "forum": text_at(texts, "forum")},
            )
            emitted = True
        return emitted

    def _commitments(self, em: Emitter, table: RuledTable, unit: Unit, when: Period) -> bool:
        emitted = False
        for r_index, _texts in enumerate(table.texts()):
            cells = self._non_empty(table.rows[r_index])
            label_cell = next((c for c in cells if re.search(r"commitments", c.text, re.I)), None)
            parsed = parse_cell(cells[-1].text) if cells else None
            if label_cell is None or parsed is None or not parsed.is_value:
                continue
            key = (
                "contingent.capital_commitments"
                if re.match(r"\s*capital\s+commitments", label_cell.text, re.I)
                else "contingent.other_commitments"
            )
            em.number(
                key,
                parsed,
                unit,
                ref_for_ruled_cells(table.page, [label_cell, cells[-1]]),
                period=when,
                details={"row_label": " ".join(label_cell.text.split())},
            )
            emitted = True
        return emitted

    # ------------------------------------------------------------------ board of directors

    def _directors(self, em: Emitter, ctx: DocumentContext) -> None:
        """Name, designation and DIN from the General Information board table.

        The table also prints each director's home address; that column is never read.
        """
        found = False
        for number in self._chapter(ctx, r"^GENERAL INFORMATION$", (95, 112)):
            for table in ctx.ruled_tables(number):
                grid = table.texts()
                if not grid:
                    continue
                header = [" ".join(c.split()).lower() for c in grid[0]]
                if "name" not in header or "designation" not in header or "din" not in header:
                    continue
                at = {h: header.index(h) for h in ("name", "designation", "din")}
                for r_index, texts in enumerate(grid[1:], start=1):
                    din = texts[at["din"]].strip() if len(texts) > at["din"] else ""
                    if not re.fullmatch(r"\d{8}", din):
                        continue
                    row = table.rows[r_index]
                    name_cell, role_cell, din_cell = (
                        row[at[h]] for h in ("name", "designation", "din")
                    )
                    if name_cell is None or role_cell is None or din_cell is None:
                        continue
                    name = _clean_name(name_cell.text)
                    role = re.sub(r"[*#^]+$", "", " ".join(role_cell.text.split())).strip()
                    em.text(
                        "director.designation",
                        role,
                        ref_for_ruled_cells(table.page, [name_cell, role_cell]),
                        entity=name,
                    )
                    em.text(
                        "director.din",
                        din,
                        ref_for_ruled_cells(table.page, [name_cell, din_cell]),
                        entity=name,
                    )
                    found = True
        if not found:
            em.not_found("director.designation", "no Name / Designation / DIN board table")

    # ------------------------------------------------------------------ risk factors

    def _risk_factors(self, em: Emitter, ctx: DocumentContext) -> None:
        """Every numbered risk factor heading, in order, with its category.

        A heading is a row that starts with the next number ("12.") and the rows below it that
        keep its hanging indent. Requiring the numbers to run in sequence keeps numbered lists
        inside a risk factor's body text (tables of delays, notes "1.") out.
        """
        pages = self._chapter(ctx, r"RISK FACTORS$", (20, 90))
        last = 0
        category: str | None = None
        for number in pages:
            page = ctx.page(number)
            rows = page.rows
            i = 0
            while i < len(rows):
                words = [w for c in rows[i].cells for w in (c.words or ())]
                text = " ".join(rows[i].text.split())
                if _RISK_CATEGORY.match(text):
                    category = text
                head = _RISK_HEADING.match(words[0].text) if len(words) > 1 else None
                if head is None or int(head.group("n")) != last + 1:
                    i += 1
                    continue
                indent = words[1].bbox[0]
                parts = [" ".join(w.text for w in words[1:])]
                heading_cells = list(rows[i].cells)
                j = i + 1
                while j < len(rows) and j - i <= 10:
                    first = min(rows[j].cells, key=lambda c: c.bbox[0])
                    above = max(c.bbox[3] for c in rows[j - 1].cells)
                    if abs(first.bbox[0] - indent) > 3 or first.bbox[1] - above > 6:
                        break
                    parts.append(rows[j].text)
                    heading_cells += rows[j].cells
                    j += 1
                last = int(head.group("n"))
                heading = " ".join(" ".join(parts).split())
                em.text(
                    "risk.factor",
                    heading,
                    ref_for_cells(heading_cells, number, page.method),
                    details={"number": last, "category": category},
                )
                i = j
        if last == 0:
            em.not_found("risk.factor", "no numbered risk factor headings")

    # ------------------------------------------------------------------ strengths, strategies

    def _strengths_and_strategies(self, em: Emitter, ctx: DocumentContext) -> None:
        """The bold headings under "OUR STRENGTHS" and "OUR STRATEGIES" in the business chapter.

        Each heading is a bold line that starts a new paragraph (a gap above it), plus the bold
        lines that wrap under it. Bold tails of a cross-reference ("... on page 166.") sit
        right under a normal line, with no gap above, so they are left out. The paragraph
        text is not read: only the heading, with its page and position.
        """
        pages = self._chapter(ctx, r"OUR BUSINESS$", (1, 0))
        mode: str | None = None
        counts = {"business.strength": 0, "business.strategy": 0}
        for number in pages:
            if ctx.page(number).method != ExtractionMethod.NATIVE_TEXT:
                continue
            lines = _bold_lines(ctx, number)
            group: list[_Line] = []
            above: _Line | None = None

            for line in lines:
                if line.bold and _STRENGTHS_TITLE.match(line.text):
                    self._emit_heading(em, group, number, mode, counts)
                    mode = "business.strength"
                elif line.bold and _STRATEGIES_TITLE.match(line.text):
                    self._emit_heading(em, group, number, mode, counts)
                    mode = "business.strategy"
                elif line.bold and line.text.isupper() and len(line.text) > 3:
                    self._emit_heading(em, group, number, mode, counts)
                    mode = None  # the next chapter heading ("OUR PRODUCTS")
                elif mode is not None and line.bold:
                    wraps = group and line.top - group[-1].bottom <= 4
                    fresh = above is None or line.top - above.bottom >= 6
                    if wraps:
                        group.append(line)
                    elif fresh:
                        self._emit_heading(em, group, number, mode, counts)
                        group.append(line)
                    else:
                        self._emit_heading(
                            em, group, number, mode, counts
                        )  # the bold tail of a cross-reference
                else:
                    self._emit_heading(em, group, number, mode, counts)
                above = line
            self._emit_heading(em, group, number, mode, counts)
        for key, count in counts.items():
            if count == 0:
                em.not_found(key, "no headings under that chapter title")

    @staticmethod
    def _emit_heading(
        em: Emitter, group: list[_Line], page: int, key: str | None, counts: dict[str, int]
    ) -> None:
        """Write the heading collected in `group` (if any) as a fact, and empty the group."""
        lines = list(group)
        group.clear()
        if not lines or key is None:
            return
        group = lines
        text = " ".join(" ".join(line.text for line in group).split())
        if len(text) < 8 or re.search(r"\bpages? \d+", text):
            return
        counts[key] += 1
        box = (
            min(line.x0 for line in group),
            min(line.top for line in group),
            max(line.x1 for line in group),
            max(line.bottom for line in group),
        )
        em.text(
            key,
            text,
            EvidenceRef(page, box, text, ExtractionMethod.NATIVE_TEXT),
            details={"number": counts[key]},
        )


@dataclass(frozen=True)
class _Line:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    bold: bool


def _bold_lines(ctx: DocumentContext, number: int) -> list[_Line]:
    """Every text line of a native page, top to bottom, with whether all of it is bold."""
    page = ctx.pdf[number - 1]
    out: list[_Line] = []
    for block in page.get_text("dict")["blocks"]:
        for raw in block.get("lines", []):
            spans = [s for s in raw["spans"] if s["text"].strip()]
            text = " ".join("".join(s["text"] for s in spans).split())
            if not text:
                continue
            rect = pymupdf.Rect(raw["bbox"]) * page.rotation_matrix
            rect.normalize()
            # Small capitals ("OUR STRATEGIES") mix 10 pt and 8 pt spans: judge size by the largest.
            bold = (
                all("bold" in s["font"].lower() for s in spans)
                and max(s["size"] for s in spans) >= 9.5
            )
            out.append(_Line(text, rect.x0, rect.x1, rect.y0, rect.y1, bold))
    out.sort(key=lambda line: (round(line.top), line.x0))
    return out


def _clean_name(text: str) -> str:
    return re.sub(r"[*#^]+$", "", " ".join(text.split())).strip()


def _norm_name(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", _clean_name(text).lower().replace("’", "'"))


def _same_party(a: str, b: str) -> bool:
    """The same name, or one is the other plus more words ('X' and 'X and Y')."""
    x, y = _norm_name(a).split(), _norm_name(b).split()
    if not x or not y:
        return False
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    return long_[: len(short)] == short and len(short) >= 2


def _period_number(word: str) -> int | None:
    word = " ".join(word.lower().replace("-", " ").split())
    if word.isdigit():
        return int(word)
    return _NUMBER_WORDS.get(word)
