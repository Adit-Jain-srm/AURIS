"""Clearly labelled SYNTHETIC fixtures for development and tests.

These are NOT Tonbo documents and contain no real issuer data. They exercise the
same paths as the real packet: native text with bookmarks and page labels, an
image-only (scanned) page, and a scanned advertisement with a redaction box.

    python -m app.devtools.synthetic ../fixtures/synthetic
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pymupdf

LABEL = "SYNTHETIC TEST DOCUMENT - NOT TONBO DATA - FOR SOFTWARE TESTING ONLY"
ISSUER = "EXAMPLE OPTICS LIMITED (SYNTHETIC)"
_FIXED_DATE = "D:20261201000000+05'30'"
_A4 = (595, 842)

# Each entry: (page title, [body lines]). Index + 1 is the physical page number.
_RHP_PAGES: list[tuple[str, list[str]]] = [
    (
        "RED HERRING PROSPECTUS",
        [
            ISSUER,
            "Initial public offering of up to 1,00,00,000 Equity Shares of face value",
            "Rs. 10 each, comprising a Fresh Issue and an Offer for Sale.",
            "Book Running Lead Manager: Example Capital Advisors (synthetic)",
        ],
    ),
    (
        "TABLE OF CONTENTS",
        [
            "Section I - General .......................... 1",
            "Section II - Risk Factors ..................... 2",
            "Section III - Introduction .................... 3",
            "Section IV - Financial Information ............ 5",
        ],
    ),
    (
        "SECTION I - GENERAL: DEFINITIONS AND ABBREVIATIONS",
        [
            "Company / Issuer: Example Optics Limited (synthetic).",
            "Offer: the Fresh Issue together with the Offer for Sale.",
            "Restated Financial Information: restated consolidated statements.",
        ],
    ),
    (
        "SECTION II - RISK FACTORS",
        [
            "1. Our business depends on a small number of customers.",
            "2. We rely on imported components for our products.",
            "3. Delays in government contracts may affect our revenue.",
        ],
    ),
    (
        "SECTION III - INTRODUCTION: THE OFFER",
        [
            "Fresh Issue: up to 60,00,000 Equity Shares",
            "Offer for Sale: up to 40,00,000 Equity Shares",
            "Equity Shares outstanding prior to the Offer: 3,00,00,000",
            "Price Band: Rs. 100 to Rs. 105 per Equity Share",
            "Face value: Rs. 10 per Equity Share",
        ],
    ),
    (
        "CAPITAL STRUCTURE",
        [
            "Authorised share capital: 5,00,00,000 Equity Shares of Rs. 10 each",
            "Issued, subscribed and paid-up before the Offer: 3,00,00,000 Equity Shares",
            "Promoter and promoter group holding before the Offer: 72.50%",
        ],
    ),
    (
        "SECTION IV - FINANCIAL INFORMATION: RESTATED SUMMARY (Rs. in lakhs)",
        [
            "Particulars                       FY2024      FY2025      FY2026",
            "Revenue from operations        10,250.50   12,480.75   15,102.30",
            "Restated profit after tax       1,025.10    1,310.40    1,702.85",
            "Basis: restated consolidated",
        ],
    ),
    (
        "ANNEXURE - SCANNED BOARD RESOLUTION",
        [
            "Certified true copy of the resolution of the Board of Directors",
            "approving the Offer, passed on 15 September 2026.",
            "Signed for and on behalf of the Board (synthetic).",
        ],
    ),
]
_SCANNED_RHP_PAGE = 8  # rendered to an image: no text layer

_RHP_TOC = [
    [1, "Section I - General", 3],
    [2, "Definitions and Abbreviations", 3],
    [1, "Section II - Risk Factors", 4],
    [1, "Section III - Introduction", 5],
    [2, "The Offer", 5],
    [2, "Capital Structure", 6],
    [1, "Section IV - Financial Information", 7],
    [2, "Restated Summary Statements", 7],
    [1, "Annexure - Scanned Board Resolution", 8],
]

_AD_LINES = [
    ISSUER,
    "PRICE BAND: Rs. 100 TO Rs. 105 PER EQUITY SHARE OF FACE VALUE Rs. 10 EACH",
    "BID/OFFER OPENS ON: MONDAY, 12 OCTOBER 2026",
    "BID/OFFER CLOSES ON: WEDNESDAY, 14 OCTOBER 2026",
    "MINIMUM BID LOT: 142 EQUITY SHARES AND IN MULTIPLES OF 142 THEREAFTER",
    "REGISTERED OFFICE: [ADDRESS REDACTED IN SOURCE]",
]
_AD_REDACTED_LINE = 5  # index in _AD_LINES covered by a black box


def _write_page(page: pymupdf.Page, title: str, lines: list[str]) -> list[pymupdf.Rect]:
    """Write a labelled page; returns the rectangles of the body lines."""
    page.insert_text((50, 40), LABEL, fontsize=7, color=(0.6, 0, 0))
    page.insert_text((50, 90), title, fontsize=13, fontname="hebo")
    rects = []
    y = 130.0
    for line in lines:
        page.insert_text((50, y), line, fontsize=11, fontname="cour")
        rects.append(pymupdf.Rect(48, y - 11, 50 + 6.7 * len(line), y + 4))
        y += 24
    return rects


def _image_only_copy(source: pymupdf.Page, target_doc: pymupdf.Document, dpi: int) -> None:
    """Append a page that is just a picture of `source` (like a scanner would produce)."""
    pix = source.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    page = target_doc.new_page(width=source.rect.width, height=source.rect.height)
    page.insert_image(page.rect, stream=pix.tobytes("png"))


def _finish(doc: pymupdf.Document, title: str) -> bytes:
    doc.set_metadata(
        {
            "title": title,
            "author": "AURIS synthetic fixture generator",
            "subject": LABEL,
            "creator": "AURIS",
            "producer": "AURIS",
            "creationDate": _FIXED_DATE,
            "modDate": _FIXED_DATE,
        }
    )
    data: bytes = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    return data


def build_synthetic_rhp() -> bytes:
    doc = pymupdf.open()
    for number, (title, lines) in enumerate(_RHP_PAGES, start=1):
        if number == _SCANNED_RHP_PAGE:
            scratch = pymupdf.open()
            _write_page(scratch.new_page(width=_A4[0], height=_A4[1]), title, lines)
            _image_only_copy(scratch[0], doc, dpi=150)
            scratch.close()
        else:
            page = doc.new_page(width=_A4[0], height=_A4[1])
            _write_page(page, title, lines)
            page.insert_text((280, 815), f"page {number}", fontsize=8)
    doc.set_toc(_RHP_TOC)
    # Roman numerals for the front matter, then 1, 2, 3 ... as printed in an RHP.
    doc.set_page_labels(
        [
            {"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
            {"startpage": 2, "prefix": "", "style": "D", "firstpagenum": 1},
        ]
    )
    return _finish(doc, "Synthetic RHP - Example Optics Limited")


def build_synthetic_price_band_ad() -> bytes:
    scratch = pymupdf.open()
    source = scratch.new_page(width=_A4[0], height=_A4[1] / 2)
    rects = _write_page(
        source, "PUBLIC ANNOUNCEMENT (SYNTHETIC NEWSPAPER ADVERTISEMENT)", _AD_LINES
    )
    redaction = rects[_AD_REDACTED_LINE]
    source.draw_rect(
        pymupdf.Rect(redaction.x0 + 140, redaction.y0, redaction.x1, redaction.y1),
        color=(0, 0, 0),
        fill=(0, 0, 0),
    )
    doc = pymupdf.open()
    _image_only_copy(source, doc, dpi=200)
    scratch.close()
    return _finish(doc, "Synthetic price band advertisement")


def gold_labels() -> dict[str, Any]:
    """Hand-checked expected values for the synthetic fixtures (evaluation only).

    Kept apart from the PDFs: extraction must never read this file.
    """

    def field(
        key: str,
        value: str,
        unit: str | None,
        period: str | None,
        doc: str,
        page: int,
        basis: str | None = None,
    ) -> dict[str, Any]:
        return {
            "field_key": key,
            "value": value,
            "unit": unit,
            "period": period,
            "accounting_basis": basis,
            "document": doc,
            "page_number": page,
        }

    rhp, ad = "synthetic_rhp.pdf", "synthetic_price_band_ad.pdf"
    return {
        "label": LABEL,
        "format_version": 1,
        "documents": [
            {
                "file": rhp,
                "doc_type": "rhp",
                "page_count": len(_RHP_PAGES),
                "scanned_pages": [_SCANNED_RHP_PAGE],
                "page_labels": ["i", "ii", "1", "2", "3", "4", "5", "6"],
            },
            {
                "file": ad,
                "doc_type": "price_band_ad",
                "page_count": 1,
                "scanned_pages": [1],
                "redacted_pages": [1],
            },
        ],
        "fields": [
            field("issuer_name", "Example Optics Limited", None, None, rhp, 1),
            field("face_value", "10", "INR", None, rhp, 5),
            field("price_band_low", "100", "INR", None, rhp, 5),
            field("price_band_high", "105", "INR", None, rhp, 5),
            field("fresh_issue_shares", "6000000", "shares", None, rhp, 5),
            field("ofs_shares", "4000000", "shares", None, rhp, 5),
            field("pre_issue_shares", "30000000", "shares", None, rhp, 5),
            field("promoter_holding_pre_issue_pct", "72.50", "percent", None, rhp, 6),
            field(
                "revenue_from_operations", "10250.50", "INR_lakh", "FY2024", rhp, 7, "consolidated"
            ),
            field(
                "revenue_from_operations", "12480.75", "INR_lakh", "FY2025", rhp, 7, "consolidated"
            ),
            field(
                "revenue_from_operations", "15102.30", "INR_lakh", "FY2026", rhp, 7, "consolidated"
            ),
            field("profit_after_tax", "1025.10", "INR_lakh", "FY2024", rhp, 7, "consolidated"),
            field("profit_after_tax", "1310.40", "INR_lakh", "FY2025", rhp, 7, "consolidated"),
            field("profit_after_tax", "1702.85", "INR_lakh", "FY2026", rhp, 7, "consolidated"),
            field("price_band_low", "100", "INR", None, ad, 1),
            field("price_band_high", "105", "INR", None, ad, 1),
            field("bid_open_date", "2026-10-12", "date", None, ad, 1),
            field("bid_close_date", "2026-10-14", "date", None, ad, 1),
            field("minimum_bid_lot", "142", "shares", None, ad, 1),
        ],
    }


def write_fixtures(out_dir: Path) -> list[Path]:
    documents = out_dir / "documents"
    labels = out_dir / "labels"
    documents.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    written = [
        documents / "synthetic_rhp.pdf",
        documents / "synthetic_price_band_ad.pdf",
        labels / "gold_fields.json",
    ]
    written[0].write_bytes(build_synthetic_rhp())
    written[1].write_bytes(build_synthetic_price_band_ad())
    written[2].write_text(json.dumps(gold_labels(), indent=2) + "\n")
    return written


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "../fixtures/synthetic")
    for path in write_fixtures(target):
        print(path)
