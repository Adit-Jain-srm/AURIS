"""A problem found while checking extracted facts: the raw material of an exception."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models import ExceptionKind, Severity


@dataclass
class Finding:
    kind: ExceptionKind
    severity: Severity
    title: str
    detail: str
    field_key: str | None = None
    # Indexes into the run's candidate list, so a reviewer can compare the competing readings.
    candidates: list[int] = field(default_factory=list)
    data: dict[str, object] = field(default_factory=dict)
