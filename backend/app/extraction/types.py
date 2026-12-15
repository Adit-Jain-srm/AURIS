"""The shape of an extracted fact before it is stored."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.extraction.pages import EvidenceRef
from app.extraction.periods import Period
from app.extraction.units import Unit, normalize
from app.models import DocumentType, ValidationStatus

Value = Decimal | str | date | datetime | None


@dataclass
class Candidate:
    """One reading of one fact from one place in one document.

    Competing readings of the same fact (the price band in the advertisement and on the NSE
    sheet) are separate candidates; choosing between them is reconciliation's job, never an
    extractor's. `value` is exactly what was printed, in `unit`; `normalized()` converts money to
    INR crore for comparison and storage.
    """

    field_key: str
    value: Value
    unit: Unit
    raw: str
    evidence: EvidenceRef
    extractor: str
    source_type: DocumentType
    period: Period | None = None
    basis: str | None = None  # e.g. "consolidated_restated"
    entity: str | None = None  # who it is about, when not the issuer (a peer, an investor)
    decimals: int | None = None  # digits after the point as printed
    status: ValidationStatus = ValidationStatus.VALID
    details: dict[str, Any] = field(default_factory=dict)
    document_ref: str = ""  # which document (set by the pipeline after extraction)

    @property
    def confidence(self) -> float | None:
        return self.evidence.confidence

    def normalized(self) -> tuple[Value, Unit]:
        if isinstance(self.value, Decimal):
            return normalize(self.value, self.unit)
        return self.value, self.unit

    @property
    def is_placeholder(self) -> bool:
        return self.status == ValidationStatus.PLACEHOLDER
