"""IC Note as a PDF: the Word note, rendered page by page, so the two can never disagree.

The PDF is made from the finished DOCX (its headings, paragraphs, bullets and tables, in order),
not from a second copy of the layout. PyMuPDF draws it; no extra service is needed. Every page
carries the draft banner and a page number in the footer.
"""

from __future__ import annotations

import io
from html import escape
from itertools import groupby

import pymupdf
from docx import Document as DocxDocument
from docx.document import Document as DocxDoc
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.exports.data import ExportData
from app.exports.ic_note import build_ic_note

_CSS = """
body { font-family: sans-serif; font-size: 8.5pt; color: #111; }
h1 { font-size: 17pt; margin: 0 0 6pt 0; }
h2 { font-size: 12.5pt; margin: 13pt 0 4pt 0; border-bottom: 1px solid #999; }
h3 { font-size: 10pt; margin: 9pt 0 3pt 0; }
p { margin: 2pt 0; }
ul { margin: 2pt 0 2pt 12pt; padding: 0; }
li { margin: 1pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 6pt 0; }
td, th { border: 0.6pt solid #888; padding: 2.5pt 3pt; vertical-align: top; }
.small { font-size: 6.2pt; }
.cellp { margin: 0 0 1.5pt 0; }
"""

_PAGE = pymupdf.paper_rect("a4")
_BODY = pymupdf.Rect(34, 34, _PAGE.width - 34, _PAGE.height - 46)


def _runs(paragraph: Paragraph) -> str:
    parts: list[str] = []
    for run in paragraph.runs:
        text = escape(run.text)
        if not text:
            continue
        if run.font.size is not None and run.font.size.pt <= 8:
            text = f'<span class="small">{text}</span>'
        colour = run.font.color.rgb if run.font.color is not None and run.font.color.type else None
        if colour is not None:
            text = f'<span style="color:#{colour}">{text}</span>'
        if run.italic:
            text = f"<i>{text}</i>"
        if run.bold:
            text = f"<b>{text}</b>"
        parts.append(text)
    return "".join(parts)


def _cell(cell) -> str:  # type: ignore[no-untyped-def]
    lines = [f'<p class="cellp">{_runs(p)}</p>' for p in cell.paragraphs if p.text.strip()]
    return "".join(lines) or "&nbsp;"


def _table(table: Table) -> str:
    rows = []
    for row in table.rows:
        seen: set[int] = set()
        cells = []
        for cell in row.cells:
            if id(cell._tc) in seen:  # merged cells repeat in python-docx
                continue
            seen.add(id(cell._tc))
            cells.append(f"<td>{_cell(cell)}</td>")
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table>{''.join(rows)}</table>"


def _blocks(doc: DocxDoc) -> list[tuple[str, str]]:
    """(kind, html) for every paragraph and table, in document order."""
    out: list[tuple[str, str]] = []
    for element in doc.element.body.iterchildren():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(element, doc)
            if not paragraph.text.strip():
                continue
            style = paragraph.style.name if paragraph.style is not None else ""
            body = _runs(paragraph)
            if style == "Title":
                out.append(("h", f"<h1>{body}</h1>"))
            elif style == "Heading 1":
                out.append(("h", f"<h2>{body}</h2>"))
            elif style.startswith("Heading"):
                out.append(("h", f"<h3>{body}</h3>"))
            elif style == "List Bullet":
                out.append(("li", f"<li>{body}</li>"))
            else:
                out.append(("p", f"<p>{body}</p>"))
        elif tag == "tbl":
            out.append(("t", _table(Table(element, doc))))
    return out


def _html(doc: DocxDoc) -> str:
    chunks: list[str] = []
    for kind, group in groupby(_blocks(doc), key=lambda block: block[0]):
        items = [html for _, html in group]
        chunks.append(f"<ul>{''.join(items)}</ul>" if kind == "li" else "".join(items))
    return f"<html><body>{''.join(chunks)}</body></html>"


def docx_to_pdf(docx: bytes, banner: str) -> bytes:
    """Render a DOCX note as an A4 PDF with `banner` and the page number in every footer."""
    doc = DocxDocument(io.BytesIO(docx))
    story = pymupdf.Story(html=_html(doc), user_css=_CSS)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(_PAGE)
        more, _ = story.place(_BODY)
        story.draw(device)
        writer.end_page()
    writer.close()

    pdf = pymupdf.open(stream=buffer.getvalue(), filetype="pdf")
    total = pdf.page_count
    for number in range(1, total + 1):
        page = pdf[number - 1]
        page.insert_text((34, _PAGE.height - 26), banner, fontsize=7, color=(0.72, 0.11, 0.11))
        page.insert_text(
            (_PAGE.width - 34 - 52, _PAGE.height - 26),
            f"Page {number} of {total}",
            fontsize=7,
            color=(0.35, 0.35, 0.35),
        )
    pdf.set_metadata(
        {
            "title": doc.core_properties.title or "IC Note (DRAFT)",
            "keywords": doc.core_properties.keywords or "DRAFT",
            "producer": "AURIS draft export",
        }
    )
    return bytes(pdf.tobytes(deflate=True, garbage=3))


def build_ic_note_pdf(data: ExportData) -> bytes:
    banner = "DRAFT: not approved. For review only; not an investment decision."
    if data.synthetic:
        banner += "  SYNTHETIC test data: not Tonbo."
    return docx_to_pdf(build_ic_note(data), banner)
