"""Exposure headroom: known answers worked by hand, boundaries, and every reason to refuse.

The deck figures are the synthetic exposure deck's: exposure 500.25 crore, internal limit 12%,
regulatory limit 40%, utilisation 3.50% (all of net worth).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.calculations.contracts import (
    BlockingReason,
    CalculationInput,
    CalculationStatus,
    CalculationWarning,
)
from app.calculations.exposure import (
    EXPOSURE_METRICS,
    HEADROOM_INTERNAL_CRORE,
    HEADROOM_INTERNAL_PCT,
    HEADROOM_REGULATORY_CRORE,
    HEADROOM_REGULATORY_PCT,
    INTERNAL,
    REGULATORY,
    TOTAL,
    UTILISATION,
    calculate_exposure,
)
from app.extraction.units import Unit
from app.models import FieldRole, ValidationStatus

DECK = uuid.uuid4()


def row(
    key: str,
    value: str,
    *,
    document: uuid.UUID | None = DECK,
    evidence: str | None = "ev_x",
) -> CalculationInput:
    unit = Unit.INR_CRORE if key == TOTAL else Unit.PERCENT
    return CalculationInput(
        field_id=uuid.uuid4(),
        field_key=key,
        value=Decimal(value),
        unit=unit,
        period=None,
        accounting_basis=None,
        entity=None,
        evidence_id=evidence,
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
        document_id=document,
    )


def deck(**overrides: str) -> list[CalculationInput]:
    values = {TOTAL: "500.25", INTERNAL: "12", REGULATORY: "40", UTILISATION: "3.50"} | {
        {"total": TOTAL, "internal": INTERNAL, "regulatory": REGULATORY, "util": UTILISATION}[k]: v
        for k, v in overrides.items()
    }
    return [row(key, value) for key, value in values.items()]


def by_metric(inputs: list[CalculationInput]) -> dict:  # type: ignore[type-arg]
    return {result.metric_key: result for result in calculate_exposure(inputs)}


def test_known_answers_for_the_deck_figures() -> None:
    results = by_metric(deck())
    assert set(results) == set(EXPOSURE_METRICS)
    # Percentage points: 12 - 3.5 and 40 - 3.5.
    assert results[HEADROOM_INTERNAL_PCT].value == Decimal("8.50")
    assert results[HEADROOM_REGULATORY_PCT].value == Decimal("36.50")
    # Crore: 500.25 x 8.5 / 3.5 = 1214.8928..., and 500.25 x 36.5 / 3.5 = 5216.8928...
    assert results[HEADROOM_INTERNAL_CRORE].value == Decimal("1214.89")
    assert results[HEADROOM_REGULATORY_CRORE].value == Decimal("5216.89")
    assert all(r.status == CalculationStatus.COMPUTED for r in results.values())
    assert results[HEADROOM_INTERNAL_PCT].unit == Unit.PERCENT
    assert results[HEADROOM_INTERNAL_CRORE].unit == Unit.INR_CRORE


def test_the_crore_headroom_equals_the_limit_amount_minus_the_exposure() -> None:
    """The same answer by the long way: the net worth the deck implies, then limit minus exposure."""
    exposure, util, limit = Decimal("500.25"), Decimal("3.50"), Decimal("12")
    implied_net_worth = exposure / (util / 100)
    long_way = (implied_net_worth * limit / 100 - exposure).quantize(Decimal("0.01"))
    assert by_metric(deck())[HEADROOM_INTERNAL_CRORE].value == long_way


def test_lineage_lists_only_the_inputs_each_metric_uses() -> None:
    results = by_metric(deck())
    assert {s.field_key for s in results[HEADROOM_INTERNAL_PCT].inputs} == {INTERNAL, UTILISATION}
    assert {s.field_key for s in results[HEADROOM_INTERNAL_CRORE].inputs} == {
        INTERNAL,
        UTILISATION,
        TOTAL,
    }
    assert results[HEADROOM_INTERNAL_PCT].formula_id == "exposure.headroom_internal_pct.v1"


def test_exceeding_a_limit_gives_a_negative_headroom_and_a_warning_never_a_block() -> None:
    results = by_metric(deck(util="15"))  # 15% used against a 12% internal limit
    assert results[HEADROOM_INTERNAL_PCT].value == Decimal("-3.00")
    assert results[HEADROOM_INTERNAL_CRORE].value == Decimal("-100.05")  # 500.25 x -3 / 15
    assert CalculationWarning.LIMIT_EXCEEDED in results[HEADROOM_INTERNAL_PCT].warnings
    # The regulatory limit (40%) is not exceeded, so it carries no warning.
    assert results[HEADROOM_REGULATORY_PCT].value == Decimal("25.00")
    assert CalculationWarning.LIMIT_EXCEEDED not in results[HEADROOM_REGULATORY_PCT].warnings


def test_a_limit_exactly_used_has_zero_headroom_and_no_warning() -> None:
    result = by_metric(deck(util="12"))[HEADROOM_INTERNAL_PCT]
    assert result.value == Decimal("0.00")
    assert CalculationWarning.LIMIT_EXCEEDED not in result.warnings


def test_zero_utilisation_blocks_only_the_crore_forms() -> None:
    results = by_metric(deck(util="0"))
    assert results[HEADROOM_INTERNAL_PCT].value == Decimal("12.00")  # nothing used yet
    for key in (HEADROOM_INTERNAL_CRORE, HEADROOM_REGULATORY_CRORE):
        assert results[key].status == CalculationStatus.BLOCKED
        assert BlockingReason.ZERO_DENOMINATOR in results[key].blocking_reasons


def test_a_missing_input_blocks_what_needs_it_and_nothing_else() -> None:
    no_total = [r for r in deck() if r.field_key != TOTAL]
    results = by_metric(no_total)
    assert results[HEADROOM_INTERNAL_PCT].status == CalculationStatus.COMPUTED  # needs no exposure
    assert results[HEADROOM_INTERNAL_CRORE].status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_INPUT in results[HEADROOM_INTERNAL_CRORE].blocking_reasons

    nothing = by_metric([])
    assert all(r.status == CalculationStatus.BLOCKED for r in nothing.values())
    assert all(BlockingReason.MISSING_INPUT in r.blocking_reasons for r in nothing.values())


@pytest.mark.parametrize("limit", ["0", "-5", "100.01", "250"])
def test_a_limit_outside_zero_to_one_hundred_percent_is_refused(limit: str) -> None:
    result = by_metric(deck(internal=limit))[HEADROOM_INTERNAL_PCT]
    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons


@pytest.mark.parametrize("util", ["-1", "100.5"])
def test_utilisation_outside_zero_to_one_hundred_percent_is_refused(util: str) -> None:
    result = by_metric(deck(util=util))[HEADROOM_INTERNAL_PCT]
    assert result.status == CalculationStatus.BLOCKED


def test_negative_exposure_is_refused() -> None:
    result = by_metric(deck(total="-1"))[HEADROOM_INTERNAL_CRORE]
    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons


def test_two_values_for_one_input_need_review_and_are_never_picked() -> None:
    result = by_metric([*deck(), row(UTILISATION, "4.00")])[HEADROOM_INTERNAL_PCT]
    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None


def test_inputs_from_different_documents_are_refused() -> None:
    mixed = [*deck()[:3], row(UTILISATION, "3.50", document=uuid.uuid4())]
    result = by_metric(mixed)[HEADROOM_INTERNAL_PCT]
    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.INVALID_FACT in result.blocking_reasons


def test_an_input_without_evidence_is_refused() -> None:
    uncited = [row(UTILISATION, "3.50", evidence=None), *deck()[:3]]
    result = by_metric(uncited)[HEADROOM_INTERNAL_PCT]
    assert result.status == CalculationStatus.BLOCKED
    assert BlockingReason.MISSING_EVIDENCE in result.blocking_reasons


def test_results_are_exact_decimals_with_two_places() -> None:
    for result in by_metric(deck()).values():
        assert isinstance(result.value, Decimal)
        assert result.value == result.value.quantize(Decimal("0.01"))
