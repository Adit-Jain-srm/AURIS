"""Pure contracts for calculation inputs, lineage, and results.

The contracts deliberately do not perform financial arithmetic. They adapt canonical
``ExtractedField`` rows to a calculation boundary while retaining the source metadata
needed to explain every future result.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from app.extraction.periods import Period, as_at, fiscal_year
from app.extraction.units import Unit
from app.models import ExtractedField, FieldRole, ValidationStatus

ENGINE_VERSION = "calculation-foundation-0.1.0"


class CalculationStatus(StrEnum):
    """Status of a calculation contract before policy evaluation exists."""

    COMPUTED = "computed"
    BLOCKED = "blocked"
    CONDITIONAL = "conditional"
    MANUAL_REVIEW = "manual_review"


class BlockingReason(StrEnum):
    """Stable machine-readable reasons why a calculation cannot be trusted."""

    MISSING_INPUT = "missing_input"
    INVALID_FACT = "invalid_fact"
    MISSING_EVIDENCE = "missing_evidence"
    UNIT_INCOMPATIBLE = "unit_incompatible"
    PERIOD_INCOMPATIBLE = "period_incompatible"
    ACCOUNTING_BASIS_MISMATCH = "accounting_basis_mismatch"
    ENTITY_MISMATCH = "entity_mismatch"
    ZERO_DENOMINATOR = "zero_denominator"
    NEGATIVE_DENOMINATOR = "negative_denominator"


@dataclass(frozen=True)
class CalculationInput:
    """A calculation-ready view of one canonical extracted field."""

    field_id: uuid.UUID
    field_key: str
    value: Decimal | None
    unit: Unit | None
    period: Period | None
    accounting_basis: str | None
    entity: str | None
    evidence_id: str | None
    role: FieldRole
    validation_status: ValidationStatus
    document_id: uuid.UUID | None = None
    period_label: str | None = None
    period_valid: bool = True

    def __post_init__(self) -> None:
        if self.value is not None and not isinstance(self.value, Decimal):
            raise TypeError("calculation values must be Decimal or None")

    @classmethod
    def from_extracted_field(cls, field: ExtractedField) -> CalculationInput:
        """Adapt one persisted canonical field without changing its value or metadata."""
        unit: Unit | None
        try:
            unit = Unit(field.normalized_unit) if field.normalized_unit is not None else None
        except ValueError:
            unit = None

        period, period_valid = _period_from_field(
            field.period, field.period_end, field.period_months
        )
        return cls(
            field_id=field.id,
            field_key=field.field_key,
            value=field.value_decimal,
            unit=unit,
            period=period,
            accounting_basis=field.accounting_basis,
            entity=field.entity,
            evidence_id=field.evidence_id,
            role=field.role,
            validation_status=field.validation_status,
            document_id=field.document_id,
            period_label=field.period,
            period_valid=period_valid,
        )


def _period_from_field(
    label: str | None, end: date | None, months: int | None
) -> tuple[Period | None, bool]:
    if label is None and end is None and months is None:
        return None, True
    if label is None or end is None:
        return None, False

    fy_match = re.fullmatch(r"FY(\d{4})", label)
    if fy_match is not None and months == 12:
        period = fiscal_year(int(fy_match.group(1)))
        return (period, True) if period.end == end else (None, False)

    stub_match = re.fullmatch(r"([1-9]|1[0-2])M_to_(\d{4}-\d{2}-\d{2})", label)
    if stub_match is not None and months == int(stub_match.group(1)):
        try:
            parsed_end = date.fromisoformat(stub_match.group(2))
        except ValueError:
            return None, False
        if parsed_end == end:
            return Period("STUB", end, months), True
        return None, False

    as_at_match = re.fullmatch(r"AS_AT_(\d{4}-\d{2}-\d{2})", label)
    if as_at_match is not None and months is None:
        try:
            parsed_end = date.fromisoformat(as_at_match.group(1))
        except ValueError:
            return None, False
        if parsed_end == end:
            return as_at(end), True

    return None, False


@dataclass(frozen=True)
class InputRequirement:
    """Validation requirements for one field key used by a future formula."""

    field_key: str
    unit: Unit | frozenset[Unit] | None = None
    mandatory: bool = True
    require_period: bool = False


@dataclass(frozen=True)
class CalculationLineage:
    """Structured lineage retained on a calculation result."""

    field_id: uuid.UUID
    field_key: str
    value: Decimal | None
    unit: Unit | None
    period: Period | None
    accounting_basis: str | None
    entity: str | None
    evidence_id: str | None
    role: FieldRole
    validation_status: ValidationStatus
    document_id: uuid.UUID | None = None
    period_label: str | None = None
    period_valid: bool = True

    @classmethod
    def from_input(cls, item: CalculationInput) -> CalculationLineage:
        return cls(
            field_id=item.field_id,
            field_key=item.field_key,
            value=item.value,
            unit=item.unit,
            period=item.period,
            accounting_basis=item.accounting_basis,
            entity=item.entity,
            evidence_id=item.evidence_id,
            role=item.role,
            validation_status=item.validation_status,
            document_id=item.document_id,
            period_label=item.period_label,
            period_valid=item.period_valid,
        )


@dataclass(frozen=True)
class CalculationResult:
    """A non-persisted result contract ready for the existing ``Metric`` model."""

    metric_key: str
    value: Decimal | None
    unit: Unit | None
    formula_id: str
    formula_version: str
    engine_version: str
    status: CalculationStatus
    inputs: tuple[CalculationLineage, ...]
    blocking_reasons: tuple[BlockingReason, ...] = ()

    def __post_init__(self) -> None:
        if self.status == CalculationStatus.COMPUTED and (
            not isinstance(self.value, Decimal) or not self.value.is_finite()
        ):
            raise ValueError("computed results must contain a finite Decimal value")
        if self.value is not None and not isinstance(self.value, Decimal):
            raise TypeError("calculation results must be Decimal or None")
        if self.status == CalculationStatus.COMPUTED and self.blocking_reasons:
            raise ValueError("computed results cannot contain blocking reasons")
        if self.status == CalculationStatus.BLOCKED and self.value is not None:
            raise ValueError("blocked results cannot contain a value")
