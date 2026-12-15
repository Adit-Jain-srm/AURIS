"""Chapters from a printed table of contents, for PDFs without bookmarks.

An offer document lists its sections with dot leaders and printed page numbers:

    SECTION III – INTRODUCTION ........................ 84
    THE OFFER ......................................... 84

The printed numbers differ from the PDF's physical page numbers (the cover and contents are
unnumbered), so each page's own printed number is read from its first line to map between them.
"""

from __future__ import annotations

import re
import statistics
from typing import Any

import pymupdf

_LEADER = re.compile(r"^(?P<title>.*?)\s*\.{4,}\s*(?P<page>\d{1,4})\s*$")
_MAX_TOC_SCAN = 25
_MIN_TOC_ENTRIES = 8


def printed_page_number(page: pymupdf.Page) -> int | None:
    """The number printed at the head (or foot) of a page, if it is a lone number."""
    lines = [line.strip() for line in page.get_text("text").splitlines() if line.strip()]
    for candidate in (lines[:1], lines[-1:]):
        if candidate and re.fullmatch(r"\d{1,4}", candidate[0]):
            return int(candidate[0])
    return None


def printed_page_map(pdf: pymupdf.Document) -> dict[int, int]:
    """printed number -> physical page (1-based), for pages that print their own number."""
    mapping: dict[int, int] = {}
    for index in range(pdf.page_count):
        number = printed_page_number(pdf[index])
        if number is not None and number not in mapping:
            mapping[number] = index + 1
    return mapping


def _entries(pdf: pymupdf.Document) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []
    for index in range(min(pdf.page_count, _MAX_TOC_SCAN)):
        text = pdf[index].get_text("text")
        page_entries: list[tuple[str, int]] = []
        pending = ""
        for raw in text.splitlines():
            line = raw.strip()
            if not line or re.fullmatch(r"TABLE OF CONTENTS", line, re.I):
                pending = ""
                continue
            match = _LEADER.match(line)
            if match:
                title = " ".join(f"{pending} {match['title']}".split())
                pending = ""
                if title:
                    page_entries.append((title, int(match["page"])))
            elif line.isupper() and len(line) > 3 and not re.search(r"\d{3,}", line):
                pending = line  # a title wrapped onto the next line
            else:
                pending = ""
        if len(page_entries) >= 3:
            entries.extend(page_entries)
    return entries if len(entries) >= _MIN_TOC_ENTRIES else []


def printed_toc_sections(pdf: pymupdf.Document) -> list[dict[str, Any]]:
    """Section page ranges (physical pages) from the printed contents; [] if there is none."""
    entries = _entries(pdf)
    if not entries:
        return []
    mapping = printed_page_map(pdf)
    if not mapping:
        return []
    offset = int(statistics.median(physical - printed for printed, physical in mapping.items()))

    def physical(printed: int) -> int:
        return mapping.get(printed, min(max(printed + offset, 1), pdf.page_count))

    starts = [(title, physical(page)) for title, page in entries]
    sections: list[dict[str, Any]] = []
    for index, (title, start) in enumerate(starts):
        level = 1 if re.match(r"SECTION\s+[IVXL]+\b", title, re.I) else 2
        end = pdf.page_count
        for later_title, later_start in starts[index + 1 :]:
            later_level = 1 if re.match(r"SECTION\s+[IVXL]+\b", later_title, re.I) else 2
            if later_level <= level:
                end = max(start, later_start - 1)
                break
        sections.append({"level": level, "title": title, "start_page": start, "end_page": end})
    return sections
