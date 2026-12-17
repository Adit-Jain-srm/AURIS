"""The facts a run currently relies on, and re-verification of reviewer-supplied values.

A run's canonical facts form chains: the extracted fact, then each reviewer correction or
confirmation as a new row whose `supersedes_id` names the row it replaces. The *active* fact is
the end of the chain. Every earlier row stays in the database, unchanged.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.orm import Session

from app.extraction.catalog import FieldSpec, get_spec
from app.extraction.numbers import find_numbers
from app.extraction.periods import find_dates, parse_time
from app.extraction.units import Unit, is_money, normalize
from app.models import Evidence, ExtractedField, FieldRole, ReviewException, Run, ValidationStatus


def superseded_ids(run_id: uuid.UUID) -> Any:
    """Subquery: ids of canonical rows that a later reviewer row replaces."""
    return select(ExtractedField.supersedes_id).where(
        ExtractedField.run_id == run_id, ExtractedField.supersedes_id.is_not(None)
    )


def active_canonical(run_id: uuid.UUID) -> ColumnElement[bool]:
    """Filter for the canonical facts a run relies on now (the end of each chain)."""
    return and_(
        ExtractedField.run_id == run_id,
        ExtractedField.role == FieldRole.CANONICAL,
        ExtractedField.id.not_in(superseded_ids(run_id)),
    )


def active_fields(session: Session, run_id: uuid.UUID) -> list[ExtractedField]:
    return list(
        session.scalars(
            select(ExtractedField)
            .where(active_canonical(run_id))
            .order_by(
                ExtractedField.field_key,
                ExtractedField.period_end,
                ExtractedField.entity,
                ExtractedField.id,
            )
        )
    )


def matches_exception(row: ExtractedField, exception: ReviewException) -> bool:
    """Match this finding's field and scope, including its original reading after a correction."""
    if row.run_id != exception.run_id or row.field_key != exception.field_key:
        return False
    details = exception.details or {}
    if details.get("period") and details["period"] != row.period:
        return False
    if details.get("entity") and details["entity"] != row.entity:
        return False
    refs = exception.candidate_ids or []
    if not refs:
        return True
    return (
        str(row.id) in refs
        or str(row.selected_candidate_id) in refs
        or str(row.supersedes_id) in refs
        or (row.details or {}).get("review", {}).get("exception_id") == str(exception.id)
    )


def chain_of(session: Session, row: ExtractedField) -> list[ExtractedField]:
    """The row and every row it replaced, oldest first (the original extraction first)."""
    chain = [row]
    seen = {row.id}
    current = row
    while current.supersedes_id is not None and current.supersedes_id not in seen:
        previous = session.get(ExtractedField, current.supersedes_id)
        if previous is None:
            break
        chain.append(previous)
        seen.add(previous.id)
        current = previous
    return list(reversed(chain))


def snapshot(row: ExtractedField | None) -> dict[str, Any] | None:
    """A JSON-safe picture of a fact, for the before/after of a review event."""
    if row is None:
        return None
    return {
        "field_id": str(row.id),
        "field_key": row.field_key,
        "raw_value": row.raw_value,
        "value_decimal": row.value_decimal_exact
        if row.value_decimal_exact is not None
        else (str(row.value_decimal) if row.value_decimal is not None else None),
        "value_text": row.value_text,
        "value_date": row.value_date.isoformat() if row.value_date else None,
        "original_value": row.original_value_exact,
        "original_unit": row.original_unit,
        "normalized_unit": row.normalized_unit,
        "period": row.period,
        "entity": row.entity,
        "evidence_id": row.evidence_id,
        "page_number": row.page_number,
        "method": row.method.value,
        "validation_status": row.validation_status.value,
        "supersedes_id": str(row.supersedes_id) if row.supersedes_id else None,
    }


# --------------------------------------------------------------------------- values


class ReviewValueError(ValueError):
    """A reviewer value that cannot be stored at all (wrong type, unknown unit)."""


@dataclass
class ParsedValue:
    raw: str
    kind: str
    value_decimal: Decimal | None = None
    original_value: Decimal | None = None
    original_unit: str | None = None
    normalized_unit: str | None = None
    value_text: str | None = None
    value_date: date | None = None


def parse_value(spec: FieldSpec, raw: str, unit: str | None) -> ParsedValue:
    """Parse a value typed by a reviewer, exactly, in the field's catalogue unit."""
    text = raw.strip()
    if not text:
        raise ReviewValueError("the value is empty")
    if spec.kind == "decimal":
        try:
            number = Decimal(text.replace(",", "").replace("₹", "").strip())
        except InvalidOperation as exc:
            raise ReviewValueError(f"{raw!r} is not a number") from exc
        if not number.is_finite():
            raise ReviewValueError(f"{raw!r} is not a finite number")
        try:
            given = Unit(unit) if unit else spec.unit
        except ValueError as exc:
            raise ReviewValueError(f"unknown unit {unit!r}") from exc
        if is_money(spec.unit) != is_money(given) or (not is_money(given) and given != spec.unit):
            raise ReviewValueError(
                f"{spec.key} is measured in {spec.unit.value}, not {given.value}"
            )
        normalized, normalized_unit = normalize(number, given)
        return ParsedValue(
            raw=text,
            kind="decimal",
            value_decimal=normalized,
            original_value=number,
            original_unit=given.value,
            normalized_unit=normalized_unit.value,
        )
    if spec.kind == "date":
        try:
            return ParsedValue(
                raw=text, kind="date", value_date=date.fromisoformat(text), normalized_unit="date"
            )
        except ValueError as exc:
            raise ReviewValueError(f"{raw!r} is not an ISO date (YYYY-MM-DD)") from exc
    if spec.kind == "datetime":
        try:
            moment = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ReviewValueError(f"{raw!r} is not an ISO date-time") from exc
        return ParsedValue(
            raw=text,
            kind="datetime",
            value_text=moment.isoformat(),
            value_date=moment.date(),
            normalized_unit="datetime",
        )
    return ParsedValue(raw=text, kind="text", value_text=text, normalized_unit="text")


