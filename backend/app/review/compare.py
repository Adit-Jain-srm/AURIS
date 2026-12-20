"""What changed: between two runs, or in one run since it was first read (reviewer changes).

Read-only. Facts are matched on (field, entity, period); a field with several values for one
match (risk factors, strengths) is compared as a set, so a reworded item shows as one gone and
one new. Calculations compare the latest fresh result of each metric.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.extraction.catalog import get_spec
from app.models import Document, ExtractedField, FieldRole, Metric, MetricStatus
from app.review.facts import active_fields

Key = tuple[str, str, str]


@dataclass(frozen=True)
class FactSide:
    value: str
    unit: str | None
    document_id: str | None
    filename: str | None
    page: int | None
    evidence_id: str | None


@dataclass(frozen=True)
class FactChange:
    field_key: str
    label: str
    entity: str | None
    period: str | None
    before: FactSide | None
    after: FactSide | None


@dataclass(frozen=True)
class MetricChange:
    metric_key: str
    unit: str | None
    before: str | None
    after: str | None


@dataclass
class Comparison:
    changed: list[FactChange] = field(default_factory=list)
    added: list[FactChange] = field(default_factory=list)
    removed: list[FactChange] = field(default_factory=list)
    unchanged: int = 0
    metrics: list[MetricChange] = field(default_factory=list)


def _value(row: ExtractedField) -> str:
    if row.value_decimal_exact is not None:
        return row.value_decimal_exact
    if row.value_text is not None:
        return " ".join(row.value_text.split())
    if row.value_date is not None:
        return row.value_date.isoformat()
    return row.raw_value


def _label(key: str) -> str:
    try:
        return get_spec(key).label
    except KeyError:
        return key


def _first_reading(session: Session, run_id: uuid.UUID) -> list[ExtractedField]:
    """The canonical facts as extraction wrote them, before any reviewer correction."""
    return list(
        session.scalars(
            select(ExtractedField).where(
                ExtractedField.run_id == run_id,
                ExtractedField.role == FieldRole.CANONICAL,
                ExtractedField.supersedes_id.is_(None),
            )
        )
    )


def _sides(session: Session, rows: list[ExtractedField]) -> dict[Key, dict[str, FactSide]]:
    names = dict(session.execute(select(Document.id, Document.filename)).tuples().all())
    out: dict[Key, dict[str, FactSide]] = {}
    for row in rows:
        value = _value(row)
        side = FactSide(
            value,
            row.normalized_unit,
            None if row.document_id is None else str(row.document_id),
            names.get(row.document_id) if row.document_id else None,
            row.page_number,
            row.evidence_id,
        )
        out.setdefault((row.field_key, row.entity or "", row.period or ""), {})[value] = side
    return out


def _metrics(
    session: Session, run_id: uuid.UUID, *, before: datetime | None = None
) -> dict[str, tuple[str | None, str | None]]:
    """Each metric's current result; with `before`, the one in force at that moment."""
    latest: dict[str, Metric] = {}
    for metric in session.scalars(
        select(Metric).where(Metric.run_id == run_id).order_by(Metric.computed_at, Metric.id)
    ):
        if before is not None:
            if metric.computed_at < before:
                latest[metric.metric_key] = metric
            continue
        if metric.status == MetricStatus.STALE or metric.freshness_status == "stale":
            continue
        latest[metric.metric_key] = metric
    return {
        key: (m.exact_value if m.status == MetricStatus.COMPUTED else None, m.unit)
        for key, m in latest.items()
    }


def _first_correction(session: Session, run_id: uuid.UUID) -> datetime | None:
    return session.scalar(
        select(func.min(ExtractedField.created_at)).where(
            ExtractedField.run_id == run_id, ExtractedField.supersedes_id.is_not(None)
        )
    )


def _change(key: Key, before: FactSide | None, after: FactSide | None) -> FactChange:
    field_key, entity, period = key
    return FactChange(field_key, _label(field_key), entity or None, period or None, before, after)


def compare_runs(session: Session, run_id: uuid.UUID, base_id: uuid.UUID | None) -> Comparison:
    """Changes from `base_id` (before) to `run_id` (after); no base means since first read."""
    new_metrics = _metrics(session, run_id)
    if base_id is None:
        before = _sides(session, _first_reading(session, run_id))
        corrected = _first_correction(session, run_id)
        # Before any correction the calculations were whatever was in force at that moment.
        old_metrics = (
            new_metrics if corrected is None else _metrics(session, run_id, before=corrected)
        )
    else:
        before = _sides(session, active_fields(session, base_id))
        old_metrics = _metrics(session, base_id)
    after = _sides(session, active_fields(session, run_id))
    result = Comparison()
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key, {}), after.get(key, {})
        same = old.keys() & new.keys()
        result.unchanged += len(same)
        gone = [old[v] for v in old if v not in same]
        came = [new[v] for v in new if v not in same]
        if len(gone) == 1 and len(came) == 1:
            result.changed.append(_change(key, gone[0], came[0]))
            continue
        result.removed.extend(_change(key, side, None) for side in gone)
        result.added.extend(_change(key, None, side) for side in came)
    for name in sorted(old_metrics.keys() | new_metrics.keys()):
        was, now = old_metrics.get(name, (None, None)), new_metrics.get(name, (None, None))
        if was[0] != now[0]:
            result.metrics.append(MetricChange(name, now[1] or was[1], was[0], now[0]))
    return result
