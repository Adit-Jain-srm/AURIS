"""A document opened for extraction: pages as rows and cells, built on demand."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import pymupdf

from app.config import Settings
from app.extraction.pages import (
    BBox,
    PageView,
    Segment,
    Word,
    rows_from_segments,
    rows_from_words,
)
from app.ingestion.pdf import (
    analyze_page,
    clean_text,
    meaningful_chars,
    open_pdf,
    section_path_for_page,
)
from app.models import ExtractionMethod, PageKind


@dataclass(frozen=True)
class RuledCell:
    text: str
    bbox: BBox


@dataclass
class RuledTable:
    """A table drawn with ruling lines, read by cell (so wrapped cells stay whole)."""

    page: int
    bbox: BBox
    rows: list[list[RuledCell | None]]  # None where a cell is merged into a neighbour

    def texts(self) -> list[list[str]]:
        return [[" ".join(c.text.split()) if c else "" for c in row] for row in self.rows]


class PageSource(Protocol):
    """What an extractor needs from a document: its pages as rows, and its ruled tables."""

    @property
    def page_count(self) -> int: ...

    def page(self, number: int) -> PageView: ...

    def ruled_tables(self, number: int) -> list[RuledTable]: ...


@dataclass
class DocumentContext:
    """Everything an extractor may look at for one document. Read-only."""

    pdf: pymupdf.Document
    document_sha256: str
    filename: str
    settings: Settings
    # Pages known to be scans, with the OCR lines read from them.
    ocr_segments: Mapping[int, list[Segment]] = field(default_factory=dict)
    page_kinds: Mapping[int, PageKind] = field(default_factory=dict)
    sections: list[dict[str, Any]] = field(default_factory=list)
    _cache: dict[int, PageView] = field(default_factory=dict, repr=False)
    _ruled: dict[int, list[RuledTable]] = field(default_factory=dict, repr=False)

    @classmethod
    def from_bytes(
        cls,
        data: bytes,
        *,
        document_sha256: str,
        filename: str,
        settings: Settings,
        ocr_segments: Mapping[int, list[Segment]] | None = None,
        page_kinds: Mapping[int, PageKind] | None = None,
        sections: list[dict[str, Any]] | None = None,
    ) -> DocumentContext:
        return cls(
            pdf=open_pdf(data),
            document_sha256=document_sha256,
            filename=filename,
            settings=settings,
            ocr_segments=ocr_segments or {},
            page_kinds=page_kinds or {},
            sections=sections or [],
        )

    def close(self) -> None:
        self.pdf.close()

    @property
    def page_count(self) -> int:
        return int(self.pdf.page_count)

    def _kind(self, number: int, page: pymupdf.Page) -> PageKind:
        known = self.page_kinds.get(number)
        return known if known is not None else analyze_page(page, number, self.settings).kind

    def page(self, number: int) -> PageView:
        if number in self._cache:
            return self._cache[number]
        if not 1 <= number <= self.page_count:
            raise IndexError(f"page {number} is outside 1..{self.page_count}")
        pdf_page = self.pdf[number - 1]
        kind = self._kind(number, pdf_page)
        path = section_path_for_page(self.sections, number) if self.sections else []
        if kind == PageKind.SCANNED:
            rows = rows_from_segments(self.ocr_segments.get(number, []), number)
            method = ExtractionMethod.OCR
        else:
            rows = rows_from_words(self._native_words(pdf_page), number)
            method = ExtractionMethod.NATIVE_TEXT
        view = PageView(
            number=number,
            width=round(pdf_page.rect.width, 2),
            height=round(pdf_page.rect.height, 2),
            method=method,
            rows=rows,
            section_path=path,
        )
        self._cache[number] = view
        return view

    def ruled_tables(self, number: int) -> list[RuledTable]:
        """Tables with ruling lines on a text page. Scans have none (OCR has no cell borders)."""
        if number in self._ruled:
            return self._ruled[number]
        tables: list[RuledTable] = []
        if self.page(number).method == ExtractionMethod.NATIVE_TEXT:
            pdf_page = self.pdf[number - 1]
            try:
                found = pdf_page.find_tables().tables
            except Exception:  # a page PyMuPDF cannot analyse simply has no ruled tables
                found = []
            for table in found:
                matrix = table.extract()
                rows: list[list[RuledCell | None]] = []
                for r_index, table_row in enumerate(table.rows):
                    cells: list[RuledCell | None] = []
                    for c_index, box in enumerate(table_row.cells):
                        text = matrix[r_index][c_index] if r_index < len(matrix) else None
                        if box is None or text is None:
                            cells.append(None)
                            continue
                        rect = pymupdf.Rect(box) * pdf_page.rotation_matrix
                        rect.normalize()
                        cells.append(
                            RuledCell(
                                clean_text(text),
                                (
                                    round(rect.x0, 2),
                                    round(rect.y0, 2),
                                    round(rect.x1, 2),
                                    round(rect.y1, 2),
                                ),
                            )
                        )
                    rows.append(cells)
                outer = pymupdf.Rect(table.bbox) * pdf_page.rotation_matrix
                outer.normalize()
                tables.append(RuledTable(number, (outer.x0, outer.y0, outer.x1, outer.y1), rows))
        self._ruled[number] = tables
        return tables

    def pages(self, numbers: Iterable[int] | None = None) -> Iterator[PageView]:
        for number in numbers if numbers is not None else range(1, self.page_count + 1):
            yield self.page(number)

    @staticmethod
    def _native_words(page: pymupdf.Page) -> list[Word]:
        words: list[Word] = []
        for order, (x0, y0, x1, y1, text, *_rest) in enumerate(page.get_text("words")):
            cleaned = clean_text(text).strip()
            if not cleaned or meaningful_chars(cleaned) == 0:
                continue
            rect = pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix  # as displayed
            rect.normalize()
            words.append(
                Word(
                    cleaned,
                    (round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)),
                    order,
                )
            )
        return words
