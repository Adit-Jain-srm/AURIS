"""End-to-end API tests: upload -> register -> extract native/scanned evidence."""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from tests.conftest import FakeOcr

PDF = "application/pdf"


def upload(client: TestClient, name: str, data: bytes, **form: str) -> dict:
    response = client.post(
        "/api/documents", files={"file": (name, data, PDF)}, data={"is_synthetic": "true", **form}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_health_reports_services(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["storage"] == "local"
    assert body["ocr_engine"] == "fake-ocr-1.0"


def test_upload_registers_metadata_and_fingerprint(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(
        client,
        "rhp.pdf",
        rhp_pdf,
        doc_type="rhp",
        version_label="v1",
        owner="analyst-1",
        document_date="2026-10-01",
        confidentiality="internal",
    )
    assert doc["sha256"] == hashlib.sha256(rhp_pdf).hexdigest()
    assert doc["size_bytes"] == len(rhp_pdf)
    assert doc["doc_type"] == "rhp"
    assert doc["classification_method"] == "manual"
    assert doc["version_label"] == "v1"
    assert doc["owner"] == "analyst-1"
    assert doc["document_date"] == "2026-10-01"
    assert doc["confidentiality"] == "internal"
    assert doc["is_synthetic"] is True
    assert doc["ingested_at"].endswith(("Z", "+00:00"))


def test_extraction_completes_after_upload(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert detail["status"] == "extracted"
    assert detail["page_count"] == 8
    assert detail["extractor_version"].startswith("ingest-")
    assert detail["extracted_at"] is not None


def test_original_pdf_page_numbers_and_labels_are_preserved(
    client: TestClient, rhp_pdf: bytes
) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    pages = client.get(f"/api/documents/{doc['id']}").json()["pages"]
    assert [p["page_number"] for p in pages] == list(range(1, 9))
    # Printed labels differ from physical numbers: i, ii, then 1..6.
    assert [p["page_label"] for p in pages] == ["i", "ii", "1", "2", "3", "4", "5", "6"]


def test_native_text_and_evidence_with_coordinates(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    page = client.get(f"/api/documents/{doc['id']}/pages/5").json()
    assert page["kind"] == "native"
    assert page["ocr_status"] == "not_needed"
    assert "Price Band: Rs. 100 to Rs. 105" in page["text"]
    hit = next(e for e in page["evidence"] if "Price Band" in e["text"])
    assert hit["method"] == "native_text"
    assert hit["confidence"] is None
    assert hit["document_sha256"] == doc["sha256"]
    x0, y0, x1, y1 = hit["bbox"]
    assert 0 <= x0 < x1 <= page["width"] and 0 <= y0 < y1 <= page["height"]
    assert hit["id"].startswith("ev_")


def test_toc_slicing_gives_chapters_and_page_section_paths(
    client: TestClient, rhp_pdf: bytes
) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    detail = client.get(f"/api/documents/{doc['id']}").json()
    by_title = {s["title"]: s for s in detail["toc"]}
    offer = by_title["The Offer"]
    assert (offer["start_page"], offer["end_page"]) == (5, 5)
    intro = by_title["Section III - Introduction"]
    assert (intro["start_page"], intro["end_page"]) == (5, 6)  # level-1 spans its sub-sections
    page6 = next(p for p in detail["pages"] if p["page_number"] == 6)
    assert page6["section_path"] == ["Section III - Introduction", "Capital Structure"]


def test_scanned_page_is_detected_and_ocr_evidence_has_crop(
    client: TestClient, rhp_pdf: bytes, fake_ocr: FakeOcr
) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    pages = {p["page_number"]: p for p in client.get(f"/api/documents/{doc['id']}").json()["pages"]}
    assert pages[8]["kind"] == "scanned"
    assert pages[8]["image_coverage"] > 0.9
    assert pages[8]["ocr_status"] == "completed"
    assert pages[8]["ocr_engine"] == "fake-ocr-1.0"
    assert all(p["kind"] == "native" for n, p in pages.items() if n != 8)
    assert fake_ocr.calls == 1  # only the scanned page is OCR'd

    page = client.get(f"/api/documents/{doc['id']}/pages/8").json()
    evidence = page["evidence"][0]
    assert evidence["method"] == "ocr"
    assert evidence["confidence"] == 0.98
    crop = client.get(f"/api/evidence/{evidence['id']}/crop")
    assert crop.status_code == 200
    assert crop.headers["content-type"] == "image/png"
    assert crop.content.startswith(b"\x89PNG")


def test_native_evidence_crop_is_rendered_on_demand(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    page = client.get(f"/api/documents/{doc['id']}/pages/5").json()
    crop = client.get(f"/api/evidence/{page['evidence'][0]['id']}/crop")
    assert crop.status_code == 200
    assert crop.content.startswith(b"\x89PNG")


def test_scanned_pages_without_ocr_engine_are_flagged_not_guessed(
    client_without_ocr: TestClient, rhp_pdf: bytes
) -> None:
    client = client_without_ocr
    doc = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    page = client.get(f"/api/documents/{doc['id']}/pages/8").json()
    assert page["kind"] == "scanned"
    assert page["ocr_status"] == "unavailable"
    assert page["text"] == ""
    assert page["evidence"] == []
    assert client.get("/api/stats").json()["pages_needing_ocr_review"] == 1


def test_redaction_box_is_detected_on_scanned_ad(client: TestClient, ad_pdf: bytes) -> None:
    doc = upload(client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    page = client.get(f"/api/documents/{doc['id']}/pages/1").json()
    assert page["kind"] == "scanned"
    assert page["redacted_regions"], "the black box over the address should be found"
    x0, y0, x1, y1 = page["redacted_regions"][0]
    assert x1 > x0 and y1 > y0
    assert y1 < page["height"]


def test_duplicate_upload_is_rejected_with_existing_id(client: TestClient, rhp_pdf: bytes) -> None:
    first = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    again = client.post("/api/documents", files={"file": ("copy.pdf", rhp_pdf, PDF)})
    assert again.status_code == 409
    assert again.json()["detail"]["document_id"] == first["id"]
    assert len(client.get("/api/documents").json()) == 1


def test_unsupported_extension_is_rejected(client: TestClient) -> None:
    response = client.post("/api/documents", files={"file": ("virus.exe", b"MZ....", PDF)})
    assert response.status_code == 415


def test_content_must_match_extension(client: TestClient) -> None:
    response = client.post("/api/documents", files={"file": ("fake.pdf", b"not a pdf", PDF)})
    assert response.status_code == 415
    assert "does not match" in response.json()["detail"]


def test_empty_file_is_rejected(client: TestClient) -> None:
    assert client.post("/api/documents", files={"file": ("e.pdf", b"", PDF)}).status_code == 400


def test_oversize_upload_is_rejected(client: TestClient, rhp_pdf: bytes) -> None:
    client.app.state.services.settings.max_upload_mb = 0  # type: ignore[attr-defined]
    client.app.state.services.settings.__dict__["max_upload_mb"] = 0  # type: ignore[attr-defined]
    response = client.post("/api/documents", files={"file": ("big.pdf", rhp_pdf, PDF)})
    assert response.status_code == 413


def test_corrupt_pdf_is_marked_failed_not_crashed(client: TestClient) -> None:
    broken = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
    doc = upload(client, "broken.pdf", broken)
    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert detail["status"] == "failed"
    assert "no readable pages" in detail["status_detail"]
    assert detail["pages"] == []


def test_password_protected_pdf_is_marked_failed_with_a_clear_reason(client: TestClient) -> None:
    import pymupdf

    source = pymupdf.open()
    source.new_page().insert_text((72, 72), "secret")
    locked = source.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    doc = upload(client, "locked.pdf", locked)
    detail = client.get(f"/api/documents/{doc['id']}").json()
    assert detail["status"] == "failed"
    assert "password-protected" in detail["status_detail"]


def test_non_pdf_formats_are_registered_but_not_extracted(client: TestClient) -> None:
    response = client.post(
        "/api/documents",
        files={"file": ("sheet.csv", b"a,b\n1,2\n", "text/csv")},
        data={"is_synthetic": "true"},
    )
    assert response.status_code == 201
    detail = client.get(f"/api/documents/{response.json()['id']}").json()
    assert detail["status"] == "unsupported"
    assert detail["pages"] == []


def test_filename_cannot_escape_storage(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(client, "../../etc/passwd.pdf", rhp_pdf)
    assert doc["filename"] == "passwd.pdf"


def test_page_image_and_original_download(client: TestClient, rhp_pdf: bytes) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf)
    image = client.get(f"/api/documents/{doc['id']}/pages/3/image?dpi=60")
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    assert client.get(f"/api/documents/{doc['id']}/pages/99/image").status_code == 404
    original = client.get(f"/api/documents/{doc['id']}/file")
    assert original.content == rhp_pdf


def test_unknown_ids_return_404(client: TestClient) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/documents/{missing}").status_code == 404
    assert client.get("/api/evidence/ev_nope").status_code == 404
    assert client.get(f"/api/runs/{missing}").status_code == 404


def test_reextraction_is_idempotent_and_keeps_evidence_ids(
    client: TestClient, rhp_pdf: bytes
) -> None:
    doc = upload(client, "rhp.pdf", rhp_pdf)
    before = client.get(f"/api/documents/{doc['id']}/pages/5").json()["evidence"]
    stats_before = client.get("/api/stats").json()
    assert client.post(f"/api/documents/{doc['id']}/extract").status_code == 202
    after = client.get(f"/api/documents/{doc['id']}/pages/5").json()["evidence"]
    assert [e["id"] for e in before] == [e["id"] for e in after]
    assert client.get("/api/stats").json()["evidence"] == stats_before["evidence"]


def test_classification_suggests_a_type_when_not_given(client: TestClient, ad_pdf: bytes) -> None:
    doc = upload(client, "price_band_ad.pdf", ad_pdf)
    assert doc["classification_method"] == "heuristic"
    assert doc["doc_type"] == "price_band_ad"
    assert doc["classification_reason"]


def test_stats(client: TestClient, rhp_pdf: bytes, ad_pdf: bytes) -> None:
    upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    upload(client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    stats = client.get("/api/stats").json()
    assert stats["documents"] == 2
    assert stats["synthetic_documents"] == 2
    assert stats["pages"] == 9
    assert stats["scanned_pages"] == 2
    assert stats["documents_by_status"] == {"extracted": 2}
    assert stats["evidence"] > 0


def test_real_ocr_reads_the_scanned_advertisement(
    client_real_ocr: TestClient, ad_pdf: bytes
) -> None:
    client = client_real_ocr
    doc = upload(client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    page = client.get(f"/api/documents/{doc['id']}/pages/1").json()
    assert page["ocr_status"] == "completed"
    text = page["text"].upper()
    assert "PRICE BAND" in text
    assert "100" in text and "105" in text
    assert "12 OCTOBER 2026" in text
    assert all(e["confidence"] > 0.5 for e in page["evidence"])


def _scan_with_text_stub(ad_pdf: bytes) -> bytes:
    """The scanned ad with a short real-text header added, as on the real newspaper scans."""
    import pymupdf

    with pymupdf.open(stream=ad_pdf, filetype="pdf") as doc:
        doc[0].insert_text((10, 12), "FINANCIAL EXPRESS  12 OCT 2026  page 20", fontsize=6)
        data: bytes = doc.tobytes()
    return data


def test_scan_with_a_small_text_stub_is_still_read_with_ocr(
    client: TestClient, ad_pdf: bytes, fake_ocr: FakeOcr
) -> None:
    doc = upload(client, "stub.pdf", _scan_with_text_stub(ad_pdf), doc_type="price_band_ad")
    page = client.get(f"/api/documents/{doc['id']}/pages/1").json()
    assert page["kind"] == "scanned"
    assert page["ocr_status"] == "completed"
    assert fake_ocr.calls == 1
    # The page text is the OCR result only; the stub's text layer is not mixed in.
    assert "FINANCIAL EXPRESS" not in page["text"]
    assert "PRICE BAND" in page["text"]


def test_scan_with_a_text_stub_and_no_ocr_has_no_text_rather_than_the_stub(
    client_without_ocr: TestClient, ad_pdf: bytes
) -> None:
    client = client_without_ocr
    doc = upload(client, "stub.pdf", _scan_with_text_stub(ad_pdf), doc_type="price_band_ad")
    page = client.get(f"/api/documents/{doc['id']}/pages/1").json()
    assert page["kind"] == "scanned"
    assert page["ocr_status"] == "unavailable"
    assert page["text"] == ""


def test_guessed_type_is_rechecked_after_reading_but_a_chosen_type_is_not(
    client: TestClient, rhp_pdf: bytes, fake_ocr: FakeOcr
) -> None:
    import pymupdf

    def scan_with_footer(marker: str) -> bytes:
        with pymupdf.open() as doc:
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 100), "Scanned clause text", fontsize=12)
            pix = page.get_pixmap(dpi=100)
            out = pymupdf.open()
            out.new_page(width=595, height=842).insert_image(
                pymupdf.Rect(0, 0, 595, 842), stream=pix.tobytes("png")
            )
            out.set_metadata({"keywords": marker})
            data: bytes = out.tobytes()
            return data

    class FooterOcr(FakeOcr):
        def recognize(self, image):  # type: ignore[no-untyped-def]
            from app.ingestion.ocr import OcrLine

            return [OcrLine("AU Bank Investment Policy", 0.99, (50.0, 50.0, 400.0, 90.0))]

    client.app.state.services.ocr_engine = FooterOcr()  # type: ignore[attr-defined]
    guessed = upload(client, "scan_a.pdf", scan_with_footer("a"))
    chosen = upload(client, "scan_b.pdf", scan_with_footer("b"), doc_type="other")
    after = {d["id"]: d for d in client.get("/api/documents").json()}
    assert after[guessed["id"]]["doc_type"] == "investment_policy"
    assert after[guessed["id"]]["classification_method"] == "heuristic"
    assert after[chosen["id"]]["doc_type"] == "other"  # a person's choice stands
    assert after[chosen["id"]]["classification_method"] == "manual"


def test_recheck_never_overturns_an_existing_guess(client: TestClient, fake_ocr: FakeOcr) -> None:
    """A scanned ad whose text mentions the red herring prospectus stays an ad."""
    import pymupdf

    from app.ingestion.ocr import OcrLine

    class ProspectusMentioningOcr(FakeOcr):
        def recognize(self, image):  # type: ignore[no-untyped-def]
            words = (
                "RED HERRING PROSPECTUS. BASIS FOR OFFER PRICE. RISK FACTORS. OBJECTS OF THE OFFER"
            )
            return [OcrLine(words, 0.99, (50.0, 50.0, 500.0, 90.0))]

    with pymupdf.open() as src:
        page = src.new_page(width=595, height=842)
        page.insert_text((72, 100), "x", fontsize=12)
        pix = page.get_pixmap(dpi=100)
        out = pymupdf.open()
        out.new_page(width=595, height=842).insert_image(
            pymupdf.Rect(0, 0, 595, 842), stream=pix.tobytes("png")
        )
        data = out.tobytes()
    client.app.state.services.ocr_engine = ProspectusMentioningOcr()  # type: ignore[attr-defined]
    doc = upload(client, "Price_Band_Ad_scan.pdf", data)
    assert doc["doc_type"] == "price_band_ad"  # from the file name, at upload
    after = client.get(f"/api/documents/{doc['id']}").json()
    assert after["doc_type"] == "price_band_ad"  # unchanged by the re-check
