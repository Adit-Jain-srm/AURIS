"""Versioned, exact serialization and idempotent persistence for calculation results."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, DecimalException, localcontext
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.calculations.contracts import CalculationResult, CalculationStatus
from app.models import Metric, MetricStatus

FRESHNESS_FRESH = "fresh"
FRESHNESS_STALE = "stale"
RESULT_SCHEMA_VERSION = 1
_NUMERIC_SCALE = 10
_NUMERIC_INTEGER_DIGITS = 28


def serialize_result(result: CalculationResult) -> dict[str, Any]:
    """Return JSON-safe, versioned data; every Decimal is represented by its exact string."""
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "metric_key": result.metric_key,
        "value": _decimal(result.value),
        "unit": result.unit.value if result.unit else None,
        "formula_id": result.formula_id,
        "formula_version": result.formula_version,
        "engine_version": result.engine_version,
        "calculation_status": result.status.value,
        "warnings": [warning.value for warning in result.warnings],
        "blocking_reasons": [reason.value for reason in result.blocking_reasons],
        "validation_issues": [_issue_payload(issue) for issue in result.validation_issues],
        "inputs": [_lineage_payload(item) for item in result.inputs],
    }


def input_snapshot_hash(result: CalculationResult) -> str:
    """Hash formula/version and ordered source snapshot, excluding regenerated row UUIDs."""
    payload = serialize_result(result)
    identity_inputs = []
    for item in payload["inputs"]:
        stable = dict(item)
        stable.pop("field_id", None)
        identity_inputs.append(stable)
    identity = {
        "metric_key": result.metric_key,
        "formula_id": result.formula_id,
        "formula_version": result.formula_version,
        "engine_version": result.engine_version,
        "calculation_status": result.status.value,
        "value": _decimal(result.value),
        "warnings": [warning.value for warning in result.warnings],
        "blocking_reasons": [reason.value for reason in result.blocking_reasons],
        "validation_issues": payload["validation_issues"],
        "inputs": identity_inputs,
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def numeric_compatibility_projection(value: Decimal | None) -> Decimal | None:
    """Return an exact Numeric(38,10) projection, or None when it would round/truncate."""
    if value is None or not value.is_finite():
        return None
    parts = value.as_tuple()
    digits = list(parts.digits)
    exponent = int(parts.exponent)  # Finite Decimals always have integer exponents.
    while digits and digits[-1] == 0:
        digits.pop()
        exponent += 1
    adjusted = len(digits) + exponent - 1 if digits else 0
    integer_digits = max(adjusted + 1, 0) if digits else 1
    fractional_digits = max(-exponent, 0)
    if integer_digits > _NUMERIC_INTEGER_DIGITS or fractional_digits > _NUMERIC_SCALE:
        return None
    if integer_digits + fractional_digits > 38:
        return None
    try:
        with localcontext() as context:
            context.prec = 50
            projection = value.quantize(Decimal("1E-10"))
    except DecimalException:
        return None
    return projection if projection == value else None


def persist_result(session: Session, run_id: Any, result: CalculationResult) -> Metric:
    """Insert one immutable snapshot revision; identical snapshots are idempotent.

    The caller owns the outer transaction. Unique constraints arbitrate concurrent inserts;
    a savepoint allows a loser to read the winner without rolling back unrelated work.
    """
    snapshot = input_snapshot_hash(result)
    existing = session.scalar(
        select(Metric).where(
            Metric.run_id == run_id,
            Metric.metric_key == result.metric_key,
            Metric.snapshot_hash == snapshot,
        )
    )
    if existing is not None:
        existing.freshness_status = FRESHNESS_FRESH
        if existing.status == MetricStatus.STALE:
            existing.status = _legacy_status(result.status)
        session.execute(
            update(Metric)
            .where(
                Metric.run_id == run_id,
                Metric.metric_key == result.metric_key,
                Metric.snapshot_hash.is_not(None),
                Metric.snapshot_hash != snapshot,
            )
            .values(freshness_status=FRESHNESS_STALE, status=MetricStatus.STALE)
        )
        return existing

    payload = serialize_result(result)
    compatibility = numeric_compatibility_projection(result.value)
    blocked_reason = ",".join(reason.value for reason in result.blocking_reasons) or None
    for _attempt in range(5):
        revision = (
            int(
                session.scalar(
                    select(func.max(Metric.revision)).where(
                        Metric.run_id == run_id, Metric.metric_key == result.metric_key
                    )
                )
                or 0
            )
            + 1
        )
        row = Metric(
            run_id=run_id,
            metric_key=result.metric_key,
            value=compatibility,
            exact_value=_decimal(result.value),
            unit=result.unit.value if result.unit else None,
            formula=result.formula_id,
            formula_id=result.formula_id,
            formula_version=result.formula_version,
            inputs=payload["inputs"],
            status=_legacy_status(result.status),
            calculation_status=result.status.value,
            freshness_status=FRESHNESS_FRESH,
            blocked_reason=blocked_reason,
            engine_version=result.engine_version,
            snapshot_hash=snapshot,
            revision=revision,
            result_payload=payload,
        )
        try:
            with session.begin_nested():
                session.add(row)
                session.flush()
            session.execute(
                update(Metric)
                .where(
                    Metric.run_id == run_id,
                    Metric.metric_key == result.metric_key,
                    Metric.snapshot_hash.is_not(None),
                    Metric.snapshot_hash != snapshot,
                )
                .values(freshness_status=FRESHNESS_STALE, status=MetricStatus.STALE)
            )
            return row
        except IntegrityError:
            session.expire_all()
            existing = session.scalar(
                select(Metric).where(
                    Metric.run_id == run_id,
                    Metric.metric_key == result.metric_key,
                    Metric.snapshot_hash == snapshot,
                )
            )
            if existing is not None:
                return existing
    raise RuntimeError("could not allocate a unique calculation result revision")


def _legacy_status(status: CalculationStatus) -> MetricStatus:
    # Legacy enum has no CONDITIONAL/MANUAL_REVIEW. Project them conservatively as BLOCKED;
    # the lossless calculation_status column remains authoritative.
    return MetricStatus.COMPUTED if status == CalculationStatus.COMPUTED else MetricStatus.BLOCKED


def _decimal(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _period_payload(period: Any) -> dict[str, Any] | None:
    if period is None:
        return None
    return {
        "kind": period.kind,
        "start": period.start.isoformat() if period.start else None,
        "end": period.end.isoformat(),
        "months": period.months,
    }


def _lineage_payload(item: Any) -> dict[str, Any]:
    return {
        "field_id": str(item.field_id),
        "field_key": item.field_key,
        "normalized_value": _decimal(item.value),
        "normalized_unit": item.unit.value if item.unit else None,
        "original_value": _decimal(item.original_value),
        "original_unit": item.original_unit,
        "period": _period_payload(item.period),
        "period_label": item.period_label,
        "period_valid": item.period_valid,
        "accounting_basis": item.accounting_basis,
        "entity": item.entity,
        "evidence_id": item.evidence_id,
        "document_id": str(item.document_id) if item.document_id else None,
        "input_role": item.role.value,
        "validation_status": item.validation_status.value,
    }


def _issue_payload(issue: Any) -> dict[str, Any]:
    expected_unit = issue.expected_unit
    return {
        "reason": issue.reason.value,
        "field_key": issue.field_key,
        "expected_value": _decimal_or_string(issue.expected_value),
        "expected_unit": (
            sorted(unit.value for unit in expected_unit)
            if isinstance(expected_unit, frozenset)
            else expected_unit.value
            if expected_unit
            else None
        ),
        "expected_period": _period_payload(issue.expected_period)
        if hasattr(issue.expected_period, "kind")
        else issue.expected_period,
        "actual_value": _decimal_or_string(issue.actual_value),
        "actual_unit": issue.actual_unit.value if issue.actual_unit else None,
        "actual_period": _period_payload(issue.actual_period)
        if hasattr(issue.actual_period, "kind")
        else issue.actual_period,
        "detail": issue.detail,
    }


def _decimal_or_string(value: Any) -> Any:
    return str(value) if isinstance(value, Decimal) else value
