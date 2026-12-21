"""Red flags: each rule, and the states that must never read as clean. Synthetic values only."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.db import Base, make_engine
from app.models import (
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Run,
    RunStatus,
    ValidationStatus,
)
from app.review.red_flags import Check, red_flags

REVENUE = "fin.revenue_from_operations"
PAT = "fin.pat"
CASH = "fin.operating_cash_flow"
RECEIVABLES = "fin.trade_receivables"
LONG = "fin.borrowings_long_term"
SHORT = "fin.borrowings_short_term"


def _session() -> tuple[Session, uuid.UUID]:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    return session, run.id


def _fact(
    session: Session, run_id: uuid.UUID, key: str, period: str, value: str,
    *, entity: str | None = None, status: ValidationStatus = ValidationStatus.VALID,
) -> None:  # fmt: skip
    if period.startswith("FY"):
        end = date(int(period[2:]), 3, 31)
    elif period.startswith("AS_AT_"):
        end = date.fromisoformat(period[6:])
    else:
        end = date.fromisoformat(period.split("_to_")[1])
    session.add(
        ExtractedField(
            run_id=run_id,
            field_key=key,
            role=FieldRole.CANONICAL,
            raw_value=value,
            value_decimal=Decimal(value),
            value_decimal_exact=value,
            normalized_unit="INR_crore",
            period=period,
            period_end=end,
            entity=entity,
            method=ExtractionMethod.NATIVE_TEXT,
            validation_status=status,
            page_number=7,
        )
    )
    session.flush()


def _checks(session: Session, run_id: uuid.UUID) -> dict[str, Check]:
    return {check.key: check for check in red_flags(session, run_id)}


def test_profit_with_negative_cash_flow_is_high_and_cites_both_figures() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "70")
    _fact(session, run, CASH, "FY2025", "-130")
    check = _checks(session, run)["cash_conversion"]
    assert (check.status, check.severity) == ("flag", "high")
    assert check.findings == ["FY2025: profit ₹70.00 crore, operating cash flow -₹130.00 crore."]
    assert {(i.field_key, i.page) for i in check.inputs} == {(PAT, 7), (CASH, 7)}
    assert check.question


def test_weak_but_positive_cash_flow_is_only_a_watch() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "100")
    _fact(session, run, CASH, "FY2025", "40")
    check = _checks(session, run)["cash_conversion"]
    assert (check.status, check.severity) == ("flag", "watch")


def test_healthy_cash_flow_is_clear_with_no_question() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "100")
    _fact(session, run, CASH, "FY2025", "90")
    check = _checks(session, run)["cash_conversion"]
    assert (check.status, check.severity, check.question) == ("clear", None, None)


def test_receivables_outpacing_revenue_uses_year_end_balances() -> None:
    session, run = _session()
    for year, revenue, owed in (("2024", "400", "90"), ("2025", "440", "210")):
        _fact(session, run, REVENUE, f"FY{year}", revenue)
        _fact(session, run, RECEIVABLES, f"AS_AT_{year}-03-31", owed)
    check = _checks(session, run)["receivables_growth"]
    assert (check.status, check.severity) == ("flag", "high")
    assert check.findings == ["FY2025: receivables +133.3% while revenue +10.0%."]
    assert len(check.inputs) == 4


def test_a_gap_in_years_is_not_compared() -> None:
    session, run = _session()
    _fact(session, run, REVENUE, "FY2023", "400")
    _fact(session, run, REVENUE, "FY2025", "200")
    check = _checks(session, run)["revenue_decline"]
    assert check.status == "not_checked"
    assert check.reason


def test_borrowings_need_both_long_and_short_term() -> None:
    session, run = _session()
    for year, value in (("2024", "10"), ("2025", "90")):
        _fact(session, run, REVENUE, f"FY{year}", "100")
        _fact(session, run, SHORT, f"AS_AT_{year}-03-31", value)
    assert _checks(session, run)["debt_growth"].status == "not_checked"
    _fact(session, run, LONG, "AS_AT_2024-03-31", "0")
    _fact(session, run, LONG, "AS_AT_2025-03-31", "0")
    assert _checks(session, run)["debt_growth"].status == "flag"


def test_only_a_later_part_year_loss_is_flagged() -> None:
    session, run = _session()
    _fact(session, run, REVENUE, "FY2026", "300")
    _fact(session, run, PAT, "3M_to_2026-06-30", "-17.5")
    check = _checks(session, run)["latest_loss"]
    assert (check.status, check.severity) == ("flag", "high")
    assert check.findings == ["3 months to 30 Jun 2026: loss after tax -₹17.50 crore."]


def test_disagreeing_sources_block_the_check_instead_of_picking_one() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "70")
    _fact(session, run, CASH, "FY2025", "-130")
    _fact(session, run, CASH, "FY2025", "90")
    check = _checks(session, run)["cash_conversion"]
    assert check.status == "not_checked"
    assert check.reason and "disagree" in check.reason


def test_peer_figures_and_blanks_are_ignored() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "70", entity="Peer Limited")
    _fact(session, run, CASH, "FY2025", "-130", status=ValidationStatus.PLACEHOLDER)
    assert all(check.status == "not_checked" for check in red_flags(session, run))


def test_an_unreviewed_input_is_marked_and_flags_come_first() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "70", status=ValidationStatus.NEEDS_REVIEW)
    _fact(session, run, CASH, "FY2025", "-130")
    checks = red_flags(session, run)
    assert checks[0].key == "cash_conversion"
    assert [i.needs_review for i in checks[0].inputs] == [True, False]


def test_a_profit_fall_and_a_swing_to_loss_are_flagged_on_full_years_only() -> None:
    session, run = _session()
    _fact(session, run, PAT, "FY2025", "70")
    _fact(session, run, PAT, "FY2026", "-5")
    _fact(session, run, PAT, "3M_to_2026-06-30", "1")
    check = _checks(session, run)["profit_decline"]
    assert (check.status, check.severity) == ("flag", "high")
    assert check.findings == [
        "FY2026: profit after tax swung to a loss, from ₹70.00 crore to -₹5.00 crore."
    ]


def test_part_year_ratios_and_balance_dates_are_read() -> None:
    session, run = _session()
    _fact(session, run, REVENUE, "FY2026", "400")
    _fact(session, run, PAT, "3M_to_2026-06-30", "10")
    _fact(session, run, CASH, "3M_to_2026-06-30", "-4")
    _fact(session, run, LONG, "AS_AT_2026-03-31", "0")
    _fact(session, run, SHORT, "AS_AT_2026-03-31", "100")
    _fact(session, run, LONG, "AS_AT_2026-06-30", "0")
    _fact(session, run, SHORT, "AS_AT_2026-06-30", "160")
    checks = _checks(session, run)
    assert checks["cash_conversion"].findings[0].startswith("3M to 30 Jun 2026:")
    assert checks["debt_growth"].findings == [
        "as at 30 Jun 2026: total borrowings +60.0% since FY2026."
    ]
    assert {i.statement for i in checks["cash_conversion"].inputs} == {"P&L", "Cash flow"}
