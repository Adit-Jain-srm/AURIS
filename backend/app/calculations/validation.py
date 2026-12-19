"""Deterministic input validation for the calculation boundary."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from decimal import Decimal

from app.calculations.contracts import (
    ENGINE_VERSION,
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    CalculationWarning,
    InputRequirement,
)
from app.extraction.periods import Period
from app.extraction.units import Unit
from app.models import FieldRole, ValidationStatus


def _comparable(value: object) -> object:
    """NaN never equals itself; compare it by what it is, so duplicates are recognised."""
    if isinstance(value, Decimal) and value.is_nan():
        return ("Decimal-NaN", value.is_signed(), value.is_snan())
    return value


@dataclass(frozen=True, eq=False)
class ValidationIssue:
    """One field-level reason why calculation inputs cannot be trusted.

    Equality and hashing treat a NaN value as equal to NaN. Python 3.12's generated equality
    happened to do this (it compared fields as a tuple, which matches identical objects first);
    from Python 3.13 it compares field by field, so the same issue about a NaN input would be
    reported twice.
    """

    reason: BlockingReason
    field_key: str | None = None
    expected_value: Decimal | str | None = None
    expected_unit: Unit | frozenset[Unit] | None = None
    expected_period: Period | str | None = None
    actual_value: Decimal | str | None = None
    actual_unit: Unit | None = None
    actual_period: Period | str | None = None
    detail: str | None = None

    def _key(self) -> tuple[object, ...]:
        return tuple(_comparable(getattr(self, f.name)) for f in fields(self))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ValidationIssue):
            return NotImplemented
        return self._key() == other._key()

    def __hash__(self) -> int:
        return hash(self._key())


@dataclass(frozen=True)
class ValidationReport:
    """Stable validation output independent of input iteration order."""

    issues: tuple[ValidationIssue, ...]

    @property
    def reasons(self) -> tuple[BlockingReason, ...]:
        return tuple(
            sorted({issue.reason for issue in self.issues}, key=lambda reason: reason.value)
        )

    @property
    def valid(self) -> bool:
        return not self.reasons


def validate_inputs(
    inputs: Iterable[CalculationInput],
    requirements: Iterable[InputRequirement] = (),
    *,
    expected_period: Period | None = None,
    require_same_period: bool = False,
    require_same_period_length: bool = False,
    expected_accounting_basis: str | None = None,
    require_accounting_basis: bool = False,
    expected_entity: str | None = None,
    require_same_entity: bool = False,
    denominator_keys: Iterable[str] = (),
    reject_negative_denominators: bool = True,
) -> ValidationReport:
    """Validate canonical calculation inputs without substituting values."""
    ordered = tuple(sorted(inputs, key=_input_sort_key))
    required = tuple(sorted(requirements, key=lambda item: item.field_key))
    issues: list[ValidationIssue] = []

    def add_issue(
        reason: BlockingReason,
        item: CalculationInput | None = None,
        *,
        expected_value: Decimal | str | None = None,
        expected_unit: Unit | frozenset[Unit] | None = None,
        expected_period: Period | str | None = None,
        actual_value: Decimal | str | None = None,
        detail: str | None = None,
    ) -> None:
        issue = ValidationIssue(
            reason=reason,
            field_key=item.field_key if item is not None else None,
            expected_value=expected_value,
            expected_unit=expected_unit,
            expected_period=expected_period,
            actual_value=(
                actual_value
                if actual_value is not None
                else (item.value if item is not None else None)
            ),
            actual_unit=item.unit if item is not None else None,
            actual_period=(
                item.period
                if item is not None and item.period is not None
                else (item.period_label if item is not None else None)
            ),
            detail=detail,
        )
        if issue not in issues:
            issues.append(issue)

    by_key: dict[str, list[CalculationInput]] = {}
    for item in ordered:
        by_key.setdefault(item.field_key, []).append(item)
        if item.role != FieldRole.CANONICAL or item.validation_status != ValidationStatus.VALID:
            add_issue(BlockingReason.INVALID_FACT, item)
        if item.evidence_id is None or not item.evidence_id.strip():
            add_issue(BlockingReason.MISSING_EVIDENCE, item)
        if item.unit is None:
            add_issue(BlockingReason.UNIT_INCOMPATIBLE, item)
        if not item.period_valid:
            add_issue(
                BlockingReason.PERIOD_INCOMPATIBLE,
                item,
                detail="unsupported or inconsistent period metadata",
            )
        if item.value is not None and (
            not isinstance(item.value, Decimal) or not item.value.is_finite()
        ):
            add_issue(
                BlockingReason.INVALID_FACT,
                item,
                detail="calculation value must be a finite Decimal",
            )
        if item.original_value is not None and (
            not isinstance(item.original_value, Decimal) or not item.original_value.is_finite()
        ):
            add_issue(
                BlockingReason.INVALID_FACT,
                item,
                actual_value=item.original_value,
                detail="original calculation value must be a finite Decimal",
            )

    for requirement in required:
        matches = by_key.get(requirement.field_key, [])
        usable = [item for item in matches if item.value is not None]
        if requirement.mandatory and not usable:
            add_issue(
                BlockingReason.MISSING_INPUT,
                expected_value=requirement.field_key,
                expected_unit=requirement.unit,
                detail="mandatory calculation input is missing",
            )
            continue
        for item in usable:
            if requirement.unit is not None and not _unit_allowed(item.unit, requirement.unit):
                add_issue(
                    BlockingReason.UNIT_INCOMPATIBLE,
                    item,
                    expected_unit=requirement.unit,
                )
            if requirement.require_period and item.period is None:
                add_issue(
                    BlockingReason.PERIOD_INCOMPATIBLE,
                    item,
                    detail="required period is missing",
                )

    present = [
        item for item in ordered if isinstance(item.value, Decimal) and item.value.is_finite()
    ]
    periods = [item.period for item in present]
    if expected_period is not None and any(
        period is None or period.label != expected_period.label for period in periods
    ):
        for item in present:
            if item.period is None or item.period.label != expected_period.label:
                add_issue(
                    BlockingReason.PERIOD_INCOMPATIBLE,
                    item,
                    expected_period=expected_period,
                )
    if require_same_period and periods and not _same_period(periods):
        reference = next((period for period in periods if period is not None), None)
        for item in present:
            if reference is None or item.period is None or item.period.label != reference.label:
                add_issue(
                    BlockingReason.PERIOD_INCOMPATIBLE,
                    item,
                    expected_period=reference,
                )
    if require_same_period_length and periods and not _same_period_length(periods):
        reference = next((period for period in periods if period is not None), None)
        for item in present:
            if reference is None or item.period is None or item.period.months != reference.months:
                add_issue(
                    BlockingReason.PERIOD_INCOMPATIBLE,
                    item,
                    expected_period=reference,
                )

    bases = {item.accounting_basis for item in present}
    if require_accounting_basis and (None in bases or not bases):
        for item in present:
            if item.accounting_basis is None:
                add_issue(BlockingReason.ACCOUNTING_BASIS_MISMATCH, item)
    if expected_accounting_basis is not None and any(
        basis != expected_accounting_basis for basis in bases
    ):
        for item in present:
            if item.accounting_basis != expected_accounting_basis:
                add_issue(
                    BlockingReason.ACCOUNTING_BASIS_MISMATCH,
                    item,
                    expected_value=expected_accounting_basis,
                )
    if len({basis for basis in bases if basis is not None}) > 1:
        reference_basis = next(
            (item.accounting_basis for item in present if item.accounting_basis), None
        )
        for item in present:
            if item.accounting_basis is not None and item.accounting_basis != reference_basis:
                add_issue(
                    BlockingReason.ACCOUNTING_BASIS_MISMATCH,
                    item,
                    expected_value=reference_basis,
                )

    entities = {item.entity for item in present}
    if expected_entity is not None and any(entity != expected_entity for entity in entities):
        for item in present:
            if item.entity != expected_entity:
                add_issue(
                    BlockingReason.ENTITY_MISMATCH,
                    item,
                    expected_value=expected_entity,
                )
    if require_same_entity and len(entities) > 1:
        reference_entity = present[0].entity
        for item in present:
            if item.entity != reference_entity:
                add_issue(
                    BlockingReason.ENTITY_MISMATCH,
                    item,
                    expected_value=reference_entity,
                )

    denominators = set(denominator_keys)
    for item in present:
        if item.field_key not in denominators or item.value is None:
            continue
        if item.value == Decimal(0):
            add_issue(BlockingReason.ZERO_DENOMINATOR, item)
        elif reject_negative_denominators and item.value < Decimal(0):
            add_issue(BlockingReason.NEGATIVE_DENOMINATOR, item)

    return ValidationReport(tuple(sorted(issues, key=_issue_sort_key)))


def build_result(
    *,
    metric_key: str,
    unit: Unit | None,
    formula_id: str,
    formula_version: str,
    inputs: Iterable[CalculationInput],
    report: ValidationReport,
    value: Decimal | None = None,
    engine_version: str = ENGINE_VERSION,
    warnings: Iterable[CalculationWarning] = (),
) -> CalculationResult:
    """Build a safe result contract; invalid inputs can never yield a successful result."""
    lineage = tuple(
        CalculationLineage.from_input(item) for item in sorted(inputs, key=_input_sort_key)
    )
    if not report.valid:
        return CalculationResult(
            metric_key=metric_key,
            value=None,
            unit=unit,
            formula_id=formula_id,
            formula_version=formula_version,
            engine_version=engine_version,
            status=CalculationStatus.BLOCKED,
            inputs=lineage,
            blocking_reasons=report.reasons,
            warnings=tuple(warnings),
            validation_issues=report.issues,
        )
    return CalculationResult(
        metric_key=metric_key,
        value=value,
        unit=unit,
        formula_id=formula_id,
        formula_version=formula_version,
        engine_version=engine_version,
        status=CalculationStatus.COMPUTED,
        inputs=lineage,
        warnings=tuple(warnings),
        validation_issues=report.issues,
    )


def _input_sort_key(item: CalculationInput) -> tuple[str, str, str, str]:
    return (
        item.field_key,
        item.period.label if item.period else "",
        item.entity or "",
        str(item.field_id),
    )


def _issue_sort_key(issue: ValidationIssue) -> tuple[str, str, str, str]:
    return (
        issue.field_key or "",
        issue.reason.value,
        str(issue.actual_period or ""),
        str(issue.actual_value or ""),
    )


def _unit_allowed(actual: Unit | None, expected: Unit | frozenset[Unit]) -> bool:
    return actual in expected if isinstance(expected, frozenset) else actual == expected


def _same_period(periods: list[Period | None]) -> bool:
    labels = {period.label if period is not None else None for period in periods}
    return len(labels) == 1 and None not in labels


def _same_period_length(periods: list[Period | None]) -> bool:
    lengths = {period.months if period is not None else None for period in periods}
    return len(lengths) == 1 and None not in lengths
