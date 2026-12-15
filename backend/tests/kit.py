"""Builders for synthetic documents that reproduce the real layouts with FAKE values."""

from __future__ import annotations

import io
import zipfile

import pymupdf

from app.config import Settings
from app.extraction.context import DocumentContext
from app.extraction.pages import Segment
from app.models import PageKind

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
LABEL = "SYNTHETIC TEST DOCUMENT - NOT REAL DATA"


def text_pdf(pages: list[list[str]], *, size: tuple[int, int] = (595, 842)) -> bytes:
    """A PDF whose pages are lines of text, top to bottom."""
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=size[0], height=size[1])
        for i, line in enumerate(lines):
            page.insert_text((40, 60 + i * 14), line, fontsize=9, fontname="helv")
        page.insert_text(
            (40, size[1] - 14), LABEL, fontsize=6
        )  # at the foot, so line 1 stays content
    data: bytes = doc.tobytes()
    return data


Item = tuple[str, object]


def layout_pdf(pages: list[list[Item]], *, size: tuple[int, int] = (595, 842)) -> bytes:
    """A PDF laid out item by item, top to bottom, for layouts plain lines cannot show.

    ("row", [(x, text), ...]) puts pieces of text side by side on one line (a hanging indent);
    ("table", [[cell, ...], ...]) draws a ruled table, every cell boxed, columns of equal width.
    """
    doc = pymupdf.open()
    for items in pages:
        page = doc.new_page(width=size[0], height=size[1])
        y = 60.0
        for kind, payload in items:
            if kind == "row":
                for x, text in payload:  # type: ignore[attr-defined]
                    page.insert_text((x, y), text, fontsize=9, fontname="helv")
                y += 12
            elif kind == "table":
                rows: list[list[str]] = payload  # type: ignore[assignment]
                left, width, height = 40.0, 515.0, 16.0
                col = width / len(rows[0])
                y += 6
                for r, row in enumerate(rows):
                    top = y + r * height
                    for c, text in enumerate(row):
                        rect = pymupdf.Rect(left + c * col, top, left + (c + 1) * col, top + height)
                        page.draw_rect(rect, color=(0, 0, 0), width=0.6)
                        page.insert_text(
                            (rect.x0 + 2, rect.y1 - 5), text, fontsize=6.5, fontname="helv"
                        )
                y += len(rows) * height + 40  # far enough apart to stay separate tables
            else:
                raise ValueError(kind)
        page.insert_text((40, size[1] - 14), LABEL, fontsize=6)
    data: bytes = doc.tobytes()
    return data


def context(pdf: bytes, **kwargs: object) -> DocumentContext:
    return DocumentContext.from_bytes(
        pdf,
        document_sha256="0" * 64,
        filename="synthetic.pdf",
        settings=SETTINGS,
        **kwargs,  # type: ignore[arg-type]
    )


def ocr_context(pages: list[list[str]]) -> DocumentContext:
    """A scanned document: blank pages with OCR lines laid out top to bottom."""
    pdf = text_pdf([[] for _ in pages])
    segments = {
        n: [
            Segment(line, (40.0, 60.0 + i * 14, 500.0, 70.0 + i * 14), 0.98, f"ev_{n}_{i}")
            for i, line in enumerate(lines)
        ]
        for n, lines in enumerate(pages, start=1)
    }
    kinds = {n: PageKind.SCANNED for n in segments}
    return context(pdf, ocr_segments=segments, page_kinds=kinds)


def pptx_bytes(
    texts: list[str], table: list[list[str]] | None = None, *, slide_prefix: str = ""
) -> bytes:
    """A one-slide deck with text boxes and (optionally) a table, as PowerPoint writes them."""
    ns = (
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    )
    shapes = ""
    for i, line in enumerate(texts):
        shapes += (
            f'<p:sp><p:spPr><a:xfrm><a:off x="{228600}" y="{(5000000 + i * 400000)}"/>'
            '<a:ext cx="8000000" cy="300000"/></a:xfrm></p:spPr>'
            f"<p:txBody><a:p><a:r><a:t>{line}</a:t></a:r></a:p></p:txBody></p:sp>"
        )
    if table:
        cols = len(table[0])
        grid = "".join('<a:gridCol w="1500000"/>' for _ in range(cols))
        rows = "".join(
            '<a:tr h="400000">'
            + "".join(
                f"<a:tc><a:txBody><a:p><a:r><a:t>{c}</a:t></a:r></a:p></a:txBody></a:tc>"
                for c in row
            )
            + "</a:tr>"
            for row in table
        )
        shapes += (
            '<p:graphicFrame><p:xfrm><a:off x="228600" y="1000000"/><a:ext cx="9000000" cy="2000000"/></p:xfrm>'
            f"<a:graphic><a:graphicData><a:tbl><a:tblGrid>{grid}</a:tblGrid>{rows}</a:tbl></a:graphicData></a:graphic>"
            "</p:graphicFrame>"
        )
    slide = f"{slide_prefix}<p:sld {ns}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>"
    presentation = f'<p:presentation {ns}><p:sldSz cx="12192000" cy="6858000"/></p:presentation>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("ppt/presentation.xml", presentation)
        archive.writestr("ppt/slides/slide1.xml", slide)
    return buffer.getvalue()
