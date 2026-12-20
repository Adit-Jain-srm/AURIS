"""Strengths and strategies: the bold headings under the business chapter's two titles.
The document is synthetic (FAKE text), laid out with bold headings and plain paragraphs."""

from __future__ import annotations

from typing import Any

import pymupdf

from app.extraction.extractors.rhp import RhpExtractor
from app.extraction.types import Candidate
from tests.kit import context

Line = tuple[float, str, bool]  # y, text, bold


def _pdf(pages: list[list[Line]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=595, height=842)
        for y, text, bold in lines:
            page.insert_text((72, y), text, fontsize=10, fontname="hebo" if bold else "helv")
    data: bytes = doc.tobytes()
    return data


PAGE_1: list[Line] = [
    (80, "OUR STRENGTHS", True),
    (110, "Leading maker of example widgets with a proprietary", True),
    (122, "design process", True),
    (140, "We design every widget in house and own the design. See", False),
    (152, "Industry Overview on", False),
    (164, "page 166.", True),  # the bold tail of a cross-reference: not a heading
    (190, "Sound financials with healthy performance", True),
    (208, "Our revenue grew in each of the last three years.", False),
]
PAGE_2: list[Line] = [
    (80, "OUR STRATEGIES", True),
    (110, "Continued investment in research", True),
    (128, "We plan to spend more on research.", False),
    (156, "Pursue strategic partnerships", True),
    (174, "We plan to partner with larger makers.", False),
    (200, "OUR PRODUCTS", True),
    (230, "Widget range", True),  # after the chapter's next title: not a strategy
]


def run(*, titled: bool = True) -> list[Candidate]:
    sections: list[dict[str, Any]] = [
        {"level": 2, "title": "OUR BUSINESS", "start_page": 1, "end_page": 2}
    ]
    pdf = _pdf([PAGE_1, PAGE_2])
    out = RhpExtractor().extract(context(pdf, sections=sections if titled else []))
    return out.candidates


def values(found: list[Candidate], key: str) -> list[str]:
    return [str(c.value) for c in found if c.field_key == key]


def test_strengths_are_the_bold_headings_with_wrapped_lines_joined() -> None:
    assert values(run(), "business.strength") == [
        "Leading maker of example widgets with a proprietary design process",
        "Sound financials with healthy performance",
    ]


def test_strategies_stop_at_the_next_chapter_title() -> None:
    assert values(run(), "business.strategy") == [
        "Continued investment in research",
        "Pursue strategic partnerships",
    ]


def test_each_heading_cites_its_own_page_and_position() -> None:
    found = [c for c in run() if c.field_key.startswith("business.")]
    pages = {str(c.value): c.evidence.page for c in found}
    assert pages["Sound financials with healthy performance"] == 1
    assert pages["Pursue strategic partnerships"] == 2
    assert all(c.evidence.bbox[3] > c.evidence.bbox[1] for c in found)


def test_no_business_chapter_means_nothing_is_made_up() -> None:
    assert values(run(titled=False), "business.strength") == []
