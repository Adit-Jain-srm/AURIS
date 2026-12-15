"""What every extractor shares: one checked way to emit a candidate."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from app.extraction.catalog import FieldSpec, get_spec
from app.extraction.context import DocumentContext
from app.extraction.numbers import ParsedNumber
from app.extraction.pages import EvidenceRef
from app.extraction.periods import Period
from app.extraction.types import Candidate
from app.extraction.units import MONEY_UNITS, Unit
from app.models import DocumentType, ValidationStatus


class ExtractorBug(AssertionError):
    """An extractor produced something the catalogue says is impossible. Always a code bug."""


@dataclass(frozen=True)
class Note:
    """Something an extractor looked for and did not (or could not) capture."""

    kind: str  # "not_found" | "skipped" | "ambiguous"
    field_key: str | None
    message: str
    page: int | None = None


@dataclass
class ExtractionOutput:
    candidates: list[Candidate]
    notes: list[Note]


class Extractor(Protocol):
    name: str
    doc_types: tuple[DocumentType, ...]

    def extract(self, ctx: DocumentContext) -> ExtractionOutput: ...


def _unit_matches(spec: FieldSpec, unit: Unit) -> bool:
    if spec.unit in MONEY_UNITS:
        return unit in MONEY_UNITS
    return unit == spec.unit


class Emitter:
    """Collects the candidates one extractor produces, checking each against the catalogue."""

    def __init__(self, extractor: str, source_type: DocumentType) -> None:
        self.extractor = extractor
        self.source_type = source_type
        self.candidates: list[Candidate] = []
        self.notes: list[Note] = []

    def note(
        self, kind: str, message: str, *, key: str | None = None, page: int | None = None
    ) -> None:
        self.notes.append(Note(kind, key, message, page))

    def not_found(self, key: str, where: str) -> None:
        self.note("not_found", f"{where}: not found", key=key)

    def output(self) -> ExtractionOutput:
        return ExtractionOutput(self.candidates, self.notes)

    def has(self, key: str) -> bool:
        return any(c.field_key == key for c in self.candidates)

    # ------------------------------------------------------------------ checks

    def _check(
        self, spec: FieldSpec, unit: Unit, period: Period | None, entity: str | None
    ) -> None:
        if not _unit_matches(spec, unit):
            raise ExtractorBug(f"{spec.key}: unit {unit} does not fit {spec.unit}")
        if spec.periodic == "flow" and (period is None or period.kind == "AS_AT"):
            raise ExtractorBug(f"{spec.key} needs a FY or stub period, got {period}")
        if spec.periodic == "point" and (period is None or period.kind != "AS_AT"):
            raise ExtractorBug(f"{spec.key} needs an as-at date, got {period}")
        if spec.periodic == "none" and period is not None:
            raise ExtractorBug(f"{spec.key} is not periodic but got {period}")
        if spec.entity_scoped and not entity:
            raise ExtractorBug(f"{spec.key} is about an entity but none was given")
        if not spec.entity_scoped and entity:
            raise ExtractorBug(f"{spec.key} is not entity-scoped but got {entity!r}")
        if self.source_type not in {d for tier in spec.tiers for d in tier}:
            raise ExtractorBug(f"{self.source_type} is not a listed source for {spec.key}")

    def _add(self, candidate: Candidate) -> Candidate:
        self.candidates.append(candidate)
        return candidate

    # ------------------------------------------------------------------ emitters

    def number(
        self,
        key: str,
        parsed: ParsedNumber,
        unit: Unit,
        evidence: EvidenceRef,
        *,
        period: Period | None = None,
        basis: str | None = None,
        entity: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> Candidate | None:
        """A numeric fact. Blanks ([●]) become placeholder candidates; NA is not a fact."""
        spec = get_spec(key)
        if spec.kind != "decimal":
            raise ExtractorBug(f"{key} is not numeric")
        self._check(spec, unit, period, entity)
        if parsed.kind == "na":
            return None
        if parsed.kind == "placeholder":
            return self._add(
                Candidate(
                    key, None, unit, parsed.raw, evidence, self.extractor, self.source_type,
                    period, basis, entity, None, ValidationStatus.PLACEHOLDER,
                    {**(details or {}), "reason": "the document prints a blank ([●]) here"},
                )
            )  # fmt: skip
        if parsed.value is None:
            raise ExtractorBug(f"{key}: no value in {parsed!r}")
        info = dict(details or {})
        if parsed.kind == "nil":
            info["nil"] = True  # printed as a dash: an explicit nil, stored as zero
        if parsed.marker:
            info["footnote_marker"] = parsed.marker
        return self._add(
            Candidate(
                key, parsed.value, unit, parsed.raw, evidence, self.extractor, self.source_type,
                period, basis, entity, parsed.decimals, ValidationStatus.VALID, info,
            )
        )  # fmt: skip

    def decimal(
        self,
        key: str,
        value: Decimal,
        unit: Unit,
        raw: str,
        evidence: EvidenceRef,
        *,
        period: Period | None = None,
        basis: str | None = None,
        entity: str | None = None,
        decimals: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> Candidate:
        spec = get_spec(key)
        if spec.kind != "decimal":
            raise ExtractorBug(f"{key} is not numeric")
        self._check(spec, unit, period, entity)
        return self._add(
            Candidate(
                key, value, unit, raw, evidence, self.extractor, self.source_type,
                period, basis, entity, decimals, ValidationStatus.VALID, dict(details or {}),
            )
        )  # fmt: skip

    def text(
        self,
        key: str,
        value: str,
        evidence: EvidenceRef,
        *,
        entity: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> Candidate:
        spec = get_spec(key)
        if spec.kind != "text":
            raise ExtractorBug(f"{key} is not text")
        self._check(spec, Unit.TEXT, None, entity)
        clean = " ".join(value.split())
        return self._add(
            Candidate(
                key, clean, Unit.TEXT, clean, evidence, self.extractor, self.source_type,
                None, None, entity, None, ValidationStatus.VALID, dict(details or {}),
            )
        )  # fmt: skip

    def date(
        self,
        key: str,
        value: date,
        raw: str,
        evidence: EvidenceRef,
        *,
        details: dict[str, Any] | None = None,
    ) -> Candidate:
        spec = get_spec(key)
        if spec.kind != "date":
            raise ExtractorBug(f"{key} is not a date")
        self._check(spec, Unit.DATE, None, None)
        return self._add(
            Candidate(
                key, value, Unit.DATE, raw, evidence, self.extractor, self.source_type,
                None, None, None, None, ValidationStatus.VALID, dict(details or {}),
            )
        )  # fmt: skip

    def datetime_(self, key: str, value: datetime, raw: str, evidence: EvidenceRef) -> Candidate:
        spec = get_spec(key)
        if spec.kind != "datetime":
            raise ExtractorBug(f"{key} is not a datetime")
        self._check(spec, Unit.DATETIME, None, None)
        return self._add(
            Candidate(
                key, value, Unit.DATETIME, raw, evidence, self.extractor, self.source_type,
                None, None, None, None, ValidationStatus.VALID, {},
            )
        )  # fmt: skip
