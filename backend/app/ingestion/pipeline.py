"""Document extraction: every page becomes a DocumentPage plus citable Evidence."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

import pymupdf
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.extraction.slides import SlideContext
from app.ingestion import INGEST_VERSION
from app.ingestion.classify import classify_document
from app.ingestion.evidence import stable_evidence_id
from app.ingestion.files import FORMATS
from app.ingestion.imaging import (
    crop_png,
    detect_redactions,
    ocr_render_dpi,
    preprocess_for_ocr,
    px_to_pt,
    render_page_rgb,
    to_gray,
)
from app.ingestion.ocr import OcrEngine
from app.ingestion.pdf import (
    PageAnalysis,
    analyze_page,
    open_pdf,
    section_path_for_page,
    toc_sections,
)
from app.ingestion.printed_toc import printed_page_map, printed_toc_sections
from app.models import (
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    Evidence,
    ExtractionMethod,
    OcrStatus,
    PageKind,
    utcnow,
)
from app.storage import ObjectStore, crop_key

logger = logging.getLogger(__name__)


@dataclass
class ExtractionSummary:
    page_count: int = 0
    native_pages: int = 0
    scanned_pages: int = 0
    ocr_pages: int = 0
    evidence_created: int = 0


def _page_row(document: Document, analysis: PageAnalysis, section_path: list[str]) -> DocumentPage:
    return DocumentPage(
        document_id=document.id,
        page_number=analysis.page_number,
        page_label=analysis.page_label,
        width=analysis.width,
        height=analysis.height,
        kind=analysis.kind,
        char_count=analysis.char_count,
        image_coverage=analysis.image_coverage,
        text=analysis.text,
        section_path=section_path or None,
        ocr_status=OcrStatus.NOT_NEEDED,
    )


def _native_evidence(document: Document, analysis: PageAnalysis) -> list[Evidence]:
    return [
        Evidence(
            id=stable_evidence_id(
                document.sha256,
                analysis.page_number,
                block.bbox,
                ExtractionMethod.NATIVE_TEXT,
                block.text,
            ),
            document_id=document.id,
            document_sha256=document.sha256,
            page_number=analysis.page_number,
            bbox=list(block.bbox),
            text=block.text,
            method=ExtractionMethod.NATIVE_TEXT,
            confidence=None,
        )
        for block in analysis.blocks
    ]


def _scanned_page(
    page: pymupdf.Page,
    document: Document,
    row: DocumentPage,
    settings: Settings,
    store: ObjectStore,
    ocr_engine: OcrEngine | None,
) -> list[Evidence]:
    # Whatever text layer a scanned page has is a stub or junk. Start clean: the page text
    # becomes the OCR result, or stays empty if OCR is unavailable (never guessed).
    row.text = ""
    dpi = ocr_render_dpi(page, settings)
    rgb = render_page_rgb(page, dpi)
    redactions = detect_redactions(to_gray(rgb))
    row.redacted_regions = [list(px_to_pt(box, dpi)) for box in redactions] or None

    if ocr_engine is None:
        row.ocr_status = OcrStatus.UNAVAILABLE
        return []
    try:
        lines = ocr_engine.recognize(preprocess_for_ocr(rgb))
    except Exception:
        logger.exception("OCR failed on %s page %s", document.id, row.page_number)
        row.ocr_status = OcrStatus.FAILED
        row.ocr_engine = ocr_engine.name
        return []

    row.ocr_status = OcrStatus.COMPLETED
    row.ocr_engine = ocr_engine.name
    row.text = "\n".join(line.text for line in lines)
    evidence: list[Evidence] = []
    for line in lines:
        bbox = px_to_pt(line.bbox_px, dpi)
        evidence_id = stable_evidence_id(
            document.sha256, row.page_number, bbox, ExtractionMethod.OCR, line.text
        )
        key = crop_key(document.sha256, evidence_id)
        # Scanned evidence is the visual proof, so its crop is stored up front.
        if not store.exists(key):
            store.put(key, crop_png(rgb, bbox, dpi), "image/png")
        evidence.append(
            Evidence(
                id=evidence_id,
                document_id=document.id,
                document_sha256=document.sha256,
                page_number=row.page_number,
                bbox=list(bbox),
                text=line.text,
                method=ExtractionMethod.OCR,
                confidence=round(line.confidence, 4),
                crop_key=key,
            )
        )
    return evidence


def _extract_slides(
    session: Session, store: ObjectStore, document: Document, existing_ids: set[str]
) -> ExtractionSummary:
    """A PowerPoint deck: each slide is a page; each text row is evidence with its position."""
    deck = SlideContext.from_bytes(
        store.get(document.storage_key),
        filename=document.filename,
        document_sha256=document.sha256,
    )
    summary = ExtractionSummary(page_count=deck.page_count)
    for page in deck.slides:
        session.add(
            DocumentPage(
                document_id=document.id,
                page_number=page.number,
                page_label=None,
                width=page.width,
                height=page.height,
                kind=PageKind.NATIVE,
                char_count=sum(len(r.text) for r in page.rows),
                image_coverage=0.0,
                text=page.text,
                section_path=None,
                ocr_status=OcrStatus.NOT_NEEDED,
            )
        )
        summary.native_pages += 1
        for row in page.rows:
            evidence_id = stable_evidence_id(
                document.sha256, page.number, row.bbox, ExtractionMethod.NATIVE_TEXT, row.text
            )
            if evidence_id in existing_ids:
                continue
            existing_ids.add(evidence_id)
            session.add(
                Evidence(
                    id=evidence_id,
                    document_id=document.id,
                    document_sha256=document.sha256,
                    page_number=page.number,
                    bbox=list(row.bbox),
                    text=row.text,
                    method=ExtractionMethod.NATIVE_TEXT,
                    confidence=None,
                )
            )
            summary.evidence_created += 1
    document.page_count = summary.page_count
    document.toc = None
    document.status = DocumentStatus.EXTRACTED
    document.status_detail = f"{summary.page_count} slide(s) read; no slide images are available"
    document.extractor_version = INGEST_VERSION
    document.extracted_at = utcnow()
    return summary


def extract_document(
    session: Session,
    store: ObjectStore,
    settings: Settings,
    document: Document,
    ocr_engine: OcrEngine | None,
) -> ExtractionSummary:
    """Extract all pages of a registered PDF. Idempotent: safe to re-run."""
    summary = ExtractionSummary()
    existing_ids = set(
        session.scalars(select(Evidence.id).where(Evidence.document_id == document.id))
    )
    # Page rows are derived data and are rebuilt; evidence is immutable and kept.
    session.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))

    if document.content_type.endswith("presentationml.presentation"):
        return _extract_slides(session, store, document, existing_ids)

    with open_pdf(store.get(document.storage_key)) as pdf:
        # MuPDF opens damaged files as empty documents instead of raising, so check explicitly.
        if pdf.needs_pass:
            raise ValueError("the PDF is password-protected; upload an unprotected copy")
        if pdf.page_count == 0:
            raise ValueError("the PDF has no readable pages (the file may be corrupt)")
        sections = toc_sections(pdf)
        printed_labels: dict[int, str] = {}
        if not sections:
            # No bookmarks: read the chapters from the printed table of contents instead.
            sections = printed_toc_sections(pdf)
            if sections:
                printed_labels = {phys: str(num) for num, phys in printed_page_map(pdf).items()}
        sample_parts: list[str] = []
        for index, page in enumerate(pdf):
            analysis = analyze_page(page, index + 1, settings)
            row = _page_row(document, analysis, section_path_for_page(sections, index + 1))
            if not row.page_label:
                row.page_label = printed_labels.get(index + 1)
            if analysis.kind == PageKind.NATIVE:
                summary.native_pages += 1
                evidence = _native_evidence(document, analysis)
            elif analysis.kind == PageKind.SCANNED:
                summary.scanned_pages += 1
                evidence = _scanned_page(page, document, row, settings, store, ocr_engine)
                if row.ocr_status == OcrStatus.COMPLETED:
                    summary.ocr_pages += 1
            else:
                evidence = []
            if index < 3:
                sample_parts.append(row.text)
            session.add(row)
            for item in evidence:
                if item.id not in existing_ids:
                    existing_ids.add(item.id)
                    session.add(item)
                    summary.evidence_created += 1
        summary.page_count = pdf.page_count

    if document.classification_method == "heuristic" and document.doc_type == DocumentType.OTHER:
        # The upload-time guess found nothing (typical for scans, which have no text yet).
        # Now that every page has text (OCR text for scans), try once more. This only fills
        # in an unknown type: it never overturns an existing guess, and never a person's choice.
        better = classify_document(
            document.filename, "\n".join(sample_parts), page_count=summary.page_count
        )
        if better.doc_type != DocumentType.OTHER:
            document.doc_type = better.doc_type
            document.classification_confidence = better.confidence
            document.classification_reason = better.reason
    document.page_count = summary.page_count
    document.toc = sections or None
    document.status = DocumentStatus.EXTRACTED
    document.status_detail = (
        f"{summary.native_pages} native, {summary.scanned_pages} scanned "
        f"({summary.ocr_pages} OCR'd) pages"
    )
    document.extractor_version = INGEST_VERSION
    document.extracted_at = utcnow()
    return summary


def pdf_overview(data: bytes, pages: int = 3) -> tuple[int | None, str]:
    """Page count and the native text of the first pages, for classification."""
    try:
        with open_pdf(data) as pdf:
            sample = "\n".join(pdf[i].get_text("text") for i in range(min(pages, pdf.page_count)))
            return pdf.page_count, sample
    except Exception:  # unreadable PDFs are reported by extraction, not here
        return None, ""


def text_sample(data: bytes, pages: int = 3) -> str:
    """Native text of the first pages, for classification."""
    return pdf_overview(data, pages)[1]


def run_extraction(
    session_factory: sessionmaker[Session],
    store: ObjectStore,
    settings: Settings,
    ocr_engine: OcrEngine | None,
    document_id: uuid.UUID,
) -> None:
    """Background job: extract one document and record the outcome on it."""
    with session_factory() as session:
        document = session.get(Document, document_id)
        if document is None:
            logger.warning("document %s vanished before extraction", document_id)
            return
        fmt = FORMATS.get("." + document.storage_key.rsplit(".", 1)[-1])
        if fmt is None or not fmt.extractable:
            document.status = DocumentStatus.UNSUPPORTED
            document.status_detail = "registered; extraction for this format is not built yet"
            session.commit()
            return
        document.status = DocumentStatus.EXTRACTING
        document.status_detail = None
        session.commit()
        try:
            extract_document(session, store, settings, document, ocr_engine)
            session.commit()
        except Exception as exc:
            logger.exception("extraction failed for %s", document_id)
            session.rollback()
            document = session.get(Document, document_id)
            if document is not None:
                document.status = DocumentStatus.FAILED
                document.status_detail = f"{type(exc).__name__}: {exc}"[:2000]
                session.commit()
