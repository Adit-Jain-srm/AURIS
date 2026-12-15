"""Health and dashboard statistics."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select, text

from app import __version__
from app.api.deps import DbSession, ServicesDep
from app.models import Document, DocumentPage, Evidence, OcrStatus, PageKind, Run
from app.schemas import HealthRead, StatsRead

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthRead)
def health(services: ServicesDep, db: DbSession) -> HealthRead:
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception as exc:  # report, don't crash the health check
        database = f"error: {type(exc).__name__}"
    return HealthRead(
        status="ok" if database == "ok" else "degraded",
        version=__version__,
        database=database,
        storage=services.store.name,
        ocr_engine=services.ocr_engine.name if services.ocr_engine else None,
    )


@router.get("/stats", response_model=StatsRead)
def stats(db: DbSession) -> StatsRead:
    def count(model: Any, *conditions: Any) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0)

    by_status = {
        status.value: total
        for status, total in db.execute(
            select(Document.status, func.count()).group_by(Document.status)
        )
    }
    return StatsRead(
        documents=count(Document),
        documents_by_status=by_status,
        synthetic_documents=count(Document, Document.is_synthetic.is_(True)),
        pages=count(DocumentPage),
        scanned_pages=count(DocumentPage, DocumentPage.kind == PageKind.SCANNED),
        pages_needing_ocr_review=count(
            DocumentPage, DocumentPage.ocr_status.in_([OcrStatus.UNAVAILABLE, OcrStatus.FAILED])
        ),
        evidence=count(Evidence),
        runs=count(Run),
    )
