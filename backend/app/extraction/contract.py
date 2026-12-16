"""The typed contract between extraction workers and the aggregator (Pydantic / JSON Schema).

Each extraction worker reads ONE document and returns a `WorkerOutput`. The aggregator only
accepts outputs that validate against this schema, so whatever produced them (a rule-based
extractor, or the Vision-LLM fallback) the facts it receives always have:

* a catalogued field key, a value of the kind the catalogue expects, and a compatible unit;
* the exact printed text, the page, a bounding box and the extraction method;
* a period whenever the field is a flow or a balance, and never one for a plain fact;
* a validation status (a fallback reading can never arrive as already "valid").

Values travel as text (`"1234.56"`, `"2026-10-13"`), never as floats, so the Decimal value the
aggregator rebuilds is exactly the one the worker read. The same models are published as JSON
Schema (`GET /api/catalog/schema`, and `Docs/contracts/schemas/`).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.extraction.base import Note
from app.extraction.catalog import get_spec
from app.extraction.pages import EvidenceRef
from app.extraction.periods import Period
from app.extraction.types import Candidate, Value
from app.extraction.units import MONEY_UNITS, Unit
from app.models import DocumentType, ExtractionMethod, ValidationStatus

WORKER_OUTPUT_SCHEMA: Final = "auris.worker-output/1"

ValueKind = Literal["decimal", "text", "date", "datetime", "none"]
WorkerStatus = Literal["extracted", "skipped", "error"]


def _plain(value: Any) -> Any:
    """Decimal, dates and sets as JSON-safe text/lists (for the free-form `details`)."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_plain(v) for v in value]
    return value


