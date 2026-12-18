"""Evidence lookup and visual crops."""

from __future__ import annotations

import pymupdf
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.api.deps import DbSession, ServicesDep
from app.ingestion.pdf import open_pdf
from app.models import Document, Evidence
from app.schemas import EvidenceRead
from app.storage import crop_key

router = APIRouter(prefix="/api/evidence", tags=["evidence"])

CROP_DPI = 200


def _get_evidence(db: DbSession, evidence_id: str) -> Evidence:
    evidence = db.get(Evidence, evidence_id)
    if evidence is None:
        raise HTTPException(status_code=404, detail="evidence not found")
    return evidence


@router.get("/{evidence_id}", response_model=EvidenceRead)
def get_evidence(evidence_id: str, db: DbSession) -> Evidence:
    return _get_evidence(db, evidence_id)


@router.get(
    "/{evidence_id}/crop",
    responses={200: {"content": {"image/png": {}}}},
    response_class=Response,
)
def evidence_crop(evidence_id: str, services: ServicesDep, db: DbSession) -> Response:
    """The source region as an image. Rendered on first request, then stored."""
    evidence = _get_evidence(db, evidence_id)
    store = services.store
    if evidence.crop_key and store.exists(evidence.crop_key):
        png = store.get(evidence.crop_key)
    else:
        document = db.get(Document, evidence.document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="source document not found")
        if document.content_type != "application/pdf":
            raise HTTPException(
                status_code=415, detail="no image is available for this kind of document"
            )
        with open_pdf(store.get(document.storage_key)) as pdf:
            page = pdf[evidence.page_number - 1]
            if services.settings.evaluation_only:
                clip = pymupdf.Rect(evidence.bbox)
                clip += (-6, -6, 6, 6)
                png = page.get_pixmap(dpi=CROP_DPI, clip=clip).tobytes("png")
            else:
                from app.ingestion.imaging import crop_png, render_page_rgb

                bbox = (evidence.bbox[0], evidence.bbox[1], evidence.bbox[2], evidence.bbox[3])
                png = crop_png(render_page_rgb(page, CROP_DPI), bbox, CROP_DPI)
        key = crop_key(evidence.document_sha256, evidence.id)
        store.put(key, png, "image/png")
        evidence.crop_key = key
        db.commit()
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