# --------------------------------------------------------------------------- re-verification


@dataclass
class Verification:
    """The result of re-checking a reviewer-supplied fact against its evidence."""

    status: ValidationStatus
    checks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == ValidationStatus.VALID

    @property
    def issues(self) -> list[str]:
        return [c["detail"] for c in self.checks if not c["ok"]]

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status.value, "checks": self.checks, "issues": self.issues}


def _number_in_text(value: Decimal, text: str) -> bool:
    return any(found.number.value == value for found in find_numbers(text))


def _moment_in_text(value: str, text: str) -> bool:
    try:
        expected = datetime.fromisoformat(value)
    except ValueError:
        return False
    # An ISO timestamp or one printed date and adjacent clock. Never pair two separate rows.
    for match in re.finditer(
        r"\b\d{4}-\d{2}-\d{2}[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?(?![\d:])", text
    ):
        try:
            if datetime.fromisoformat(match[0]) == expected:
                return True
        except ValueError:
            continue
    for date_match in find_dates(text):
        clock = re.match(r"[, \t]*(\d{1,2}:\d\d\s*[AP]M)\b", text[date_match.end :], re.I)
        if (
            clock
            and (parts := parse_time(clock[1]))
            and datetime.combine(date_match.value, time(*parts)) == expected
        ):
            return True
    return False


def verify_fact(session: Session, run: Run, row: ExtractedField) -> Verification:
    """Re-verify one reviewer-supplied fact. Nothing here trusts the reviewer's word alone.

    Checks: the field is catalogued; a number is in the catalogue unit; the cited evidence
    exists, belongs to one of the run's documents, and prints the value; a periodic field
    has a period. A fact that fails any check stays `needs_review`.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    try:
        spec = get_spec(row.field_key)
    except KeyError:
        check("catalogued", False, f"{row.field_key} is not in the field catalogue")
        return Verification(ValidationStatus.NEEDS_REVIEW, checks)
    check("catalogued", True, f"{spec.key}: {spec.label}")

    if spec.kind == "decimal":
        unit_ok = row.normalized_unit == spec.unit.value
        check(
            "unit",
            unit_ok,
            f"stored in {row.normalized_unit}"
            if unit_ok
            else f"stored in {row.normalized_unit}, catalogue unit is {spec.unit.value}",
        )
        check(
            "exact_value",
            row.value_decimal_exact is not None and row.original_value_exact is not None,
            "exact Decimal text retained"
            if row.value_decimal_exact is not None
            else "no exact Decimal text: the value cannot feed a calculation",
        )

    if spec.periodic != "none":
        check(
            "period",
            bool(row.period),
            f"period {row.period}" if row.period else f"{spec.key} needs a period",
        )

    if row.evidence_id is None:
        check("evidence", False, "no source evidence cited: cite the page region it comes from")
    else:
        evidence = session.get(Evidence, row.evidence_id)
        run_documents = {str(d) for d in run.document_ids or []}
        if evidence is None:
            check("evidence", False, f"evidence {row.evidence_id} does not exist")
        elif str(evidence.document_id) not in run_documents:
            check("evidence", False, "the cited evidence is from a document outside this run")
        else:
            check("evidence", True, f"cites page {evidence.page_number} of a run document")
            if spec.kind == "decimal" and row.original_value_exact is not None:
                printed = Decimal(row.original_value_exact)
                found = _number_in_text(printed, evidence.text)
                check(
                    "value_in_evidence",
                    found,
                    "the cited region prints this value"
                    if found
                    else f"{printed} is not printed in the cited region",
                )
            elif spec.kind in {"date", "datetime"}:
                found = (
                    any(d.value == row.value_date for d in find_dates(evidence.text))
                    if spec.kind == "date"
                    else _moment_in_text(row.value_text or "", evidence.text)
                )
                check(
                    "value_in_evidence",
                    found,
                    "the cited region prints this date or time"
                    if found
                    else "the cited region does not contain this date or timestamp",
                )
            elif spec.kind == "text":
                text = (row.value_text or "").strip()
                found = bool(text) and text.casefold() in evidence.text.casefold()
                check(
                    "value_in_evidence",
                    found,
                    "the cited region contains this text"
                    if found
                    else "the cited region does not contain this text",
                )

    ok = all(c["ok"] for c in checks)
    return Verification(ValidationStatus.VALID if ok else ValidationStatus.NEEDS_REVIEW, checks)


def is_reviewer_row(row: ExtractedField) -> bool:
    return bool((row.details or {}).get("review"))
