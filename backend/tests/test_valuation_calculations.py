import uuid
from decimal import Decimal

import pytest

from app.calculations.contracts import CalculationInput, CalculationStatus
from app.calculations.valuation import calculate_pe_cap_diluted, calculate_pe_floor_diluted
from app.extraction.periods import fiscal_year
from app.extraction.units import Unit
from app.models import FieldRole, ValidationStatus


def _input(key: str, value: str, unit: Unit, period=None) -> CalculationInput:
    return CalculationInput(
        field_id=uuid.uuid4(),
        field_key=key,
        value=Decimal(value),
        unit=unit,
        period=period,
        accounting_basis="standalone",
        entity="issuer",
        evidence_id="ev_pe_test",
        role=FieldRole.CANONICAL,
        validation_status=ValidationStatus.VALID,
    )


@pytest.mark.parametrize(
    ("calculator", "price_key", "metric_key", "formula_id"),
    [
        (
            calculate_pe_floor_diluted,
            "issue.price_band_low",
            "valuation.pe_floor_diluted",
            "valuation.pe_floor_diluted.v1",
        ),
        (
            calculate_pe_cap_diluted,
            "issue.price_band_high",
            "valuation.pe_cap_diluted",
            "valuation.pe_cap_diluted.v1",
        ),
    ],
)
def test_diluted_fy2026_pe_formula_and_contract(calculator, price_key, metric_key, formula_id):
    eps = _input("fin.eps_diluted", "12.50", Unit.INR_PER_SHARE, fiscal_year(2026))
    price = _input(price_key, "100", Unit.INR_PER_SHARE)
    result = calculator(eps, price)
    assert result.status == CalculationStatus.COMPUTED
    assert result.value == Decimal("8.00")
    assert result.unit == Unit.TIMES
    assert result.metric_key == metric_key
    assert result.formula_id == formula_id
    assert [item.field_key for item in result.inputs] == ["fin.eps_diluted", price_key]


@pytest.mark.parametrize("eps_value", ["0", "-1"])
def test_diluted_pe_blocks_zero_and_negative_eps(eps_value: str) -> None:
    eps = _input("fin.eps_diluted", eps_value, Unit.INR_PER_SHARE, fiscal_year(2026))
    price = _input("issue.price_band_low", "100", Unit.INR_PER_SHARE)
    result = calculate_pe_floor_diluted(eps, price)
    assert result.status == CalculationStatus.BLOCKED
    assert result.value is None
    assert result.blocking_reasons


def test_diluted_pe_blocks_non_catalogued_eps_period() -> None:
    eps = _input("fin.eps_diluted", "12", Unit.INR_PER_SHARE, fiscal_year(2025))
    result = calculate_pe_floor_diluted(
        eps, _input("issue.price_band_low", "100", Unit.INR_PER_SHARE)
    )
    assert result.status == CalculationStatus.BLOCKED
    assert any(issue.reason.value == "period_incompatible" for issue in result.validation_issues)
