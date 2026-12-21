"""Self-check: totals against their parts. Synthetic values only."""

from __future__ import annotations

from app.review.self_check import Identity, self_check
from tests.test_red_flags import _fact, _session

ASSETS = "fin.total_assets"
EQUITY = "fin.total_equity"
LIABILITIES = "fin.total_liabilities"


def _identities(*facts: tuple[str, str, str]) -> dict[str, Identity]:
    session, run = _session()
    for key, period, value in facts:
        _fact(session, run, key, period, value)
    return {identity.key: identity for identity in self_check(session, run)}


def test_a_balance_sheet_that_adds_up_passes_within_rounding() -> None:
    identity = _identities(
        ("fin.revenue_from_operations", "FY2025", "90"),
        (ASSETS, "AS_AT_2025-03-31", "100.00"),
        (EQUITY, "AS_AT_2025-03-31", "60.00"),
        (LIABILITIES, "AS_AT_2025-03-31", "39.995"),
    )["balance_sheet"]
    assert [(r.period, r.ok) for r in identity.results] == [("FY2025", True)]
    assert {i.field_key for i in identity.results[0].inputs} == {ASSETS, EQUITY, LIABILITIES}


def test_a_misread_figure_fails_and_shows_both_numbers() -> None:
    result = _identities(
        ("fin.total_income", "FY2025", "110"),
        ("fin.revenue_from_operations", "FY2025", "100"),
        ("fin.other_income", "FY2025", "1"),
    )["total_income"].results[0]
    assert (result.ok, result.printed, result.worked) == (False, "110.00", "101.00")


def test_tax_is_subtracted_and_a_missing_part_is_not_a_pass() -> None:
    identities = _identities(
        ("fin.pbt", "FY2025", "100"),
        ("fin.tax_current", "FY2025", "30"),
        ("fin.tax_deferred", "FY2025", "-5"),
        ("fin.pat", "FY2025", "75"),
    )
    assert identities["pat"].results[0].ok
    assert identities["total_income"].results == []
