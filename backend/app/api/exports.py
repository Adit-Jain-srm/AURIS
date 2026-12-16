"""Draft exports of a completed run: IPO Working (XLSX) and IC Note (DOCX)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import DbSession
from app.exports.data import ExportData, load_export
from app.exports.ic_note import build_ic_note
from app.exports.workbook import build_workbook
from app.models import RunStatus

router = APIRouter(prefix="/api/runs", tags=["exports"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _completed(db: DbSession, run_id: uuid.UUID) -> ExportData:
    data = load_export(db, run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="run not found")
    if data.run.status != RunStatus.COMPLETED:
        raise HTTPException(
            status_code=409, detail=f"run is {data.run.status.value}; only a completed run exports"
        )
    return data


def _file(content: bytes, media_type: str, name: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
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
