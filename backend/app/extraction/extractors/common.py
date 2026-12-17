"""Helpers shared by the extractors: find text on pages, parse what was found."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

from app.extraction.context import PageSource, RuledCell
from app.extraction.numbers import ParsedNumber, parse_cell
from app.extraction.pages import EvidenceRef, union_bbox
from app.extraction.textindex import PageText
from app.models import ExtractionMethod


@dataclass
class Hit:
    """One regex match on one page, able to give evidence for any of its groups."""

    text: PageText
    match: re.Match[str]

    @property
    def page(self) -> int:
        return self.text.page.number

    def group(self, name: int | str) -> str:
        value = self.match.group(name)
        return "" if value is None else str(value)

    def ref(self, *groups: int | str) -> EvidenceRef:
        if not groups:
            return self.text.ref_for_match(self.match)
        return self.text.ref_for_groups(self.match, *groups)

    def number(self, name: int | str) -> ParsedNumber:
        return number_of(self.group(name))


class Finder:
    """Searches a document's pages (all, or a chosen few) with regular expressions."""

    def __init__(self, ctx: PageSource, pages: Iterable[int] | None = None) -> None:
        self.ctx = ctx
        self._pages = list(pages) if pages is not None else list(range(1, ctx.page_count + 1))
        self._texts: dict[int, PageText] = {}

    def text(self, page: int) -> PageText:
        if page not in self._texts:
            self._texts[page] = PageText(self.ctx.page(page))
        return self._texts[page]

    def texts(self) -> Iterator[PageText]:
        for number in self._pages:
            if 1 <= number <= self.ctx.page_count:
                yield self.text(number)

    def first(self, pattern: str | re.Pattern[str], *, flags: int = re.I) -> Hit | None:
        regex = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        for text in self.texts():
            match = regex.search(text.text)
            if match:
                return Hit(text, match)
        return None

    def all(self, pattern: str | re.Pattern[str], *, flags: int = re.I) -> list[Hit]:
        regex = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        return [Hit(t, m) for t in self.texts() for m in regex.finditer(t.text)]


def share_counts(finder: Finder, label: str) -> list[Hit]:
    """Read explicitly labelled whole shares. Keep every match for reconciliation."""
    count = r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})"
    return finder.all(
        rf"^[ \t]*{re.escape(label)}[ \t]*:[ \t]*(?P<n>{count})[ \t]*$",
        flags=re.I | re.M,
    )


def number_of(raw: str) -> ParsedNumber:
    """Parse a printed number the regex already isolated. Fails loudly if it is not one."""
    parsed = parse_cell(raw)
    if parsed is None:
        raise ValueError(f"not a printed number: {raw!r}")
    return parsed


def ref_for_ruled_cell(page: int, cell: RuledCell) -> EvidenceRef:
    return EvidenceRef(
        page=page,
        bbox=cell.bbox,
        text=" ".join(cell.text.split()),
        method=ExtractionMethod.NATIVE_TEXT,
    )


# Currency prefix as OCR may render it: the rupee sign is often dropped or garbled.
CUR = r"(?:Rs\.?|INR|₹|[^\w\s])?\s*"
# A printed amount with Western or Indian digit grouping and optional decimals.
AMOUNT = r"\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|\d+(?:\.\d+)?"


def ref_for_ruled_cells(page: int, cells: Sequence[RuledCell]) -> EvidenceRef:
    """One piece of evidence spanning several cells of a ruled table (a label and its value)."""
    return EvidenceRef(
        page=page,
        bbox=union_bbox(c.bbox for c in cells),
        text=" ".join(" ".join(c.text.split()) for c in cells),
        method=ExtractionMethod.NATIVE_TEXT,
    )
