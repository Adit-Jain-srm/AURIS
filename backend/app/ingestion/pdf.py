"""Native PDF reading with PyMuPDF: page text, text blocks, page kind and TOC slicing.

Coordinates are PDF points in the page as displayed (rotation applied), origin
top-left, so a bbox lines up with the rendered page image.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Any

import pymupdf

from app.config import Settings
from app.models import PageKind

BBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class TextBlock:
    bbox: BBox
    text: str


@dataclass
class PageAnalysis:
    page_number: int  # 1-based physical page
    page_label: str | None
    width: float
    height: float
    kind: PageKind
    char_count: int
    image_coverage: float
    text: str
    blocks: list[TextBlock] = field(default_factory=list)


def open_pdf(data: bytes) -> pymupdf.Document:
    return pymupdf.open(stream=data, filetype="pdf")


def _displayed(page: pymupdf.Page, rect: Any) -> BBox:
    r = pymupdf.Rect(rect) * page.rotation_matrix
    r.normalize()
    return (round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2))


def image_coverage(page: pymupdf.Page) -> float:
    """Share of the page area covered by images (overlaps counted once per image, capped)."""
    page_rect = page.rect
    page_area = page_rect.width * page_rect.height
    if page_area <= 0:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        bbox = pymupdf.Rect(info["bbox"]) * page.rotation_matrix
        bbox.normalize()
        clipped = bbox & page_rect
        if not clipped.is_empty:
            covered += clipped.width * clipped.height
    return round(min(covered / page_area, 1.0), 4)


def clean_text(text: str) -> str:
    """Drop control characters (keeping newlines and tabs).

    PostgreSQL cannot store NUL characters, and a damaged text layer is full of them.
    """
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")


def meaningful_chars(text: str) -> int:
    """Count characters a person could read: letters, digits, punctuation and symbols.

    Whitespace, control codes, private-use glyph IDs and the replacement character are
    ignored, so a garbled or placeholder text layer counts as (almost) no text.
    """
    return sum(
        1 for ch in text if ch != "�" and not ch.isspace() and unicodedata.category(ch)[0] in "LNPS"
    )


def classify_page_kind(char_count: int, coverage: float, settings: Settings) -> PageKind:
    # A page that is (almost) one big picture with little real text is a scan, even if it
    # carries a small text stub (a header, a watermark, or the junk some scanners leave).
    if (
        coverage >= settings.scanned_full_page_coverage
        and char_count < settings.scanned_full_page_max_chars
    ):
        return PageKind.SCANNED
    if char_count >= settings.scanned_min_chars:
        return PageKind.NATIVE
    if coverage >= settings.scanned_min_image_coverage:
        return PageKind.SCANNED
    if char_count > 0:
        return PageKind.NATIVE  # sparse but genuine text (e.g. a divider page)
    return PageKind.EMPTY


def analyze_page(page: pymupdf.Page, page_number: int, settings: Settings) -> PageAnalysis:
    raw_text = page.get_text("text")
    text = clean_text(raw_text)
    char_count = meaningful_chars(raw_text)
    coverage = image_coverage(page)
    blocks = [
        TextBlock(_displayed(page, block[:4]), cleaned)
        for block in page.get_text("blocks", sort=True)
        if block[6] == 0 and meaningful_chars(block[4]) > 0
        for cleaned in [clean_text(block[4]).strip()]
    ]
    label = page.get_label() or None
    return PageAnalysis(
        page_number=page_number,
        page_label=label,
        width=round(page.rect.width, 2),
        height=round(page.rect.height, 2),
        kind=classify_page_kind(char_count, coverage, settings),
        char_count=char_count,
        image_coverage=coverage,
        text=text,
        blocks=blocks,
    )


def toc_sections(doc: pymupdf.Document) -> list[dict[str, Any]]:
    """Turn PDF bookmarks into page ranges (chapter slices).

    A section runs from its start page to the page before the next section at
    the same or a higher level.
    """
    toc = [entry for entry in doc.get_toc(simple=True) if entry[2] >= 1]
    sections: list[dict[str, Any]] = []
    for index, (level, title, start) in enumerate(toc):
        end = doc.page_count
        for later_level, _later_title, later_start in toc[index + 1 :]:
            if later_level <= level:
                end = max(start, later_start - 1)
                break
        sections.append(
            {"level": level, "title": " ".join(title.split()), "start_page": start, "end_page": end}
        )
    return sections


def section_path_for_page(sections: list[dict[str, Any]], page_number: int) -> list[str]:
    """Titles of the nested sections containing a page, outermost first."""
    path: list[str] = []
    for section in sections:
        if section["start_page"] <= page_number <= section["end_page"]:
            level = section["level"]
            path = [*path[: level - 1], section["title"]]
    return path
