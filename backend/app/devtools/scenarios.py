"""Rebuild only from the seven version-controlled synthetic files, never a team database."""

from __future__ import annotations

import gzip
import tempfile
from decimal import Decimal
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Base
from app.devtools.mvp import PACKET
from app.devtools.packet import DOCUMENTS
from app.main import create_fixture_app as create_app
from app.models import (
    ExceptionKind,
    PolicyOutcome,
    ReviewException,
    Run,
    Severity,
    ValidationStatus,
)
from app.review import signoff
from app.review.corrections import determine_policy
from app.review.facts import active_fields
from app.review.lineage import RULES
from app.review.propagation import propagate_change

MAKER = "Meera Shah (sample analyst)"


def build(role: str, folder: Path) -> None:
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        db = tmp / "workspace.db"
        settings = Settings(
            env="test",
            database_url=f"sqlite:///{db}",
            local_storage_dir=tmp / "files",
            ocr_engine="rapidocr",
            ocr_dpi=200,
            review_interrupts=False,
            _env_file=None,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            services = app.state.services
            Base.metadata.create_all(services.engine)
            ids = []
            for doc in DOCUMENTS:
                raw = (PACKET / "documents" / doc.filename).read_bytes()
                if raw != doc.build():
                    raise ValueError(f"Unexpected input: {doc.filename}")
                response = client.post(
                    "/api/documents",
                    files={"file": (doc.filename, raw, doc.content_type)},
                    data={"doc_type": doc.doc_type, "is_synthetic": "true"},
                )
                ids.append(response.raise_for_status().json()["id"])
            client.post("/api/runs", json={"document_ids": ids}).raise_for_status()
            with services.session_factory() as session:
                run = session.scalars(select(Run)).one()
                if run.status.value != "completed":
                    raise ValueError(run.status)
                if role == "analyst":
                    # A deliberately mistranscribed canonical value. The original candidate
                    # and cited letter retain the actual 105 so a judge can verify and fix it.
                    row = next(
                        f
                        for f in active_fields(session, run.id)
                        if f.field_key == "anchor.allocation_price"
                    )
                    if row.value_decimal != Decimal("105") or not row.evidence_id:
                        raise ValueError("Anchor source changed")
                    row.raw_value = row.value_decimal_exact = row.original_value_exact = "150"
                    row.value_decimal = row.original_value = Decimal("150")
                    row.validation_status = ValidationStatus.NEEDS_REVIEW
                    row.details = {
                        "exercise": "Deliberate transcription error in synthetic appraisal"
                    }
                    session.add(
                        ReviewException(
                            run_id=run.id,
                            kind=ExceptionKind.VALIDATION_FAILURE,
                            severity=Severity.BLOCKING,
                            field_key=row.field_key,
                            evidence_ids=[row.evidence_id],
                            title="Check the anchor allocation price",
                            detail="The exercise records ₹150. "
                            "Verify the price against the cited anchor letter and "
                            "correct the transcription.",
                        )
                    )
                    session.flush()
                    propagate_change(
                        session,
                        run.id,
                        [row.field_key],
                        trigger_event_id=None,
                        reason="Synthetic transcription exercise",
                    )
                for rule in RULES:
                    if role == "analyst" and rule == "R01":
                        continue
                    determine_policy(
                        session,
                        run,
                        rule,
                        PolicyOutcome.CONDITIONAL,
                        MAKER,
                        "Synthetic case. Keep this condition open for "
                        "independent verification before any investment decision.",
                    )
                if role == "reviewer":
                    signoff.submit(
                        session,
                        run,
                        MAKER,
                        "Reviewed the allocation letter and submitted the draft "
                        "with all policy conditions disclosed.",
                    )
                print(role, run.id, signoff.blockers(session, run), flush=True)
                session.commit()
        folder.mkdir(exist_ok=True, parents=True)
        with ZipFile(folder / "documents.zip", "w", ZIP_DEFLATED) as originals:
            for doc in DOCUMENTS:
                originals.writestr(doc.filename, doc.build())
        (folder / f"{role}.sqlite.gz").write_bytes(gzip.compress(db.read_bytes(), mtime=0))


if __name__ == "__main__":
    for role in ("analyst", "reviewer"):
        build(role, Path(__file__).resolve().parents[1] / "scenarios")
