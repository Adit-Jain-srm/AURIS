"""Draft reports and audit downloads for completed runs."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import DbSession
from app.exports.audit import build_audit
from app.exports.data import ExportData, load_export
from app.exports.ic_note import build_ic_note
from app.exports.workbook import build_review_report, build_workbook
from app.models import RunStatus

router = APIRouter(prefix="/api/runs", tags=["exports"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _completed(db: DbSession, run_id: uuid.UUID) -> ExportData:
    # A reviewer or a calculation job may write while the export reads its related tables.
    # Keep all selects in the same snapshot, then release it before building the files.
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    elif dialect == "sqlite":
        # Python's legacy sqlite3 transaction mode doesn't begin a transaction on SELECT.
        db.connection().exec_driver_sql("BEGIN")
    data = load_export(db, run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="run not found")
    if data.run.status != RunStatus.COMPLETED:
        raise HTTPException(
            status_code=409, detail=f"run is {data.run.status.value}; only a completed run exports"
        )
    db.expunge_all()
    db.rollback()
    return data


def _file(content: bytes, media_type: str, name: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


def _name(data: ExportData, kind: str, extension: str) -> str:
    tag = "SYNTHETIC_DRAFT" if data.synthetic else "DRAFT"
    return f"AURIS_{kind}_{tag}_{str(data.run.id)[:8]}.{extension}"


@router.get("/{run_id}/exports/ipo-working.xlsx")
def ipo_working(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_workbook(data), XLSX, _name(data, "IPO_Working", "xlsx"))


@router.get("/{run_id}/exports/ic-note.docx")
def ic_note(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_ic_note(data), DOCX, _name(data, "IC_Note", "docx"))


@router.get("/{run_id}/exports/exceptions-compliance.xlsx")
def review_report(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_review_report(data), XLSX, _name(data, "Exceptions_Compliance", "xlsx"))


@router.get("/{run_id}/exports/audit.zip")
def audit(run_id: uuid.UUID, db: DbSession) -> Response:
    data = _completed(db, run_id)
    return _file(build_audit(data), "application/zip", _name(data, "Audit", "zip"))
