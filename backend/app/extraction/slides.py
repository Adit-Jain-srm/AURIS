"""PowerPoint decks read as pages of rows, so the same extractors work on slides.

Only the standard library is used. The package is untrusted input, so XML that declares a
DTD or entities (the usual route to XML bombs) is refused outright.

Each slide is a page: text boxes and table rows become rows with their position on the slide
(in points, from the shape geometry), so every fact still has a location to point at. There
is no slide renderer, so slide pages have no preview image.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from app.extraction.context import RuledCell, RuledTable
from app.extraction.pages import BBox, Cell, PageView, Row
from app.models import ExtractionMethod

_EMU_PER_POINT = 12700
_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}
_MAX_PART_BYTES = 20 * 1024 * 1024


class UnsafePresentation(ValueError):
    pass


def _parse(xml: bytes) -> ElementTree.Element:
    head = xml[:2048].lower()
    if b"<!doctype" in head or b"<!entity" in head or b"<!entity" in xml.lower():
        raise UnsafePresentation("presentation XML declares a DTD or entities")
    return ElementTree.fromstring(xml)


def _pt(value: str | None) -> float:
    return int(value or 0) / _EMU_PER_POINT


def _text(element: ElementTree.Element) -> str:
    return " ".join("".join(t.text or "" for t in element.iterfind(".//a:t", _NS)).split())


@dataclass
class SlideContext:
    """The slides of one deck. Same reading interface as a PDF's DocumentContext."""

    filename: str
    document_sha256: str
    slides: list[PageView] = field(default_factory=list)
    _tables: dict[int, list[RuledTable]] = field(default_factory=dict)
    sections: list[dict[str, object]] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.slides)

    def page(self, number: int) -> PageView:
        if not 1 <= number <= self.page_count:
            raise IndexError(f"slide {number} is outside 1..{self.page_count}")
        return self.slides[number - 1]

    def ruled_tables(self, number: int) -> list[RuledTable]:
        return self._tables.get(number, [])

    def close(self) -> None:  # parity with DocumentContext
        return None

    @classmethod
    def from_bytes(cls, data: bytes, *, filename: str, document_sha256: str) -> SlideContext:
        ctx = cls(filename=filename, document_sha256=document_sha256)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = sorted(
                (n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)),  # type: ignore[union-attr]
            )
            width, height = 960.0, 540.0
            if "ppt/presentation.xml" in archive.namelist():
                size = _parse(archive.read("ppt/presentation.xml")).find("p:sldSz", _NS)
                if size is not None:
                    width, height = _pt(size.get("cx")), _pt(size.get("cy"))
            for index, name in enumerate(names, start=1):
                info = archive.getinfo(name)
                if info.file_size > _MAX_PART_BYTES:
                    raise UnsafePresentation(f"{name} is unreasonably large")
                page, tables = _read_slide(_parse(archive.read(name)), index, width, height)
                ctx.slides.append(page)
                ctx._tables[index] = tables
        return ctx


def _xfrm(shape: ElementTree.Element) -> BBox:
    node = shape.find(".//a:xfrm", _NS)
    if node is None:
        node = shape.find(".//p:xfrm", _NS)
    if node is None:
        return (0.0, 0.0, 0.0, 0.0)
    off, ext = node.find("a:off", _NS), node.find("a:ext", _NS)
    if off is None or ext is None:
        return (0.0, 0.0, 0.0, 0.0)
    x, y = _pt(off.get("x")), _pt(off.get("y"))
    return (
        round(x, 2),
        round(y, 2),
        round(x + _pt(ext.get("cx")), 2),
        round(y + _pt(ext.get("cy")), 2),
    )


def _read_slide(
    root: ElementTree.Element, number: int, width: float, height: float
) -> tuple[PageView, list[RuledTable]]:
    rows: list[Row] = []
    tables: list[RuledTable] = []
    for shape in root.iterfind(".//p:sp", _NS):
        box = _xfrm(shape)
        paragraphs = [t for t in (_text(p) for p in shape.iterfind(".//a:p", _NS)) if t]
        if not paragraphs or box == (0.0, 0.0, 0.0, 0.0):
            continue
        step = (box[3] - box[1]) / len(paragraphs)
        for i, text in enumerate(paragraphs):
            line = (box[0], round(box[1] + i * step, 2), box[2], round(box[1] + (i + 1) * step, 2))
            rows.append(Row(number, [Cell(text, line)], ExtractionMethod.NATIVE_TEXT))
    for frame in root.iterfind(".//p:graphicFrame", _NS):
        table = frame.find(".//a:tbl", _NS)
        if table is None:
            continue
        origin = _xfrm(frame)
        widths = [_pt(c.get("w")) for c in table.iterfind("a:tblGrid/a:gridCol", _NS)]
        ruled_rows: list[list[RuledCell | None]] = []
        top = origin[1]
        for tr in table.iterfind("a:tr", _NS):
            row_height = _pt(tr.get("h"))
            left = origin[0]
            cells: list[RuledCell | None] = []
            row_cells: list[Cell] = []
            for column, tc in enumerate(tr.iterfind("a:tc", _NS)):
                cell_width = widths[column] if column < len(widths) else 0.0
                box = (
                    round(left, 2),
                    round(top, 2),
                    round(left + cell_width, 2),
                    round(top + row_height, 2),
                )
                text = _text(tc)
                merged = tc.get("hMerge") == "1" or tc.get("vMerge") == "1"
                cells.append(None if merged else RuledCell(text, box))
                if text:
                    row_cells.append(Cell(text, box))
                left += cell_width
            ruled_rows.append(cells)
            if row_cells:
                rows.append(Row(number, row_cells, ExtractionMethod.NATIVE_TEXT))
            top += row_height
        tables.append(RuledTable(number, origin, ruled_rows))
    rows.sort(key=lambda r: (round(r.bbox[1]), r.bbox[0]))
    return PageView(
        number, round(width, 2), round(height, 2), ExtractionMethod.NATIVE_TEXT, rows
    ), tables
