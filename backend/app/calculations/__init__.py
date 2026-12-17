"""Contracts and validation primitives for deterministic calculations."""

from app.calculations.anchor import calculate_anchor
from app.calculations.contracts import (
    BlockingReason,
    CalculationInput,
    CalculationLineage,
    CalculationResult,
    CalculationStatus,
    CalculationWarning,
    InputRequirement,
)
from app.calculations.growth import calculate_pat_growth, calculate_revenue_growth
from app.calculations.margins import calculate_ebitda_margin, calculate_pat_margin
from app.calculations.ratios import calculate_debt_to_equity, calculate_roe
from app.calculations.share_capital import (
    calculate_bank_holding,
    calculate_free_float,
    calculate_post_issue_market_cap_cap,
    calculate_post_issue_market_cap_floor,
    calculate_post_issue_shares,
)
from app.calculations.validation import (
    ValidationIssue,
    ValidationReport,
    build_result,
    validate_inputs,
)
from app.calculations.valuation import calculate_pe_cap_diluted, calculate_pe_floor_diluted

__all__ = [
    "BlockingReason",
    "CalculationInput",
    "CalculationLineage",
    "CalculationResult",
    "CalculationStatus",
    "CalculationWarning",
    "InputRequirement",
    "ValidationIssue",
    "ValidationReport",
    "build_result",
    "calculate_anchor",
    "calculate_bank_holding",
    "calculate_debt_to_equity",
    "calculate_ebitda_margin",
    "calculate_free_float",
    "calculate_pat_growth",
    "calculate_pat_margin",
    "calculate_pe_cap_diluted",
    "calculate_pe_floor_diluted",
    "calculate_post_issue_market_cap_cap",
    "calculate_post_issue_market_cap_floor",
    "calculate_post_issue_shares",
    "calculate_revenue_growth",
    "calculate_roe",
    "validate_inputs",
]
