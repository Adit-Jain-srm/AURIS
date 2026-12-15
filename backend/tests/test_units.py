"""Unit tests for the small pure pieces."""

from __future__ import annotations

import io

import numpy as np
import pytest

from app.config import Settings
from app.ingestion.classify import classify_document
from app.ingestion.evidence import stable_evidence_id
from app.ingestion.files import (
    UnsupportedFormat,
    UploadTooLarge,
    detect_format,
    read_and_hash,
    safe_filename,
    sha256_bytes,
)
from app.ingestion.imaging import crop_png, detect_redactions, px_to_pt
from app.ingestion.pdf import classify_page_kind, section_path_for_page
from app.models import DocumentType, ExtractionMethod, PageKind
from app.storage import LocalObjectStore, ObjectNotFound, validate_key

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]


def test_sha256_matches_known_value() -> None:
    assert sha256_bytes(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_read_and_hash_enforces_limit() -> None:
    data, digest = read_and_hash(io.BytesIO(b"abc"), 10)
    assert data == b"abc" and digest == sha256_bytes(b"abc")
    with pytest.raises(UploadTooLarge):
        read_and_hash(io.BytesIO(b"x" * 11), 10)


@pytest.mark.parametrize(
    ("name", "data"),
    [("a.pdf", b"%PDF-1.7 ..."), ("a.PNG", b"\x89PNG\r\n\x1a\n...."), ("a.csv", b"x,y\n1,2")],
)
def test_detect_format_accepts_matching_content(name: str, data: bytes) -> None:
    assert detect_format(name, data)


@pytest.mark.parametrize(
    ("name", "data"),
    [("a.exe", b"MZ"), ("a.pdf", b"hello"), ("a.xlsx", b"%PDF-"), ("noext", b"%PDF-")],
)
def test_detect_format_rejects_mismatches(name: str, data: bytes) -> None:
    with pytest.raises(UnsupportedFormat):
        detect_format(name, data)


def test_safe_filename_strips_directories() -> None:
    assert safe_filename("../../a/b\\c.pdf") == "c.pdf"
    assert safe_filename("   ") == "unnamed"


def test_page_kind_rules() -> None:
    assert classify_page_kind(500, 0.0, SETTINGS) == PageKind.NATIVE
    assert classify_page_kind(0, 0.99, SETTINGS) == PageKind.SCANNED
    assert classify_page_kind(3, 0.1, SETTINGS) == PageKind.NATIVE  # sparse but real text
    assert classify_page_kind(0, 0.0, SETTINGS) == PageKind.EMPTY
    # A page with a full-page background image but real text is not scanned.
    assert classify_page_kind(400, 0.99, SETTINGS) == PageKind.NATIVE


def test_section_path_nests_by_level() -> None:
    sections = [
        {"level": 1, "title": "A", "start_page": 1, "end_page": 4},
        {"level": 2, "title": "A.1", "start_page": 2, "end_page": 3},
        {"level": 1, "title": "B", "start_page": 5, "end_page": 6},
    ]
    assert section_path_for_page(sections, 1) == ["A"]
    assert section_path_for_page(sections, 3) == ["A", "A.1"]
    assert section_path_for_page(sections, 4) == ["A"]
    assert section_path_for_page(sections, 6) == ["B"]
    assert section_path_for_page(sections, 9) == []


def test_evidence_id_is_stable_and_sensitive() -> None:
    args = ("a" * 64, 3, (1.0, 2.0, 3.0, 4.0), ExtractionMethod.OCR, "Price band")
    assert stable_evidence_id(*args) == stable_evidence_id(*args)
    assert stable_evidence_id(*args) == stable_evidence_id(
        "a" * 64, 3, (1.04, 2.0, 3.0, 4.0), ExtractionMethod.OCR, "Price  band"
    )  # sub-0.1pt jitter and whitespace do not change the id
    for changed in (
        ("b" * 64, 3, (1.0, 2.0, 3.0, 4.0), ExtractionMethod.OCR, "Price band"),
        ("a" * 64, 4, (1.0, 2.0, 3.0, 4.0), ExtractionMethod.OCR, "Price band"),
        ("a" * 64, 3, (1.0, 2.0, 3.0, 9.0), ExtractionMethod.OCR, "Price band"),
        ("a" * 64, 3, (1.0, 2.0, 3.0, 4.0), ExtractionMethod.NATIVE_TEXT, "Price band"),
        ("a" * 64, 3, (1.0, 2.0, 3.0, 4.0), ExtractionMethod.OCR, "Price bands"),
    ):
        assert stable_evidence_id(*changed) != stable_evidence_id(*args)


def test_classifier_manual_choice_wins() -> None:
    result = classify_document("anything.pdf", "red herring prospectus", DocumentType.OTHER)
    assert (result.doc_type, result.method) == (DocumentType.OTHER, "manual")


def test_classifier_uses_filename_and_text() -> None:
    assert classify_document("Investment_Policy_extract.pdf", "").doc_type == (
        DocumentType.INVESTMENT_POLICY
    )
    assert classify_document(
        "scan001.pdf", "Price Band Rs 10 to Rs 12. Bid/Offer opens on"
    ).doc_type == (DocumentType.PRICE_BAND_AD)


def test_classifier_does_not_guess_when_unclear() -> None:
    result = classify_document("scan001.pdf", "lorem ipsum")
    assert result.doc_type == DocumentType.OTHER
    assert result.confidence == 0.0


def test_redaction_detection_finds_solid_boxes_only() -> None:
    page = np.full((400, 600), 255, np.uint8)
    page[100:140, 200:500] = 0  # solid black box
    page[250:252, 50:550] = 0  # a thin table rule
    for x in range(60, 400, 14):  # text-like specks
        page[300:312, x : x + 6] = 0
    boxes = detect_redactions(page)
    assert len(boxes) == 1
    x0, y0, x1, y1 = boxes[0]
    assert (x0, y0, x1, y1) == (200.0, 100.0, 500.0, 140.0)


def test_px_to_pt_and_crop() -> None:
    assert px_to_pt((144.0, 72.0, 288.0, 144.0), 144) == (72.0, 36.0, 144.0, 72.0)
    rgb = np.full((300, 300, 3), 255, np.uint8)
    assert crop_png(rgb, (10.0, 10.0, 50.0, 40.0), 72).startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        crop_png(rgb, (500.0, 500.0, 600.0, 600.0), 72)


def test_local_store_roundtrip_and_key_safety(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = LocalObjectStore(tmp_path)
    store.put("documents/abc/original.pdf", b"data", "application/pdf")
    assert store.exists("documents/abc/original.pdf")
    assert store.get("documents/abc/original.pdf") == b"data"
    with pytest.raises(ObjectNotFound):
        store.get("documents/nope.pdf")
    for bad in ("../x", "/abs", "a/../b", "a//b", ""):
        with pytest.raises(ValueError):
            validate_key(bad)


def test_meaningful_chars_ignores_junk_text_layers() -> None:
    from app.ingestion.pdf import clean_text, meaningful_chars

    # What some real scanned newspaper pages carry: control codes and glyph IDs, no words.
    junk = "\x01\x02\n\x03\x04\x05 \x06\x07�"
    assert meaningful_chars(junk) == 0
    assert meaningful_chars("Price Band: Rs. 665 to Rs. 700") == 24
    assert meaningful_chars("₹475.00 – ₹500.00") == 15
    # NUL bytes cannot be stored in PostgreSQL text; other control codes are noise.
    assert clean_text("a\x00b\x01c\nd\te") == "abc\nd\te"


def test_full_page_picture_with_a_small_text_stub_is_a_scan() -> None:
    # The real newspaper ads: one full-page image plus ~47 characters of text on top.
    assert classify_page_kind(47, 1.0, SETTINGS) == PageKind.SCANNED
    assert classify_page_kind(199, 0.95, SETTINGS) == PageKind.SCANNED
    # But a page with a background picture and a real body of text stays native.
    assert classify_page_kind(200, 1.0, SETTINGS) == PageKind.NATIVE
    assert classify_page_kind(47, 0.4, SETTINGS) == PageKind.NATIVE


def test_ocr_render_dpi_is_capped_for_newspaper_sized_pages() -> None:
    import pymupdf

    from app.ingestion.imaging import ocr_render_dpi

    # Separate documents: PyMuPDF invalidates earlier page objects when a page is added.
    a4 = pymupdf.open().new_page(width=595, height=842)
    assert ocr_render_dpi(a4, SETTINGS) == SETTINGS.ocr_dpi  # 300 dpi gives 3507 px: fine
    newspaper = pymupdf.open().new_page(width=1500, height=2384)
    dpi = ocr_render_dpi(newspaper, SETTINGS)
    assert dpi < SETTINGS.ocr_dpi
    assert 2384 / 72 * dpi <= SETTINGS.ocr_max_side_px


def test_rhp_cover_that_mentions_the_price_band_is_still_an_rhp() -> None:
    cover = (
        "RED HERRING PROSPECTUS Dated October 10, 2026 100% Book Built Offer "
        "PRICE BAND: Rs. 665 TO Rs. 700 PER EQUITY SHARE. BID/OFFER OPENS ON THURSDAY, "
        "OCTOBER 15, 2026. RISK FACTORS beginning on page 21"
    )
    assert classify_document("offer_document.pdf", cover).doc_type == DocumentType.RHP


def test_page_count_separates_a_long_prospectus_from_a_short_ad() -> None:
    mentions_both = (
        "RED HERRING PROSPECTUS Dated October 10, 2026. PRICE BAND Rs. 665 TO Rs. 700. "
        "BID/OFFER OPENS ON THURSDAY. BASIS FOR OFFER PRICE. RISK FACTORS."
    )
    long_doc = classify_document("TIIL scan.pdf", mentions_both, page_count=554)
    short_doc = classify_document("TIIL_Price Band Ad.pdf", mentions_both, page_count=6)
    assert long_doc.doc_type == DocumentType.RHP
    assert short_doc.doc_type == DocumentType.PRICE_BAND_AD
