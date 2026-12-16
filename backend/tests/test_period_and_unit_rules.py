"""Validation of reporting periods, exact unit conversion, and period start dates."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from app.extraction.contract import CandidateRecord, PeriodRecord
from app.extraction.periods import Period, as_at, columns_from_header, fiscal_year, stub_period
from app.extraction.reconcile import reconcile
from app.extraction.units import Unit, normalize, to_crore
from app.models import DocumentType, ExceptionKind, ValidationStatus
from tests.factory import num

MAR = date(2026, 3, 31)
DEC = date(2025, 12, 31)


# --------------------------------------------------------------------------- periods


@pytest.mark.parametrize(
    "args",
    [
        ("FY", MAR, 12),
        ("FY", MAR, 12, date(2025, 4, 1)),
        ("STUB", date(2026, 6, 30), 1),
        ("STUB", DEC, 12),
        ("STUB", DEC, 12, date(2025, 1, 1)),
        ("STUB", MAR, 3),
        ("AS_AT", MAR, None),
    ],
)
def test_valid_periods(args: tuple) -> None:  # type: ignore[type-arg]
    Period(*args)


@pytest.mark.parametrize(
    "args",
    [
        ("FY", date(2026, 6, 30), 12),
        ("FY", MAR, 6),
        ("FY", MAR, 12, date(2025, 1, 1)),
        ("STUB", DEC, 0),
        ("STUB", DEC, 13),
        ("STUB", DEC, None),
        ("STUB", DEC, True),
        ("STUB", DEC, 6, date(2025, 4, 1)),  # the dates say 9 months
        ("STUB", DEC, 1, date(2026, 1, 1)),  # starts after it ends
        ("STUB", MAR, 12),  # that is a fiscal year
        ("AS_AT", MAR, 12),
        ("AS_AT", MAR, None, date(2025, 4, 1)),
        ("XYZ", MAR, 1),
    ],
)
def test_invalid_periods(args: tuple) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError):
        Period(*args)


@pytest.mark.parametrize("bad", ["2026-03-31", datetime(2026, 3, 31), None])
def test_period_dates_must_be_plain_dates(bad: object) -> None:
    with pytest.raises(TypeError):
        Period("FY", bad, 12)  # type: ignore[arg-type]
    if bad is not None:
        with pytest.raises(TypeError):
            Period("STUB", DEC, 9, bad)  # type: ignore[arg-type]


def test_stub_period_ending_31_march_is_the_fiscal_year() -> None:
    assert stub_period(MAR) == fiscal_year(2026)
    assert stub_period(MAR, date(2025, 4, 1)).label == "FY2026"
    assert stub_period(MAR, date(2026, 1, 1)).label == "3M_to_2026-03-31"


@pytest.mark.parametrize(
    ("start", "months"), [(date(2025, 1, 1), 12), (date(2025, 4, 1), 9), (date(2025, 7, 1), 6)]
)
def test_length_comes_from_the_two_dates(start: date, months: int) -> None:
    period = stub_period(DEC, start)
    assert (period.kind, period.months, period.start) == ("STUB", months, start)


@pytest.mark.parametrize(
    ("header", "labels"),
    [
        ("For the year ended December 31, 2025 2024", ["12M_to_2025-12-31", "12M_to_2024-12-31"]),
        (
            "For the half year ended September 30, 2026 2025",
            ["6M_to_2026-09-30", "6M_to_2025-09-30"],
        ),
        ("For the half-year ended March 31, 2026", ["6M_to_2026-03-31"]),
        ("Three months ended March 31, 2026 2025", ["3M_to_2026-03-31", "3M_to_2025-03-31"]),
        ("Six months ended December 31, 2025 2024", ["6M_to_2025-12-31", "6M_to_2024-12-31"]),
    ],
)
def test_header_lengths_carry_to_earlier_columns(header: str, labels: list[str]) -> None:
    columns = columns_from_header(header)
    assert [p.label for p in columns] == labels
    assert all(p.start is None for p in columns)  # never filled in by guesswork


# --------------------------------------------------------------------------- units


@pytest.mark.parametrize(
    ("unit", "crore"),
    [
        (Unit.INR, "0.0000001"),
        (Unit.INR_THOUSAND, "0.0001"),
        (Unit.INR_LAKH, "0.01"),
        (Unit.INR_MILLION, "0.1"),
        (Unit.INR_CRORE, "1"),
        (Unit.INR_BILLION, "100"),
    ],
)
def test_all_money_units_including_zero_and_negative(unit: Unit, crore: str) -> None:
    assert to_crore(D(1), unit) == D(crore)
    assert to_crore(D("-123.45"), unit) == D("-123.45") * D(crore)
    assert to_crore(D(0), unit) == 0


def test_long_amounts_are_not_rounded() -> None:
    digits = "1234567890123456789012345678901234567"
    assert str(to_crore(D(digits), Unit.INR)) == f"{digits[:-7]}.{digits[-7:]}"


@pytest.mark.parametrize("bad", [D("NaN"), D("Infinity"), D("-Infinity"), 1.5, "10", None])
def test_invalid_amounts_fail_with_a_clear_error(bad: object) -> None:
    for unit in (Unit.INR_MILLION, Unit.SHARES):
        with pytest.raises(ValueError):
            normalize(bad, unit)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="finite Decimal"):
        to_crore(bad, Unit.INR_MILLION)  # type: ignore[arg-type]


def test_unknown_unit_is_not_passed_through() -> None:
    with pytest.raises(ValueError):
        normalize(D(1), "USD")  # type: ignore[arg-type]


# --------------------------------------------------------------------------- reconciliation


def _revenue(value: str, start: date | None, source: DocumentType = DocumentType.RHP):  # type: ignore[no-untyped-def]
    months = 12
    return num(
        "fin.revenue_from_operations",
        value,
        Unit.INR_MILLION,
        source,
        period=Period("STUB", DEC, months, start),
    )


def _outcome(*candidates):  # type: ignore[no-untyped-def]
    result = reconcile(list(candidates))
    conflicts = [f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT]
    assert len(result.facts) == 1
    return result.facts[0], conflicts


def test_different_start_dates_are_never_merged_even_when_values_match() -> None:
    fact, conflicts = _outcome(
        _revenue("100.00", date(2025, 1, 1)),
        _revenue("100.00", date(2025, 1, 15), DocumentType.PRICE_BAND_AD),
    )
    assert fact.status == ValidationStatus.NEEDS_REVIEW
    assert (fact.supporting, fact.competing) == ([], [1])
    assert conflicts[0].data["period_starts"] == ["2025-01-01", "2025-01-15"]
    assert "start dates" in conflicts[0].title


@pytest.mark.parametrize("other", [date(2025, 1, 1), None])
def test_same_or_missing_start_date_still_agrees(other: date | None) -> None:
    fact, conflicts = _outcome(
        _revenue("100.00", date(2025, 1, 1)),
        _revenue("100.00", other, DocumentType.PRICE_BAND_AD),
    )
    assert fact.status == ValidationStatus.VALID
    assert fact.supporting == [1] and not conflicts


def test_as_at_helper_has_no_start() -> None:
    assert as_at(MAR).start is None


def test_start_date_survives_the_handover_between_workflow_steps() -> None:
    original = _revenue("100.00", date(2025, 1, 15))
    stored = CandidateRecord.of(original).model_dump_json()
    assert CandidateRecord.model_validate_json(stored).to_candidate().period == original.period


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "STUB", "end": "2025-12-31", "months": 18},
        {"kind": "FY", "end": "2026-06-30", "months": 12},
        {"kind": "STUB", "end": "2025-12-31", "months": 9, "start": "2025-07-01"},
    ],
)
def test_the_contract_refuses_periods_the_code_cannot_build(fields: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValidationError):
        PeriodRecord(**fields)
