"""Hand-made candidates for testing reconciliation and validation without any document."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from app.extraction.pages import EvidenceRef
from app.extraction.periods import Period, fiscal_year
from app.extraction.types import Candidate
from app.extraction.units import Unit
from app.models import DocumentType, ExtractionMethod, ValidationStatus

D = Decimal
RHP = DocumentType.RHP
AD = DocumentType.PRICE_BAND_AD
NSE = DocumentType.MARKET_SNAPSHOT
ANCHOR = DocumentType.ANCHOR_LETTER
FY26 = fiscal_year(2026)
FY24 = fiscal_year(2024)
FY25 = fiscal_year(2025)


def ref(page: int = 1, confidence: float | None = None) -> EvidenceRef:
    return EvidenceRef(
        page, (10.0, 10.0, 90.0, 20.0), "text", ExtractionMethod.NATIVE_TEXT, confidence
    )


def num(
    key: str,
    value: str | int,
    unit: Unit,
    source: DocumentType = RHP,
    *,
    period: Period | None = None,
    entity: str | None = None,
    decimals: int | None = None,
    status: ValidationStatus = ValidationStatus.VALID,
    confidence: float | None = None,
    page: int = 1,
    document: str = "doc.pdf",
    details: dict[str, object] | None = None,
) -> Candidate:
    text = str(value)
    if decimals is None:
        decimals = len(text.split(".")[1]) if "." in text else 0
    return Candidate(
        key,
        D(text) if status != ValidationStatus.PLACEHOLDER else None,
        unit,
        text,
        ref(page, confidence),
        "test",
        source,
        period,
        None,
        entity,
        decimals,
        status,
        dict(details or {}),
        document,
    )


def text(
    key: str, value: str, source: DocumentType = RHP, *, document: str = "doc.pdf"
) -> Candidate:
    return Candidate(
        key,
        value,
        Unit.TEXT,
        value,
        ref(),
        "test",
        source,
        None,
        None,
        None,
        None,
        ValidationStatus.VALID,
        {},
        document,
    )


def when(key: str, value: date, source: DocumentType = RHP) -> Candidate:
    return Candidate(
        key,
        value,
        Unit.DATE,
        value.isoformat(),
        ref(),
        "test",
        source,
        None,
        None,
        None,
        None,
        ValidationStatus.VALID,
        {},
        "doc.pdf",
    )


def stamp(value: datetime, source: DocumentType, document: str) -> Candidate:
    return Candidate(
        "snapshot.retrieved_at",
        value,
        Unit.DATETIME,
        str(value),
        ref(),
        "test",
        source,
        None,
        None,
        None,
        None,
        ValidationStatus.VALID,
        {},
        document,
    )


def as_at_period(year: int, month: int, day: int) -> Period:
    from app.extraction.periods import as_at

    return as_at(date(year, month, day))
