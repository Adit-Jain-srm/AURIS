"""Price-band advertisement (a scanned newspaper page, read with OCR).

The advertisement is the first public statement of the price band, the bid dates, the offer
size and market capitalisation at both ends of the band, and the selling shareholders. It also
repeats the revenue history, which gives a second source to check the prospectus against.

OCR notes: the rupee sign is often dropped or mangled, so currency is never read from the
text (each field's unit comes from the catalogue), and a blank [●] may come out as [] or [•].
"""

from __future__ import annotations

import re

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.context import DocumentContext
from app.extraction.extractors.common import AMOUNT, CUR, Finder, Hit, number_of
from app.extraction.numbers import parse_cell
from app.extraction.pages import Row, ref_for_cells
from app.extraction.periods import Period, columns_from_header, find_dates, fiscal_year, stub_period
from app.extraction.units import Unit
from app.models import DocumentType

_COUNT = r"\d{1,3}(?:,\d{2,3})*"

_CIN = re.compile(r"\b(?P<v>[A-Z]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})\b")
_TOTAL = re.compile(
    rf"INITIAL\s+PUBLIC\s+OFFER\s+OF\s+UP\s+TO\s+(?P<n>{_COUNT})\s+EQUITY\s+SHARES", re.I
)
_LISTED = re.compile(
    r"TO\s+BE\s+LISTED\s+ON\s+THE\s+(?:MAIN\s+BOARD|SME\s+PLATFORM)\s+OF\s+(?P<ex>[A-Z ,&]+?)\)",
    re.I,
)
_PROMOTERS = re.compile(r"OUR\s+PROMOTERS?:\s*(?P<v>[A-Z][A-Z ,.'’]+?)\s*(?:\n|$)", re.I)
_PRICE = re.compile(
    rf"PRICE\s+BAND:\s*{CUR}(?P<low>{AMOUNT})\s+TO\s+{CUR}(?P<high>{AMOUNT})\s+PER\s+EQUITY\s+SHARE",
    re.I,
)
_FACE = re.compile(r"BEARING\s+FACE\s+VALUE\s+OF\s*[^\w\s]?\s*(?P<v>\d+(?:\.\d+)?)\s+EACH", re.I)
_LOT = re.compile(r"MINIMUM\s+OF\s+(?P<v>\d+)\s+EQUITY\s+SHARES", re.I)
_PE = re.compile(
    r"UPPER\s+END\s+OF\s+THE\s+PRICE\s+BAND\s+IS\s+(?P<cap>\d+(?:\.\d+)?)\s+TIMES\s+AND\s+AT\s+THE\s+LOWER"
    r"\s+END\s+OF\s+THE\s+PRICE\s+BAND\s+IS\s+(?P<floor>\d+(?:\.\d+)?)\s+TIMES\s+AS\s+COMPARED\s+TO\s+THE"
    r"\s+AVERAGE\s+INDUSTRY\s+PEER\s+GROUP\s+P/E\s+RATIO\s+OF\s+(?P<peer>\d+(?:\.\d+)?)\s+TIMES",
    re.I,
)
_WAROE = re.compile(
    r"WEIGHTED\s+AVERAGE\s+RETURN\s+ON\s+NET\s+WORTH\s+FOR\s+LAST\s+THREE\s+FISCAL\s+YEARS\s+IS"
    r"\s+(?P<v>\d+(?:\.\d+)?)\s*%",
    re.I,
)
_SALE = re.compile(
    rf"Offer\s+for\s+Sale\s+(?P<s1>{_COUNT})\s+(?P<a1>{AMOUNT})\*?\s+(?P<s2>{_COUNT})\s+(?P<a2>{AMOUNT})\*?",
    re.I,
)
_MCAP = re.compile(
    rf"Post-Offer\s+market\s+capitali[sz]ation\s+of\s+the\s+Company\s+(?P<s1>{_COUNT})\s+(?P<m1>{AMOUNT})"
    rf"\s+(?P<s2>{_COUNT})\s+(?P<m2>{AMOUNT})",
    re.I,
)
_DAY = r"[A-Z]+,?\s*(?P<d>[A-Z]+\.?\s+\d{1,2},?\s*\d{4})"
_ANCHOR_DATE = re.compile(rf"ANCHOR\s+INVESTOR\s+BIDDING\s+DATE\s*:\s*{_DAY}", re.I)
_OPENS = re.compile(rf"OPENS\s+ON\s*:\s*{_DAY}", re.I)
_CLOSES = re.compile(rf"CLOSES\s+ON\s*:\s*{_DAY}", re.I)
_SELLER = re.compile(
    rf"^(?P<name>.+?)\s+(?P<kind>Promoter\s+Group\s+Selling\s+Shareholder|Promoter\s+Selling\s+Shareholder"
    rf"|Investor\s+Selling\s+Shareholder)\s+Up\s+to\s+(?P<shares>{_COUNT})\s+Equity\s+Shares\b.*?"
    r"(?P<waca>\S+)\s*$",
    re.I,
)
_REVENUE_ROW = re.compile(r"^Revenue\s+from\s+operations\s+(?P<rest>.+)$", re.I)
_TOKEN = re.compile(r"NA|\(?[\d,]+\.\d+\)?", re.I)


