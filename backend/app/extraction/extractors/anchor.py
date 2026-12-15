"""Anchor investor allocation letter.

The letter lists every anchor investor with shares, share of the anchor portion, price and
amount, then repeats sub-lists by category (mutual-fund schemes, life insurers), each ending
in a printed TOTAL row. Those totals are captured too, so the allocation can be checked: the
rows must add up to the total, and the categories to the whole.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.context import DocumentContext, RuledCell, RuledTable
from app.extraction.extractors.common import AMOUNT, CUR, Finder, number_of
from app.extraction.numbers import ParsedNumber, parse_cell
from app.extraction.pages import EvidenceRef, union_bbox
from app.extraction.periods import find_dates
from app.extraction.units import Unit
from app.models import DocumentType, ExtractionMethod

_COUNT = r"\d{1,3}(?:,\d{2,3})*"
_DATE = re.compile(r"\bDate:\s*(?P<d>[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4})", re.I)
_CIN = re.compile(r"CIN:\s*(?P<v>[A-Z]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})")
_ISSUER = re.compile(
    r"\bof\s+(?P<v>[A-Z][A-Za-z0-9 .&-]{2,80}?\s+Limited)\s*\(the\s+[“\"]Company", re.S
)
_ALLOCATION = re.compile(
    rf"allocation\s+of\s+(?P<n>{_COUNT})\s+Equity\s+Shares\s+in\s+aggregate,?\s+to\s+Anchor\s+"
    rf"Investors\s+at\s+the\s+Anchor\s+Investor\s+Allocation\s+Price\s+of\s+{CUR}(?P<p>{AMOUNT})",
    re.I,
)
_CATEGORY = re.compile(
    rf"Out\s+of\s+the\s+total\s+allocation\s+of\s+(?P<total>{_COUNT})\s+Equity\s+Shares\s+to\s+the\s+"
    rf"Anchor\s+Investors,\s+(?P<shares>{_COUNT})\s+Equity\s+Shares\s+\(i\.e\.\s+(?P<pct>\d+(?:\.\d+)?)%"
    r"[^)]*\)\s+were\s+allocated\s+to\s+(?P<count>\d+)\s+(?:domestic\s+)?"
    r"(?P<cat>Mutual\s+Funds|Life\s+Insurance\s+Companies|Pension\s+Funds|Insurance\s+Companies)"
    r"(?:\s+applied\s+through\s+a\s+total\s+of\s+(?P<schemes>\d+)\s+schemes"
    r"|\s*\(through\s+(?P<schemes2>\d+)\s+schemes\))?",
    re.I | re.S,
)
_SERIAL = re.compile(r"^\d+\.?$")


@dataclass
class _Row:
    page: int
    name: str
    shares: ParsedNumber
    pct: ParsedNumber | None
    price: ParsedNumber | None
    amount: ParsedNumber | None
    ref: EvidenceRef
    serial: str


def _row_ref(page: int, cells: list[RuledCell | None]) -> EvidenceRef:
    present = [c for c in cells if c is not None and c.text.strip()]
    return EvidenceRef(
        page=page,
        bbox=union_bbox(c.bbox for c in present),
        text=" ".join(" ".join(c.text.split()) for c in present),
        method=ExtractionMethod.NATIVE_TEXT,
    )


def _number_in(cells: list[RuledCell | None], index: int) -> ParsedNumber | None:
    if index >= len(cells) or cells[index] is None:
        return None
    cell = cells[index]
    assert cell is not None
    return parse_cell(" ".join(cell.text.split()))


class AnchorExtractor:
    name = "anchor-0.1.0"
    doc_types = (DocumentType.ANCHOR_LETTER,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.ANCHOR_LETTER)
        finder = Finder(ctx)
        self._letter_facts(em, finder)
        categories = self._categories(em, finder)
        self._tables(em, ctx, categories)
        return em.output()

    # ------------------------------------------------------------------ letter text

    def _letter_facts(self, em: Emitter, finder: Finder) -> None:
        dated = finder.first(_DATE)
        found = find_dates(dated.group("d")) if dated else []
        if dated and found:
            em.date("anchor.date", found[0].value, dated.group("d"), dated.ref("d"))
        else:
            em.not_found("anchor.date", "no 'Date: <date>' on the letter")
        cin = finder.first(_CIN)
        if cin:
            em.text("issuer.cin", cin.group("v"), cin.ref("v"))
        issuer = finder.first(_ISSUER)
        if issuer:
            em.text("issuer.name", issuer.group("v"), issuer.ref("v"))
        allocation = finder.first(_ALLOCATION)
        if allocation:
            em.number(
                "anchor.total_shares", allocation.number("n"), Unit.SHARES, allocation.ref("n")
            )
            em.number(
                "issue.anchor_shares", allocation.number("n"), Unit.SHARES, allocation.ref("n")
            )
            em.number(
                "anchor.allocation_price",
                allocation.number("p"),
                Unit.INR_PER_SHARE,
                allocation.ref("p"),
            )
        else:
            em.not_found(
                "anchor.total_shares",
                "no 'allocation of N Equity Shares ... Allocation Price of X'",
            )
            em.not_found("anchor.allocation_price", "no 'Anchor Investor Allocation Price of X'")

    def _categories(self, em: Emitter, finder: Finder) -> list[str]:
        """The category sentences, in the order the letter gives them. Returns their names."""
        names: list[str] = []
        for hit in finder.all(_CATEGORY):
            name = " ".join(hit.group("cat").split()).title()
            names.append(name)
            em.number(
                "anchor.category_shares",
                hit.number("shares"),
                Unit.SHARES,
                hit.ref("shares"),
                entity=name,
            )
            em.number(
                "anchor.category_pct", hit.number("pct"), Unit.PERCENT, hit.ref("pct"), entity=name
            )
            em.number(
                "anchor.category_investor_count",
                hit.number("count"),
                Unit.COUNT,
                hit.ref("count"),
                entity=name,
            )
            schemes = hit.group("schemes") or hit.group("schemes2")
            if schemes:
                em.number(
                    "anchor.category_scheme_count",
                    number_of(schemes),
                    Unit.COUNT,
                    hit.ref(),
                    entity=name,
                )
        return names

    # ------------------------------------------------------------------ tables

    def _tables(self, em: Emitter, ctx: DocumentContext, categories: list[str]) -> None:
        section = 0  # 0 = every investor; then one per category sentence, in order
        for page in range(1, ctx.page_count + 1):
            for table in ctx.ruled_tables(page):
                section = self._read_table(em, table, section, categories)

    def _read_table(
        self, em: Emitter, table: RuledTable, section: int, categories: list[str]
    ) -> int:
        category = categories[section - 1] if 0 < section <= len(categories) else None
        for cells in table.rows:
            texts = [" ".join(c.text.split()) if c else "" for c in cells]
            if not any(texts):
                continue
            if _SERIAL.match(texts[0]) and len(cells) >= 6:
                self._investor_row(em, table.page, cells, texts, category)
            elif any(t.upper() == "TOTAL" for t in texts[:2]):
                self._total_row(em, table.page, cells, category)
                section += 1
                category = categories[section - 1] if 0 < section <= len(categories) else None
        return section

    def _investor_row(
        self,
        em: Emitter,
        page: int,
        cells: list[RuledCell | None],
        texts: list[str],
        category: str | None,
    ) -> None:
        shares = _number_in(cells, 2)
        if shares is None or not shares.is_value or not texts[1]:
            em.note("skipped", f"row {texts[0]!r} has no readable shares/name", page=page)
            return
        name = texts[1]
        ref = _row_ref(page, cells)
        pct, price, amount = _number_in(cells, 3), _number_in(cells, 4), _number_in(cells, 5)
        details = {"serial": texts[0].rstrip("."), "row_price": price.raw if price else None}
        if category is None:
            em.number(
                "anchor.investor_shares", shares, Unit.SHARES, ref, entity=name, details=details
            )
            if pct and pct.is_value:
                em.number(
                    "anchor.investor_pct", pct, Unit.PERCENT, ref, entity=name, details=details
                )
            if amount and amount.is_value:
                em.number(
                    "anchor.investor_amount", amount, Unit.INR, ref, entity=name, details=details
                )
        else:
            em.number("anchor.category_member_shares", shares, Unit.SHARES, ref, entity=name,
                      details={**details, "category": category})  # fmt: skip

    def _total_row(
        self, em: Emitter, page: int, cells: list[RuledCell | None], category: str | None
    ) -> None:
        ref = _row_ref(page, cells)
        values = [
            n for i in range(len(cells)) if (n := _number_in(cells, i)) is not None and n.is_value
        ]
        shares = next((n for n in values if not n.is_percent and n.decimals == 0), None)
        pct = next((n for n in values if n.is_percent), None)
        amount = next((n for n in values if not n.is_percent and n.decimals >= 2), None)
        if category is None:
            if shares:
                em.number(
                    "anchor.total_shares", shares, Unit.SHARES, ref, details={"source": "TOTAL row"}
                )
            if amount:
                em.number("anchor.letter_total_amount", amount, Unit.INR, ref)
        else:
            if shares:
                em.number(
                    "anchor.category_shares",
                    shares,
                    Unit.SHARES,
                    ref,
                    entity=category,
                    details={"source": "TOTAL row"},
                )
            if pct:
                em.number(
                    "anchor.category_pct",
                    pct,
                    Unit.PERCENT,
                    ref,
                    entity=category,
                    details={"source": "TOTAL row"},
                )
            if amount:
                em.number("anchor.category_amount", amount, Unit.INR, ref, entity=category)
