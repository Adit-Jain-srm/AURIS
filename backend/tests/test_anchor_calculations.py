"""Anchor allocation and concentration must be backed by one reconciled letter."""

from dataclasses import replace
from decimal import Decimal, localcontext
from uuid import uuid4

import pytest

from app.calculations.anchor import calculate_anchor
from app.calculations.contracts import CalculationStatus
from app.extraction.units import Unit
from app.models import ValidationStatus
from tests.test_calculations import item


def inputs():
    letter = uuid4()
    return [
        replace(row, document_id=letter, evidence_id=f"ev_{i}")
        for i, row in enumerate(
            (
                item("anchor.total_shares", "300000", unit=Unit.SHARES),
                item("anchor.investor_shares", "200000", unit=Unit.SHARES, entity="Alpha"),
                item("anchor.investor_shares", "100000", unit=Unit.SHARES, entity="Beta"),
                item("anchor.allocation_price", "105", unit=Unit.INR_PER_SHARE),
                item("anchor.letter_total_amount", "3.15", unit=Unit.INR_CRORE),
            )
        )
    ]


def test_calculate_using_unrounded_shares_and_keep_lineage():
    rows = inputs()
    with localcontext() as context:
        context.prec = 3
        concentration, amount = calculate_anchor(rows)
    assert concentration.value == Decimal("66.67")
    assert amount.value == Decimal("3.15")
    assert concentration.unit == Unit.PERCENT
    assert amount.unit == Unit.INR_CRORE
    assert {x.field_id for x in concentration.inputs} == {x.field_id for x in rows[:3]}
    assert {x.field_id for x in amount.inputs} == {x.field_id for x in rows}
    assert calculate_anchor(list(reversed(rows))) == (concentration, amount)


@pytest.mark.parametrize(
    "index,changes",
    [
        (0, {"value": Decimal(0)}),
        (0, {"value": Decimal("299999")}),
        (1, {"value": Decimal("1.5")}),
        (1, {"value": Decimal("1e99999999")}),
        (1, {"value": None}),
        (1, {"entity": " beta "}),
        (1, {"entity": None}),
        (1, {"unit": Unit.PERCENT}),
        (1, {"evidence_id": None}),
        (1, {"document_id": uuid4()}),
        (1, {"validation_status": ValidationStatus.NEEDS_REVIEW}),
    ],
)
def test_ineligible_or_inconsistent_rows_block_the_results(index, changes):
    rows = inputs()
    rows[index] = replace(rows[index], **changes)
    for result in calculate_anchor(rows):
        assert result.status == CalculationStatus.BLOCKED and result.value is None
        assert result.validation_issues


def test_incomplete_or_duplicate_letter_never_yields_partial_concentration():
    rows = inputs()
    for source in ([], rows[:1], rows[1:], rows[:2], [*rows, rows[0]]):
        for result in calculate_anchor(source):
            assert result.status == CalculationStatus.BLOCKED and result.value is None


def test_price_and_printed_amount_are_checked_separately_from_share_distribution():
    rows = inputs()
    for source in (
        rows[:3],
        [*rows[:4], replace(rows[4], value=Decimal("3.14"))],
        [*rows[:3], replace(rows[3], value=Decimal(0)), rows[4]],
    ):
        concentration, amount = calculate_anchor(source)
        assert concentration.value == Decimal("66.67")
        assert amount.status == CalculationStatus.BLOCKED and amount.value is None
