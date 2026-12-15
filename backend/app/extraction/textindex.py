"""Search a page's text and get back the exact place on the page for whatever matched.

Extractors describe what they want as regular expressions over the page text. The index maps
every character back to the word (native pages) or OCR line (scans) it came from, so a match
becomes evidence with a tight bounding box, with no separate bookkeeping to get wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.extraction.pages import Cell, EvidenceRef, PageView, Word, union_bbox


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    cell: Cell
    word: Word | None


class PageText:
    """The text of one page, with every character traceable to its source box."""

    def __init__(self, page: PageView) -> None:
        self.page = page
        parts: list[str] = []
        spans: list[_Span] = []
        position = 0
        for row in page.rows:
            for cell in row.cells:
                units = [(w.text, w) for w in cell.words] if cell.words else [(cell.text, None)]
                for text, word in units:
                    spans.append(_Span(position, position + len(text), cell, word))
                    parts.append(text)
                    position += len(text)
                    parts.append(" ")
                    position += 1
            parts.append("\n")
            position += 1
        self.text = "".join(parts)
        self._spans = spans

    def search(self, pattern: str | re.Pattern[str], *, flags: int = re.I) -> list[re.Match[str]]:
        regex = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        return list(regex.finditer(self.text))

    def first(self, pattern: str | re.Pattern[str], *, flags: int = re.I) -> re.Match[str] | None:
        regex = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        return regex.search(self.text)

    def _overlapping(self, start: int, end: int) -> list[_Span]:
        return [s for s in self._spans if s.start < end and start < s.end]

    def ref(self, start: int, end: int) -> EvidenceRef:
        """Evidence for the characters [start, end): the words they came from, boxed tightly."""
        hit = self._overlapping(start, end)
        if not hit:
            raise ValueError(f"no text at {start}:{end} on page {self.page.number}")
        cells: list[Cell] = []
        for span in hit:  # distinct cells, in order (by identity: cells are not hashable)
            if not any(span.cell is seen for seen in cells):
                cells.append(span.cell)
        confidences = [c.confidence for c in cells if c.confidence is not None]
        if all(s.word is not None for s in hit):
            box = union_bbox(s.word.bbox for s in hit if s.word is not None)
        else:
            box = union_bbox(c.bbox for c in cells)
        single_ocr_line = len(cells) == 1 and cells[0].evidence_id is not None
        return EvidenceRef(
            page=self.page.number,
            bbox=box,
            text=" ".join(self.text[start:end].split()),
            method=self.page.method,
            confidence=min(confidences) if confidences else None,
            existing_id=cells[0].evidence_id if single_ocr_line else None,
        )

    def ref_for_match(self, match: re.Match[str], group: int | str = 0) -> EvidenceRef:
        start, end = match.span(group)
        return self.ref(start, end)

    def ref_for_groups(self, match: re.Match[str], *groups: int | str) -> EvidenceRef:
        """One piece of evidence covering several groups (a label and its value)."""
        spans = [match.span(g) for g in groups]
        start, end = min(s[0] for s in spans), max(s[1] for s in spans)
        return self.ref(start, end)