class EvidenceRecord(BaseModel):
    """Where on the source page a value was read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page: int = Field(ge=1, description="1-based physical page of the original PDF / slide")
    bbox: tuple[float, float, float, float] = Field(
        description="[x0, y0, x1, y1] in PDF points, origin top-left"
    )
    text: str = Field(description="The printed text the value was read from")
    method: ExtractionMethod
    confidence: float | None = Field(default=None, ge=0, le=1)
    existing_id: str | None = Field(default=None, description="Reuse this evidence record")

    @field_validator("bbox")
    @classmethod
    def _ordered(cls, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        if box[2] < box[0] or box[3] < box[1]:
            raise ValueError(f"bounding box {box} is not [x0, y0, x1, y1] with x1>=x0, y1>=y0")
        return box

    @classmethod
    def of(cls, ref: EvidenceRef) -> EvidenceRecord:
        return cls(
            page=ref.page,
            bbox=ref.bbox,
            text=ref.text,
            method=ref.method,
            confidence=ref.confidence,
            existing_id=ref.existing_id,
        )

    def to_ref(self) -> EvidenceRef:
        return EvidenceRef(
            self.page, self.bbox, self.text, self.method, self.confidence, self.existing_id
        )


class PeriodRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["FY", "STUB", "AS_AT"]
    end: date
    months: int | None = Field(default=None, ge=1, le=12)
    start: date | None = Field(default=None, description="First day, only when a source states it")

    @model_validator(mode="after")
    def _consistent(self) -> PeriodRecord:
        if self.kind == "AS_AT" and self.months is not None:
            raise ValueError("an 'as at' balance has no length")
        if self.kind != "AS_AT" and self.months is None:
            raise ValueError("a flow period needs its length in months")
        if self.kind == "FY" and self.months != 12:
            raise ValueError("a fiscal year is twelve months")
        self.to_period()  # end date, start date and length must agree with each other
        return self

    @property
    def label(self) -> str:
        return self.to_period().label

    @classmethod
    def of(cls, period: Period) -> PeriodRecord:
        return cls(kind=period.kind, end=period.end, months=period.months, start=period.start)

    def to_period(self) -> Period:
        return Period(self.kind, self.end, self.months, self.start)


def _value_kind(value: Value) -> ValueKind:
    if value is None:
        return "none"
    if isinstance(value, Decimal):
        return "decimal"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, date):
        return "date"
    return "text"


class CandidateRecord(BaseModel):
    """One reading of one fact, from one place in one document."""

    model_config = ConfigDict(extra="forbid")

    field_key: str = Field(description="A key from the field catalogue (GET /api/catalog/fields)")
    value_kind: ValueKind
    value: str | None = Field(
        description="Exact value as text: Decimal digits, ISO date/datetime, or the text itself"
    )
    unit: Unit = Field(description="The unit the value is printed in (money is not converted)")
    raw: str = Field(description="The value exactly as printed")
    evidence: EvidenceRecord
    extractor: str = Field(description="Extractor name and version")
    source_type: DocumentType
    period: PeriodRecord | None = None
    basis: str | None = Field(default=None, description="Accounting basis, e.g. consolidated")
    entity: str | None = Field(default=None, description="Peer / investor / shareholder")
    decimals: int | None = Field(default=None, ge=0, le=10)
    status: ValidationStatus = ValidationStatus.VALID
    details: dict[str, Any] = Field(default_factory=dict)
    document_ref: str = ""

    @model_validator(mode="after")
    def _matches_catalogue(self) -> CandidateRecord:
        try:
            spec = get_spec(self.field_key)
        except KeyError as exc:
            raise ValueError(str(exc)) from exc
        if (self.value is None) != (self.value_kind == "none"):
            raise ValueError("value and value_kind disagree about whether there is a value")
        if self.value is None:
            if self.status not in {ValidationStatus.PLACEHOLDER, ValidationStatus.NEEDS_REVIEW}:
                raise ValueError("a reading without a value must be a placeholder or need review")
        elif self.value_kind != spec.kind:
            raise ValueError(
                f"{self.field_key} holds a {spec.kind}, not a {self.value_kind} ({self.value!r})"
            )
        if spec.unit in MONEY_UNITS:
            if self.unit not in MONEY_UNITS:
                raise ValueError(f"{self.field_key} is money; {self.unit.value} is not")
        elif self.unit != spec.unit:
            raise ValueError(f"{self.field_key} is in {spec.unit.value}, not {self.unit.value}")
        if spec.periodic != "none" and self.period is None and self.value is not None:
            raise ValueError(f"{self.field_key} needs a period")
        if spec.periodic == "point" and self.period is not None and self.period.kind != "AS_AT":
            raise ValueError(f"{self.field_key} is a balance: its period must be 'as at'")
        if spec.periodic == "flow" and self.period is not None and self.period.kind == "AS_AT":
            raise ValueError(f"{self.field_key} is a flow: it needs a fiscal year or stub")
        if spec.entity_scoped and not self.entity:
            raise ValueError(f"{self.field_key} must say who it is about (entity)")
        if spec.priority_of(self.source_type) is None:
            raise ValueError(f"a {self.source_type.value} is not a source for {self.field_key}")
        self.typed_value()  # parses, or raises
        return self

    def typed_value(self) -> Value:
        if self.value is None:
            return None
        try:
            if self.value_kind == "decimal":
                number = Decimal(self.value)
                if not number.is_finite():
                    raise ValueError(f"not a finite number: {self.value!r}")
                return number
            if self.value_kind == "date":
                return date.fromisoformat(self.value)
            if self.value_kind == "datetime":
                return datetime.fromisoformat(self.value)
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(
                f"{self.field_key}: cannot read {self.value!r} as a {self.value_kind}"
            ) from exc
        return self.value

    @classmethod
    def of(cls, candidate: Candidate) -> CandidateRecord:
        value = candidate.value
        kind = _value_kind(value)
        text = (
            None
            if value is None
            else (value.isoformat() if isinstance(value, date) else str(value))
        )
        return cls(
            field_key=candidate.field_key,
            value_kind=kind,
            value=text,
            unit=candidate.unit,
            raw=candidate.raw,
            evidence=EvidenceRecord.of(candidate.evidence),
            extractor=candidate.extractor,
            source_type=candidate.source_type,
            period=PeriodRecord.of(candidate.period) if candidate.period else None,
            basis=candidate.basis,
            entity=candidate.entity,
            decimals=candidate.decimals,
            status=candidate.status,
            details=_plain(candidate.details),
            document_ref=candidate.document_ref,
        )

    def to_candidate(self) -> Candidate:
        return Candidate(
            field_key=self.field_key,
            value=self.typed_value(),
            unit=self.unit,
            raw=self.raw,
            evidence=self.evidence.to_ref(),
            extractor=self.extractor,
            source_type=self.source_type,
            period=self.period.to_period() if self.period else None,
            basis=self.basis,
            entity=self.entity,
            decimals=self.decimals,
            status=self.status,
            details=dict(self.details),
            document_ref=self.document_ref,
        )


class NoteRecord(BaseModel):
    """Something a worker looked for and did not (or could not) capture."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str
    field_key: str | None = None
    message: str
    page: int | None = None

    @classmethod
    def of(cls, note: Note) -> NoteRecord:
        return cls(kind=note.kind, field_key=note.field_key, message=note.message, page=note.page)


class FallbackRecord(BaseModel):
    """One request routed to the Vision-LLM fallback, and what became of it."""

    model_config = ConfigDict(extra="forbid")

    field_key: str
    page: int | None = None
    reason: str
    outcome: str  # "not_run: …" | "accepted" | "rejected: …"
    candidates: int = 0


class WorkerOutput(BaseModel):
    """Everything one extraction worker reports about one document."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["auris.worker-output/1"] = WORKER_OUTPUT_SCHEMA
    worker: str = Field(description="Worker family: rhp, offer_ads, market, anchor, …")
    document_id: str
    filename: str
    doc_type: DocumentType
    extractor: str | None = None
    status: WorkerStatus
    status_detail: str = ""
    candidates: list[CandidateRecord] = Field(default_factory=list)
    notes: list[NoteRecord] = Field(default_factory=list)
    fallback: list[FallbackRecord] = Field(default_factory=list)
    error: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)


def json_schemas() -> dict[str, Any]:
    """The published JSON Schemas of the worker contract."""
    return {
        "worker_output": WorkerOutput.model_json_schema(),
        "candidate": CandidateRecord.model_json_schema(),
    }