def _name(raw: str) -> str:
    return " ".join(raw.replace("*", " ").split())


class PriceBandAdExtractor:
    name = "price-band-ad-0.1.0"
    doc_types = (DocumentType.PRICE_BAND_AD,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.PRICE_BAND_AD)
        finder = Finder(ctx)
        self._identity(em, ctx, finder)
        self._terms(em, finder)
        self._valuation(em, finder)
        self._tables(em, finder)
        self._dates(em, finder)
        self._sellers(em, ctx)
        self._revenue(em, ctx)
        return em.output()

    # ------------------------------------------------------------------ identity

    def _identity(self, em: Emitter, ctx: DocumentContext, finder: Finder) -> None:
        self._issuer_name(em, ctx)
        if not em.has("issuer.name"):
            em.not_found("issuer.name", "no company-name line followed by '(TO BE LISTED ...)'")
        cin = finder.first(_CIN, flags=0)
        if cin:
            em.text("issuer.cin", cin.group("v"), cin.ref("v"))
        listed = finder.first(_LISTED)
        if listed:
            for exchange in re.split(r"\s+AND\s+|,\s*|&", listed.group("ex"), flags=re.I):
                if exchange.strip():
                    em.text("issue.listing_exchanges", exchange.strip().upper(), listed.ref("ex"))
        else:
            em.not_found("issue.listing_exchanges", "no 'TO BE LISTED ON THE MAIN BOARD OF ...'")
        promoters = finder.first(_PROMOTERS)
        if promoters:
            for person in re.split(r"\s+AND\s+|,\s*", promoters.group("v"), flags=re.I):
                if person.strip():
                    em.text("issuer.promoters", person.strip(), promoters.ref("v"))
        total = finder.first(_TOTAL)
        if total:
            em.number("issue.total_shares", total.number("n"), Unit.SHARES, total.ref("n"))

    def _issuer_name(self, em: Emitter, ctx: DocumentContext) -> None:
        """The company name is its own text box, shortly above '(TO BE LISTED ON THE ... BOARD)'."""
        name_line = re.compile(r"^[A-Z][A-Z0-9 &.\-]{2,60}\sLIMITED$")
        for number in range(1, min(ctx.page_count, 2) + 1):
            rows = ctx.page(number).rows
            for index, row in enumerate(rows):
                nearby = " ".join(r.text for r in rows[index + 1 : index + 4]).upper()
                if "TO BE LISTED" not in nearby:
                    continue
                for cell in row.cells:
                    if name_line.match(cell.text.strip()):
                        em.text("issuer.name", cell.text, ref_for_cells([cell], number, row.method))
                        return

    # ------------------------------------------------------------------ price band

    def _terms(self, em: Emitter, finder: Finder) -> None:
        price = finder.first(_PRICE)
        if price:
            em.number(
                "issue.price_band_low", price.number("low"), Unit.INR_PER_SHARE, price.ref("low")
            )
            em.number(
                "issue.price_band_high", price.number("high"), Unit.INR_PER_SHARE, price.ref("high")
            )
        else:
            em.not_found("issue.price_band_low", "no 'PRICE BAND: X TO Y PER EQUITY SHARE'")
            em.not_found("issue.price_band_high", "no 'PRICE BAND: X TO Y PER EQUITY SHARE'")
        face = finder.first(_FACE)
        if face:
            em.number("issue.face_value", face.number("v"), Unit.INR_PER_SHARE, face.ref("v"))
        lot = finder.first(_LOT)
        if lot:
            em.number("issue.lot_size", lot.number("v"), Unit.SHARES, lot.ref("v"))
        else:
            em.not_found("issue.lot_size", "no 'MINIMUM OF N EQUITY SHARES'")

    def _valuation(self, em: Emitter, finder: Finder) -> None:
        pe = finder.first(_PE)
        if pe:
            em.number("valuation.pe_cap_reported", pe.number("cap"), Unit.TIMES, pe.ref("cap"))
            em.number(
                "valuation.pe_floor_reported", pe.number("floor"), Unit.TIMES, pe.ref("floor")
            )
            em.number("valuation.peer_pe_average", pe.number("peer"), Unit.TIMES, pe.ref("peer"))
        else:
            em.not_found("valuation.pe_cap_reported", "no P/E sentence")
        waroe = finder.first(_WAROE)
        if waroe:
            em.number("valuation.ronw_weighted", waroe.number("v"), Unit.PERCENT, waroe.ref("v"))

    def _tables(self, em: Emitter, finder: Finder) -> None:
        sale = finder.first(_SALE)
        if sale:
            em.number("issue.ofs_shares", sale.number("s1"), Unit.SHARES, sale.ref("s1"))
            em.number("issue.offer_size_floor", sale.number("a1"), Unit.INR_MILLION, sale.ref("a1"))
            em.number("issue.offer_size_cap", sale.number("a2"), Unit.INR_MILLION, sale.ref("a2"))
        else:
            em.not_found(
                "issue.offer_size_cap",
                "no 'Offer for Sale <shares> <amount> <shares> <amount>' row",
            )
        mcap = finder.first(_MCAP)
        if mcap:
            em.number("capital.post_offer_shares", mcap.number("s1"), Unit.SHARES, mcap.ref("s1"))
            em.number(
                "issue.post_offer_market_cap_floor",
                mcap.number("m1"),
                Unit.INR_MILLION,
                mcap.ref("m1"),
            )
            em.number(
                "issue.post_offer_market_cap_cap",
                mcap.number("m2"),
                Unit.INR_MILLION,
                mcap.ref("m2"),
            )
        else:
            em.not_found(
                "issue.post_offer_market_cap_cap", "no 'Post-Offer market capitalization' row"
            )

    def _dates(self, em: Emitter, finder: Finder) -> None:
        for pattern, key in (
            (_ANCHOR_DATE, "issue.date_anchor"),
            (_OPENS, "issue.date_open"),
            (_CLOSES, "issue.date_close"),
        ):
            hit: Hit | None = finder.first(pattern)
            found = find_dates(hit.group("d")) if hit else []
            if hit and found:
                em.date(key, found[0].value, hit.group("d"), hit.ref("d"))
            else:
                em.not_found(key, "date line not found")

    # ------------------------------------------------------------------ selling shareholders

    def _sellers(self, em: Emitter, ctx: DocumentContext) -> None:
        for number in range(1, min(ctx.page_count, 2) + 1):
            for row in ctx.page(number).rows:
                match = _SELLER.match(" ".join(row.text.split()))
                if not match:
                    continue
                name = _name(match.group("name"))
                ref = ref_for_cells(row.cells, number, row.method)
                em.number(
                    "issue.selling_shareholder_shares",
                    number_of(match.group("shares")),
                    Unit.SHARES,
                    ref,
                    entity=name,
                    details={"kind": " ".join(match.group("kind").split())},
                )
                waca = match.group("waca").rstrip("^*").strip()
                # The share count is the fact that matters; an unreadable cost cell (OCR turned
                # "Nil^" into "Ni^") is noted, never guessed.
                parsed = parse_cell("-" if waca.lower() == "nil" else waca)
                if parsed is not None and parsed.is_value:
                    em.number(
                        "issue.selling_shareholder_waca",
                        parsed,
                        Unit.INR_PER_SHARE,
                        ref,
                        entity=name,
                        details={"printed": match.group("waca")},
                    )
                else:
                    em.note(
                        "skipped",
                        f"{name}: weighted average cost printed as {waca!r}, not a number",
                        key="issue.selling_shareholder_waca",
                        page=number,
                    )

    # ------------------------------------------------------------------ revenue history

    def _revenue(self, em: Emitter, ctx: DocumentContext) -> None:
        """The revenue-from-operations row: amount and % change per period, in INR million."""
        for number in range(1, ctx.page_count + 1):
            page = ctx.page(number)
            for index, row in enumerate(page.rows):
                match = _REVENUE_ROW.match(" ".join(row.text.split()))
                if not match:
                    continue
                tokens = _TOKEN.findall(match.group("rest"))
                if len(tokens) != 8:
                    continue
                header = self._header_above(page.rows, index)
                periods = self._revenue_periods(header)
                if len(periods) != 4:
                    em.note(
                        "skipped",
                        f"revenue row found but its periods are unclear: {header[:80]!r}",
                        page=number,
                    )
                    return
                ref = ref_for_cells(row.cells, number, row.method)
                for token, period in zip(
                    tokens[0::2], periods, strict=True
                ):  # amounts; odd ones are %
                    parsed = parse_cell(token)
                    if parsed is None or not parsed.is_value:
                        continue
                    em.number(
                        "fin.revenue_from_operations",
                        parsed,
                        Unit.INR_MILLION,
                        ref,
                        period=period,
                        basis="consolidated_restated",
                        details={"source_table": "price-band advertisement"},
                    )
                return

    @staticmethod
    def _header_above(rows: list[Row], index: int) -> str:
        """Text of the nearest row above `index` that names the fiscal years, plus its neighbours
        (the 'Three month period ended ...' words can sit on the line before)."""
        for k in range(index - 1, max(index - 25, -1), -1):
            if re.search(r"Fiscal\s+20\d{2}", rows[k].text, re.I):
                return " ".join(r.text for r in rows[max(0, k - 1) : k + 2])
        return ""

    @staticmethod
    def _revenue_periods(header: str) -> list[Period]:
        """Stub quarter then fiscal years, in the order the header lists them.

        The header often comes out scrambled by line wrapping ("ended June 30, 2026 Three month
        period Fiscal 2026 ..."), so the pieces are collected rather than parsed in sequence.
        """
        years = [int(y) for y in re.findall(r"Fiscal\s+(20\d{2})", header, re.I)]
        stub = [f.value for f in find_dates(header) if f.value.month != 3]
        periods = (
            [stub_period(stub[0])] if stub and re.search(r"three\s+month", header, re.I) else []
        )
        periods += [fiscal_year(y) for y in years]
        return periods or columns_from_header(header)
