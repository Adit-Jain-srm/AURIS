from decimal import Decimal, localcontext

import pytest

from app.extraction.units import MONEY_UNITS, Unit, to_crore


@pytest.mark.parametrize(
    ("unit", "shift"),
    [
        (Unit.INR, -7),
        (Unit.INR_THOUSAND, -4),
        (Unit.INR_LAKH, -2),
        (Unit.INR_MILLION, -1),
        (Unit.INR_CRORE, 0),
        (Unit.INR_BILLION, 2),
    ],
)
def test_money_to_crore_is_exact_independent_of_decimal_context(unit: Unit, shift: int) -> None:
    value = Decimal("123456789012345678901234567890123456789.123456789")
    sign, digits, exponent = value.as_tuple()
    expected = Decimal((sign, digits, exponent + shift))
    with localcontext() as context:
        context.prec = 6
        actual = to_crore(value, unit)
    assert actual == expected
    assert actual.as_tuple() == expected.as_tuple()
    assert unit in MONEY_UNITS
