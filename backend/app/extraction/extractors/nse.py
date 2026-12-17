"""NSE public pages: the issue-information print-out and the post-anchor security parameters.

Two layouts, one extractor. Every pattern is tolerant of the stray menu words a web print-out
mixes into sentences; a fact that comes out scrambled is left out (and reported as not found)
rather than guessed, and the other NSE sheet or the advertisement supplies it.
"""

from __future__ import annotations

import re

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.context import DocumentContext, RuledCell
from app.extraction.extractors.common import (
    AMOUNT,
    CUR,
    Finder,
    number_of,
    ref_for_ruled_cell,
    share_counts,
)
from app.extraction.numbers import find_numbers
from app.extraction.periods import find_dates, parse_datetime
from app.extraction.units import Unit
from app.models import DocumentType

_COUNT = r"\d{1,3}(?:,\d{2,3})*"
_DATE = r"\d{1,2}-[A-Za-z]{3}-\d{4}"

_OFS = re.compile(rf"Offer\s+for\s+Sale\s+of\s+up\s+to\s+(?P<n>{_COUNT})\s+Equity\s*Shares", re.I)
_FRESH = re.compile(rf"Fresh\s+Issue\s+of\s+up\s+to\s+(?P<n>{_COUNT})\s+Equity\s*Shares", re.I)
_EMPLOYEE = re.compile(rf"Employee\s+Reservation\s+Portion\s+of\s+up\s+to\s+(?P<n>{_COUNT})", re.I)
_ANCHOR = re.compile(
    rf"Anchor\s+(?:Investor\s+)?reservation\s+portion\s+of\s+(?P<n>{_COUNT})", re.I
)
_FACE = re.compile(rf"Face\s+Value\s+{CUR}(?P<v>\d+(?:\.\d+)?)\s+per\s+Equity", re.I)
_PRICE = re.compile(
    rf"Price\s+Range\s+{CUR}(?P<low>{AMOUNT})\s+to\s+{CUR}(?P<high>{AMOUNT})\s+per\s+Equity", re.I
)
_DISCOUNT = re.compile(rf"Discount\s+{CUR}(?P<v>\d+(?:\.\d+)?)\s+per\s+Equity", re.I)
_LOT = re.compile(r"(?:Lot\s+size|Bid\s+Lot)\s+(?P<v>\d+)\s+Equity\s+shares", re.I)
_MIN_ORDER = re.compile(r"Minimum\s+Order(?:\s+Size)?\s+(?P<v>\d+)\s+Equity\s+Shares", re.I)
_TICK = re.compile(r"Tick\s+size\s+(?:Re\.?|Rs\.?|₹)\s*(?P<v>\d+(?:\.\d+)?)", re.I)
_PERIOD = re.compile(rf"Issue\s+Period\s+(?P<open>{_DATE})\s+to\s+(?P<close>{_DATE})", re.I)
_BRLM_PARAMS = re.compile(r"Book\s+Running\s+Lead\s+Managers\s+(?P<v>.+?)\s*(?:\n|Sponsor)", re.I)
_BRLM_PRINT = re.compile(r"Book\s+Running\s+Lead\s+(?P<v>.+?)\s+Managers", re.I | re.S)
_REGISTRAR = re.compile(
    r"Registrar\s+to\s+Issue\s+(?P<v>[A-Za-z][A-Za-z .&-]+?)\s*(?:\n|Important)", re.I
)
_COMPANY = re.compile(r"Company\s+Name\s+(?P<v>[A-Z][A-Za-z0-9 .&-]+?)\s*(?:\n|Issue\s+size)", re.I)
_MAX_BID_PRINT = re.compile(rf"Quantity\s+for\s+QIB\s+\W?(?P<n>{_COUNT})\s+Equity\s+Shares", re.I)
_STAMP = re.compile(r"(?P<stamp>\d{1,2}/\d{1,2}/\d{2,4},\s*\d{1,2}:\d{2}\s*[AP]M)", re.I)

_CATEGORY_ROWS: tuple[tuple[str, str], ...] = (
    (r"^QIB\b", "issue.qib_shares"),
    (r"^NIB\s*\(Total\)", "issue.nib_shares"),
    (r"^NIB\s*\(Above", "issue.nib_large_shares"),
    (r"^NIB\s*\(between", "issue.nib_small_shares"),
    (r"^Retail\b", "issue.retail_shares"),
    (r"^Eligible\s+Employee", "issue.employee_reservation_shares"),
)


