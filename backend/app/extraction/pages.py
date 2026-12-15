"""A page as rows and cells, from either a text layer or OCR.

Offer documents lay tables out with whitespace, not ruling lines, so tables are rebuilt from
word positions: words on the same line form a row, and a wide gap inside a row starts a new
cell. (Measured on the real prospectus: words inside a phrase are ~2.3 pt apart, table
columns 16 pt or more.)

Native pages and scanned (OCR) pages end up in the same shape, so one extractor works on both.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from app.extraction.numbers import ParsedNumber, parse_cell
from app.models import ExtractionMethod

BBox = tuple[float, float, float, float]

# Words closer than this (in line heights) belong to the same cell.
_CELL_GAP_IN_HEIGHTS = 0.7
_MIN_CELL_GAP_PT = 6.0


@dataclass(frozen=True)
class Word:
    text: str
    bbox: BBox
    # Position in the PDF's own content stream, which is usually reading order. It is the only
    # way to tell how a stacked, spanning table header is meant to be read.
    order: int = -1


@dataclass
class Cell:
    text: str
    bbox: BBox
    words: tuple[Word, ...] = ()
    evidence_id: str | None = None  # id of the OCR line this cell is, if it came from OCR
    confidence: float | None = None

    @property
    def parsed(self) -> ParsedNumber | None:
        return parse_cell(self.text)


@dataclass
class Row:
    page: int
    cells: list[Cell]
    method: ExtractionMethod

    @property
    def text(self) -> str:
        return " ".join(c.text for c in self.cells)

    @property
    def bbox(self) -> BBox:
        return union_bbox(c.bbox for c in self.cells)

    @property
    def y_center(self) -> float:
        box = self.bbox
        return (box[1] + box[3]) / 2

    @property
    def height(self) -> float:
        box = self.bbox
        return box[3] - box[1]

    def number_cells(self) -> list[tuple[Cell, ParsedNumber]]:
        """Trailing cells that are numbers (or nil / NA / blank), in column order."""
        trailing: list[tuple[Cell, ParsedNumber]] = []
        for cell in reversed(self.cells):
            parsed = cell.parsed
            if parsed is None:
                break
            trailing.append((cell, parsed))
        return list(reversed(trailing))

    def label_cells(self) -> list[Cell]:
        """Leading cells before the numbers: the row's label."""
        return self.cells[: len(self.cells) - len(self.number_cells())]

    @property
    def label(self) -> str:
        return " ".join(c.text for c in self.label_cells()).strip()


def union_bbox(boxes: Iterable[BBox]) -> BBox:
    items = list(boxes)
    if not items:
        raise ValueError("no boxes to merge")
    return (
        round(min(b[0] for b in items), 2),
        round(min(b[1] for b in items), 2),
        round(max(b[2] for b in items), 2),
        round(max(b[3] for b in items), 2),
    )


@dataclass(frozen=True)
class EvidenceRef:
    """Where a fact was read from. Persisted later as an immutable Evidence record."""

    page: int
    bbox: BBox
    text: str
    method: ExtractionMethod
    confidence: float | None = None
    existing_id: str | None = None  # reuse this Evidence row (an OCR line) instead of making one


def ref_for_cells(cells: Sequence[Cell], page: int, method: ExtractionMethod) -> EvidenceRef:
    """The evidence for a fact built from one or more cells."""
    if not cells:
        raise ValueError("a fact needs at least one source cell")
    confidences = [c.confidence for c in cells if c.confidence is not None]
    single_ocr = len(cells) == 1 and cells[0].evidence_id is not None
    return EvidenceRef(
        page=page,
        bbox=union_bbox(c.bbox for c in cells),
        text=" ".join(c.text for c in cells),
        method=method,
        confidence=min(confidences) if confidences else None,
        existing_id=cells[0].evidence_id if single_ocr else None,
    )


# --------------------------------------------------------------------------- building rows


def _cluster_rows(items: Sequence[tuple[BBox, int]]) -> list[list[int]]:
    """Group boxes into text lines by vertical position. Returns index lists, top to bottom."""
    order = sorted(
        range(len(items)), key=lambda i: ((items[i][0][1] + items[i][0][3]) / 2, items[i][0][0])
    )
    rows: list[list[int]] = []
    centre = 0.0
    for index in order:
        box = items[index][0]
        yc = (box[1] + box[3]) / 2
        height = max(box[3] - box[1], 1.0)
        if rows and abs(yc - centre) <= 0.5 * height:
            rows[-1].append(index)
            centre = (centre * (len(rows[-1]) - 1) + yc) / len(rows[-1])
        else:
            rows.append([index])
            centre = yc
    return rows


def rows_from_words(words: Sequence[Word], page: int) -> list[Row]:
    """Rows and cells for a page with a real text layer."""
    clusters = _cluster_rows([(w.bbox, 0) for w in words])
    rows: list[Row] = []
    for indexes in clusters:
        line = sorted((words[i] for i in indexes), key=lambda w: w.bbox[0])
        height = max(w.bbox[3] - w.bbox[1] for w in line)
        gap_limit = max(_MIN_CELL_GAP_PT, _CELL_GAP_IN_HEIGHTS * height)
        groups: list[list[Word]] = [[line[0]]]
        for previous, word in pairwise(line):
            if word.bbox[0] - previous.bbox[2] > gap_limit:
                groups.append([word])
            else:
                groups[-1].append(word)
        cells = [
            Cell(
                text=" ".join(w.text for w in group),
                bbox=union_bbox(w.bbox for w in group),
                words=tuple(group),
            )
            for group in groups
        ]
        rows.append(Row(page, cells, ExtractionMethod.NATIVE_TEXT))
    return rows


@dataclass(frozen=True)
class Segment:
    """One OCR line: text, where it is, how sure the engine was, and its Evidence id."""

    text: str
    bbox: BBox
    confidence: float
    evidence_id: str | None = None


def rows_from_segments(segments: Sequence[Segment], page: int) -> list[Row]:
    """Rows for a scanned page. Each OCR segment is already one cell."""
    clusters = _cluster_rows([(s.bbox, 0) for s in segments])
    rows: list[Row] = []
    for indexes in clusters:
        line = sorted((segments[i] for i in indexes), key=lambda s: s.bbox[0])
        cells = [
            Cell(s.text, s.bbox, evidence_id=s.evidence_id, confidence=s.confidence) for s in line
        ]
        rows.append(Row(page, cells, ExtractionMethod.OCR))
    return rows


# --------------------------------------------------------------------------- a page


@dataclass
class PageView:
    number: int
    width: float
    height: float
    method: ExtractionMethod
    rows: list[Row]
    section_path: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(r.text for r in self.rows)

    def find_rows(self, pattern: str | re.Pattern[str], *, flags: int = re.I) -> list[Row]:
        regex = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        return [r for r in self.rows if regex.search(r.text)]

    def index_of(self, row: Row) -> int:
        for i, candidate in enumerate(self.rows):
            if candidate is row:
                return i
        raise ValueError("row is not on this page")

    def rows_between(
        self, start: str | re.Pattern[str], end: str | re.Pattern[str] | None = None
    ) -> list[Row]:
        """Rows after the first row matching `start`, up to (not including) one matching `end`."""
        start_re = re.compile(start, re.I) if isinstance(start, str) else start
        end_re = re.compile(end, re.I) if isinstance(end, str) else end
        collected: list[Row] = []
        started = False
        for row in self.rows:
            if not started:
                started = bool(start_re.search(row.text))
                continue
            if end_re is not None and end_re.search(row.text):
                break
            collected.append(row)
        return collected
