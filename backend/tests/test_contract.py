"""The worker contract: typed, catalogue-checked, exact round trips (synthetic values)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.extraction.contract import CandidateRecord, WorkerOutput, json_schemas
from app.extraction.units import Unit
from app.models import DocumentType, ValidationStatus
from tests.factory import ANCHOR, FY26, RHP, num, stamp, text, when

D = Decimal


@pytest.mark.parametrize(
    "candidate",
    [
        num("fin.revenue_from_operations", "1234.5678", Unit.INR_MILLION, period=FY26),
        num("issue.price_band_low", "100.00", Unit.INR_PER_SHARE),
        num("anchor.investor_shares", "100", Unit.SHARES, ANCHOR, entity="Fund A"),
        num("issue.price_band_high", "0", Unit.INR_PER_SHARE, status=ValidationStatus.PLACEHOLDER),
        text("issuer.name", "Example Optics Limited"),
        when("issue.date_open", date(2026, 10, 13)),
        stamp(datetime(2026, 10, 16, 14, 15), DocumentType.RATING_RATIONALE, "rating.pdf"),
    ],
)
def test_a_candidate_survives_the_round_trip_exactly(candidate) -> None:  # type: ignore[no-untyped-def]
    record = CandidateRecord.of(candidate)
    # Through JSON, as the checkpointer stores it.
    again = CandidateRecord.model_validate_json(record.model_dump_json()).to_candidate()
    assert again == candidate
    if isinstance(candidate.value, Decimal):
        assert str(again.value) == str(candidate.value)  # digits kept, never a float


def _record(**changes: object) -> dict[str, object]:
    base = CandidateRecord.of(
        num("fin.revenue_from_operations", "1234.56", Unit.INR_MILLION, period=FY26)
    ).model_dump(mode="json")
    base.update(changes)
    return base


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"field_key": "fin.made_up"}, "unknown field key"),
        ({"unit": "percent"}, "is money"),
        ({"period": None}, "needs a period"),
        ({"period": {"kind": "AS_AT", "end": "2026-03-31", "months": None}}, "is a flow"),
        ({"value_kind": "text"}, "holds a decimal"),
        ({"value": "NaN"}, "cannot read"),
        ({"value": "12,34"}, "cannot read"),
        ({"source_type": "anchor_letter"}, "not a source"),
        (
            {
                "evidence": {
                    "page": 1,
                    "bbox": [10, 10, 5, 20],
                    "text": "x",
                    "method": "native_text",
                }
            },
            "bounding box",
        ),
        (
            {"evidence": {"page": 0, "bbox": [1, 1, 2, 2], "text": "x", "method": "native_text"}},
            "greater than or equal",
        ),
        ({"value": None, "value_kind": "none"}, "placeholder or need review"),
        ({"period": {"kind": "FY", "end": "2026-03-31", "months": 3}}, "twelve months"),
        ({"surprise": 1}, "Extra inputs"),
    ],
)
def test_malformed_readings_are_rejected(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        CandidateRecord.model_validate(_record(**changes))


def test_entity_scoped_fields_must_name_their_entity() -> None:
    record = CandidateRecord.of(
        num("anchor.investor_shares", "100", Unit.SHARES, ANCHOR, entity="Fund A")
    ).model_dump(mode="json")
    record["entity"] = None
    with pytest.raises(ValidationError, match="entity"):
        CandidateRecord.model_validate(record)


def test_worker_output_schema_is_published() -> None:
    schemas = json_schemas()
    worker = schemas["worker_output"]
    assert worker["title"] == "WorkerOutput"
    assert {"worker", "document_id", "status", "candidates"} <= set(worker["properties"])
    candidate = schemas["candidate"]
    assert "evidence" in candidate["required"] and "field_key" in candidate["required"]


def test_worker_output_refuses_an_unknown_status() -> None:
    with pytest.raises(ValidationError):
        WorkerOutput(
            worker="rhp",
            document_id="x",
            filename="x.pdf",
            doc_type=RHP,
            status="maybe",  # type: ignore[arg-type]
        )


def test_the_contract_schema_is_served(client) -> None:  # type: ignore[no-untyped-def]
    body = client.get("/api/catalog/schema").json()
    assert body["worker_output"]["properties"]["schema_version"]["const"] == "auris.worker-output/1"
