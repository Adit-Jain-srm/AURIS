"""Document registry: upload, list, inspect pages, view originals and page images."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import DbSession, ServicesDep
from app.ingestion.classify import classify_document
from app.ingestion.files import (
    UnsupportedFormat,
    UploadTooLarge,
    detect_format,
    read_and_hash,
    safe_filename,
)
from app.ingestion.pdf import open_pdf
from app.models import (
    Confidentiality,
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    Evidence,
)
from app.schemas import DocumentDetail, DocumentRead, DuplicateDocument, PageDetail
from app.storage import ObjectNotFound, original_key, render_key

router = APIRouter(prefix="/api/documents", tags=["documents"])

_IMMUTABLE_CACHE = {"Cache-Control": "private, max-age=31536000, immutable"}


def _get_document(db: Session, document_id: uuid.UUID) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return document


def _get_page(db: Session, document_id: uuid.UUID, page_number: int) -> DocumentPage:
    page = db.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == document_id, DocumentPage.page_number == page_number
        )
    )
    if page is None:
        raise HTTPException(status_code=404, detail="page not found (is extraction finished?)")
    return page


@router.post(
    "",
    status_code=201,
    response_model=DocumentRead,
    responses={
        409: {"model": DuplicateDocument, "description": "same file (SHA-256) already registered"},
        413: {"description": "file too large"},
        415: {"description": "unsupported or mismatched file format"},
    },
)
def upload_document(
    background: BackgroundTasks,
    services: ServicesDep,
    db: DbSession,
    file: Annotated[UploadFile, File(description="Source document")],
    doc_type: Annotated[DocumentType | None, Form()] = None,
    version_label: Annotated[str | None, Form(max_length=64)] = None,
    document_date: Annotated[date | None, Form()] = None,
    owner: Annotated[str | None, Form(max_length=128)] = None,
    confidentiality: Annotated[Confidentiality, Form()] = Confidentiality.CONFIDENTIAL,
    is_synthetic: Annotated[bool, Form()] = False,
) -> Document:
    from app.ingestion.pipeline import pdf_overview, run_extraction

    settings = services.settings
    filename = safe_filename(file.filename or "unnamed")
    try:
        data, sha256 = read_and_hash(file.file, settings.max_upload_bytes)
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if not data:
        raise HTTPException(status_code=400, detail="file is empty")
    try:
        fmt = detect_format(filename, data)
    except UnsupportedFormat as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc

    existing = db.scalar(select(Document).where(Document.sha256 == sha256))
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=DuplicateDocument(
                message=f"this exact file is already registered as '{existing.filename}'",
                document_id=existing.id,
            ).model_dump(mode="json"),
        )

    pages, sample = pdf_overview(data) if fmt.extension == ".pdf" else (None, "")
    classification = classify_document(filename, sample, doc_type, page_count=pages)
    key = original_key(sha256, fmt.extension)
    services.store.put(key, data, fmt.content_type)

    document = Document(
        filename=filename,
        doc_type=classification.doc_type,
        classification_method=classification.method,
        classification_confidence=classification.confidence,
        classification_reason=classification.reason,
        content_type=fmt.content_type,
        size_bytes=len(data),
        sha256=sha256,
        version_label=version_label,
        document_date=document_date,
        owner=owner,
        confidentiality=confidentiality,
        is_synthetic=is_synthetic,
        storage_key=key,
        status=DocumentStatus.REGISTERED,
    )
    db.add(document)
    try:
        db.commit()
    except IntegrityError as exc:  # a concurrent upload of the same file won the race
        db.rollback()
        raise HTTPException(
            status_code=409, detail="this exact file is already registered"
        ) from exc

    background.add_task(
        run_extraction,
        services.session_factory,
        services.store,
        settings,
        services.ocr_engine,
        document.id,
    )
    return document


@router.get("", response_model=list[DocumentRead])
def list_documents(
    db: DbSession,
    doc_type: DocumentType | None = None,
    status: DocumentStatus | None = None,
) -> list[Document]:
    query = select(Document).order_by(Document.ingested_at.desc())
    if doc_type is not None:
        query = query.where(Document.doc_type == doc_type)
    if status is not None:
        query = query.where(Document.status == status)
    return list(db.scalars(query))


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: DbSession) -> Document:
    document = db.scalar(
        select(Document).where(Document.id == document_id).options(selectinload(Document.pages))
    )
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    return document


@router.post("/{document_id}/extract", status_code=202, response_model=DocumentRead)
def reextract_document(
    document_id: uuid.UUID, background: BackgroundTasks, services: ServicesDep, db: DbSession
) -> Document:
    document = _get_document(db, document_id)
    from app.ingestion.pipeline import run_extraction

    if document.status == DocumentStatus.EXTRACTING:
        raise HTTPException(status_code=409, detail="extraction already in progress")
    background.add_task(
        run_extraction,
        services.session_factory,
        services.store,
        services.settings,
        services.ocr_engine,
        document.id,
    )
    return document


@router.get("/{document_id}/file")
def download_original(document_id: uuid.UUID, services: ServicesDep, db: DbSession) -> Response:
    document = _get_document(db, document_id)
    try:
        data = services.store.get(document.storage_key)
    except ObjectNotFound as exc:
        raise HTTPException(status_code=410, detail="original file missing from storage") from exc
    safe_name = document.filename.encode("ascii", "replace").decode().replace('"', "'")
    return Response(
        content=data,
        media_type=document.content_type,
        headers={"Content-Disposition": f'inline; filename="{safe_name}"', **_IMMUTABLE_CACHE},
    )


@router.get("/{document_id}/pages/{page_number}", response_model=PageDetail)
def get_page(document_id: uuid.UUID, page_number: int, db: DbSession) -> PageDetail:
    page = _get_page(db, document_id, page_number)
    evidence = db.scalars(
        select(Evidence)
        .where(Evidence.document_id == document_id, Evidence.page_number == page_number)
        .order_by(Evidence.id)
    ).all()
    # Reading order: top to bottom, then left to right.
    ordered = sorted(evidence, key=lambda e: (round(e.bbox[1]), e.bbox[0]))
    return PageDetail.model_validate(
        {
            **{k: getattr(page, k) for k in PageDetail.model_fields if hasattr(page, k)},
            "evidence": ordered,
        }
    )


@router.get(
    "/{document_id}/pages/{page_number}/image",
    responses={200: {"content": {"image/png": {}}}},
    response_class=Response,
)
def page_image(
    document_id: uuid.UUID,
    page_number: int,
    services: ServicesDep,
    db: DbSession,
    dpi: Annotated[int, Query(ge=36, le=220)] = 110,
) -> Response:
    document = _get_document(db, document_id)
    if document.content_type != "application/pdf":
        raise HTTPException(status_code=415, detail="page images are available for PDFs only")
    key = render_key(document.sha256, page_number, dpi)
    store = services.store
    if store.exists(key):
        png = store.get(key)
    else:
        with open_pdf(store.get(document.storage_key)) as pdf:
            if not 1 <= page_number <= pdf.page_count:
                raise HTTPException(status_code=404, detail="page not found")
            if services.settings.evaluation_only:
                png = pdf[page_number - 1].get_pixmap(dpi=dpi, alpha=False).tobytes("png")
            else:
                from app.ingestion.imaging import encode_png, render_page_rgb

                png = encode_png(render_page_rgb(pdf[page_number - 1], dpi))
        store.put(key, png, "image/png")
    return Response(content=png, media_type="image/png", headers=_IMMUTABLE_CACHE)