def _split_names(text: str) -> list[str]:
    parts = re.split(r"\s+and\s+|,\s*", " ".join(text.split()), flags=re.I)
    return [p.strip() for p in parts if p.strip()]


class NseExtractor:
    name = "nse-0.2.0"
    doc_types = (DocumentType.MARKET_SNAPSHOT,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.MARKET_SNAPSHOT)
        finder = Finder(ctx)
        self._issue_size(em, finder)
        self._terms(em, finder)
        self._dates(em, finder)
        self._managers(em, finder)
        self._category_tables(em, ctx)
        self._stamp(em, finder)
        for hit in share_counts(finder, "Post-issue free float shares"):
            em.number("holding.free_float_shares", hit.number("n"), Unit.SHARES, hit.ref())
        return em.output()

    # ------------------------------------------------------------------ pieces

    def _issue_size(self, em: Emitter, finder: Finder) -> None:
        ofs = finder.first(_OFS)
        if ofs:
            # "Issue size ... comprising of Offer for Sale of up to N": the whole issue is the sale.
            em.number("issue.ofs_shares", ofs.number("n"), Unit.SHARES, ofs.ref("n"))
            em.number(
                "issue.total_shares",
                ofs.number("n"),
                Unit.SHARES,
                ofs.ref("n"),
                details={"note": "issue size is stated as the offer for sale"},
            )
        else:
            em.not_found("issue.ofs_shares", "no 'Offer for Sale of up to N Equity Shares'")
        fresh = finder.first(_FRESH)
        if fresh:
            em.number("issue.fresh_issue_shares", fresh.number("n"), Unit.SHARES, fresh.ref("n"))
        employee = finder.first(_EMPLOYEE)
        if employee:
            em.number(
                "issue.employee_reservation_shares",
                employee.number("n"),
                Unit.SHARES,
                employee.ref("n"),
            )
        anchor = finder.first(_ANCHOR)
        if anchor:
            em.number("issue.anchor_shares", anchor.number("n"), Unit.SHARES, anchor.ref("n"))
        else:
            em.not_found("issue.anchor_shares", "anchor portion not legible on this sheet")
        company = finder.first(_COMPANY)
        if company:
            em.text("issuer.name", company.group("v"), company.ref("v"))

    def _terms(self, em: Emitter, finder: Finder) -> None:
        face = finder.first(_FACE)
        if face:
            em.number("issue.face_value", face.number("v"), Unit.INR_PER_SHARE, face.ref("v"))
        price = finder.first(_PRICE)
        if price:
            em.number(
                "issue.price_band_low", price.number("low"), Unit.INR_PER_SHARE, price.ref("low")
            )
            em.number(
                "issue.price_band_high", price.number("high"), Unit.INR_PER_SHARE, price.ref("high")
            )
        else:
            em.not_found("issue.price_band_low", "no 'Price Range Rs. X to Rs. Y per Equity Share'")
            em.not_found(
                "issue.price_band_high", "no 'Price Range Rs. X to Rs. Y per Equity Share'"
            )
        discount = finder.first(_DISCOUNT)
        if discount:
            em.number(
                "issue.employee_discount",
                discount.number("v"),
                Unit.INR_PER_SHARE,
                discount.ref("v"),
            )
        lot = finder.first(_LOT)
        if lot:
            em.number("issue.lot_size", lot.number("v"), Unit.SHARES, lot.ref("v"))
        else:
            em.not_found("issue.lot_size", "no 'Lot size N Equity shares'")
        minimum = finder.first(_MIN_ORDER)
        if minimum:
            em.number(
                "market.minimum_order_quantity", minimum.number("v"), Unit.SHARES, minimum.ref("v")
            )
        tick = finder.first(_TICK)
        if tick:
            em.number("market.tick_size", tick.number("v"), Unit.INR_PER_SHARE, tick.ref("v"))
        max_bid = finder.first(_MAX_BID_PRINT)
        if max_bid:
            em.number(
                "issue.max_bid_qib_shares", max_bid.number("n"), Unit.SHARES, max_bid.ref("n")
            )

    def _dates(self, em: Emitter, finder: Finder) -> None:
        period = finder.first(_PERIOD)
        if not period:
            em.not_found("issue.date_open", "no 'Issue Period <date> to <date>'")
            em.not_found("issue.date_close", "no 'Issue Period <date> to <date>'")
            return
        for group, key in (("open", "issue.date_open"), ("close", "issue.date_close")):
            parsed = find_dates(period.group(group))
            if parsed:
                em.date(key, parsed[0].value, period.group(group), period.ref(group))

    def _managers(self, em: Emitter, finder: Finder) -> None:
        managers = finder.first(_BRLM_PARAMS) or finder.first(_BRLM_PRINT)
        if managers:
            for name in _split_names(managers.group("v")):
                em.text("issue.lead_managers", name, managers.ref("v"))
        else:
            em.not_found("issue.lead_managers", "no 'Book Running Lead Managers' line")
        registrar = finder.first(_REGISTRAR)
        if registrar:
            em.text("issue.registrar", registrar.group("v"), registrar.ref("v"))

    def _stamp(self, em: Emitter, finder: Finder) -> None:
        stamp = finder.first(_STAMP)
        if stamp:
            when = parse_datetime(stamp.group("stamp"))
            if when:
                em.datetime_(
                    "snapshot.retrieved_at", when, stamp.group("stamp"), stamp.ref("stamp")
                )

    def _category_tables(self, em: Emitter, ctx: DocumentContext) -> None:
        """The ruled category table and the post-anchor maximum-bid table."""
        for number in range(1, ctx.page_count + 1):
            for table in ctx.ruled_tables(number):
                grid = table.texts()
                header = " ".join(" ".join(row) for row in grid[:2]).lower()
                if "main category" in header and "reserved" in header:
                    self._categories(em, number, table.rows, grid)
                elif "max quantity" in header and "max value" in header:
                    self._max_bid(em, number, table.rows, grid)

    def _categories(
        self, em: Emitter, page: int, rows: list[list[RuledCell | None]], grid: list[list[str]]
    ) -> None:
        for r_index, texts in enumerate(grid):
            label = texts[1] if len(texts) > 1 else ""
            shares_cell = rows[r_index][2] if len(rows[r_index]) > 2 else None
            if shares_cell is None:
                continue
            for pattern, key in _CATEGORY_ROWS:
                if re.search(pattern, label, re.I):
                    numbers = find_numbers(shares_cell.text)
                    if (
                        numbers
                    ):  # the first number is the category; a QIB cell also names the anchor
                        em.number(
                            key,
                            numbers[0].number,
                            Unit.SHARES,
                            ref_for_ruled_cell(page, shares_cell),
                        )
            if texts[0].lower().startswith("total issue size"):
                # The label itself reads "Total Issue Size (1+2+3+4)": only look at the other
                # cells, and only at the one that states a number of shares.
                total_cell = next(
                    (
                        c
                        for c in rows[r_index][1:]
                        if c
                        and re.search(r"equity\s+shares", c.text, re.I)
                        and find_numbers(c.text)
                    ),
                    None,
                )
                if total_cell is not None:
                    first = find_numbers(total_cell.text)[0].number
                    em.number(
                        "issue.net_offer_shares",
                        first,
                        Unit.SHARES,
                        ref_for_ruled_cell(page, total_cell),
                        details={"note": "total of the categories, excluding the anchor portion"},
                    )

    def _max_bid(
        self, em: Emitter, page: int, rows: list[list[RuledCell | None]], grid: list[list[str]]
    ) -> None:
        for r_index, texts in enumerate(grid):
            if not texts or texts[0].strip().upper() != "QIB":
                continue
            quantity = next(
                (c for c in rows[r_index] if c and "equity shares" in c.text.lower()), None
            )
            value = next(
                (c for c in rows[r_index] if c and c.text.strip().lower().startswith("rs")), None
            )
            if quantity:
                shares = find_numbers(quantity.text)
                if shares:
                    em.number(
                        "issue.max_bid_qib_shares",
                        shares[0].number,
                        Unit.SHARES,
                        ref_for_ruled_cell(page, quantity),
                    )
            if value:
                amount = find_numbers(value.text)
                if amount:
                    em.number(
                        "issue.max_bid_qib_value",
                        number_of(amount[0].number.raw),
                        Unit.INR,
                        ref_for_ruled_cell(page, value),
                    )
