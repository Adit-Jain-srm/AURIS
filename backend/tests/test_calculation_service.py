from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.calculations.contracts import CalculationStatus, CalculationWarning
from app.calculations.service import PeriodChoice, run_calculations
from app.db import Base, make_engine
from app.models import (
    Confidentiality,
    Document,
    DocumentType,
    Evidence,
    EvidenceOrigin,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    Run,
    RunStatus,
    ValidationStatus,
)


def _session() -> tuple[Session, object]:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False), engine


def test_run_service_returns_all_calculations_as_structured_blocks_when_facts_missing() -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        results = run_calculations(session, run.id)
        assert len(results) == 15
        assert all(result.status == CalculationStatus.BLOCKED for result in results)
        assert all(result.blocking_reasons for result in results)
        assert {result.metric_key for result in results} >= {
            "financial.revenue_growth",
            "financial.pat_growth",
            "financial.roe_average_equity",
            "financial.debt_to_equity",
            "capital.post_issue_shares",
            "anchor.allocation_crore",
            "anchor.largest_allocation_pct",
            "holding.free_float_pct",
            "holding.bank_post_issue_pct",
            "valuation.post_issue_market_cap_floor",
            "valuation.post_issue_market_cap_cap",
            "valuation.pe_floor_diluted",
            "valuation.pe_cap_diluted",
        }
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_legacy_numeric_only_fact_is_blocked_instead_of_used_as_exact_input() -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        session.add(
            ExtractedField(
                run_id=run.id,
                field_key="fin.revenue_from_operations",
                role=FieldRole.CANONICAL,
                raw_value="1.23",
                value_decimal=Decimal("1.23"),
                value_decimal_exact=None,
                original_value=Decimal("1.23"),
                original_value_exact=None,
                original_unit="INR_crore",
                normalized_unit="INR_crore",
                period="FY2025",
                period_end=date(2025, 3, 31),
                period_months=12,
                method=ExtractionMethod.NATIVE_TEXT,
                validation_status=ValidationStatus.VALID,
                evidence_id=None,
            )
        )
        session.flush()
        result = next(
            r
            for r in run_calculations(session, run.id)
            if r.metric_key == "financial.revenue_growth"
        )
        assert result.status == CalculationStatus.BLOCKED
        assert any(
            "exact extracted Decimal text is unavailable" in (issue.detail or "")
            for issue in result.validation_issues
        )
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("normalized_exact", "original_exact"),
    [
        ("NaN", "1"),
        ("sNaN", "1"),
        ("Infinity", "1"),
        ("1", "sNaN"),
        ("1", "-Infinity"),
    ],
)
def test_nonfinite_exact_extracted_values_become_structured_blocks(
    normalized_exact: str, original_exact: str
) -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        session.add(
            ExtractedField(
                run_id=run.id,
                field_key="fin.revenue_from_operations",
                role=FieldRole.CANONICAL,
                raw_value=normalized_exact,
                value_decimal=None,
                value_decimal_exact=normalized_exact,
                original_value=Decimal("1"),
                original_value_exact=original_exact,
                original_unit="INR_crore",
                normalized_unit="INR_crore",
                period="FY2025",
                period_end=date(2025, 3, 31),
                period_months=12,
                method=ExtractionMethod.NATIVE_TEXT,
                validation_status=ValidationStatus.VALID,
                evidence_id=None,
            )
        )
        session.flush()
        result = next(
            r
            for r in run_calculations(session, run.id)
            if r.metric_key == "financial.revenue_growth"
        )
        assert result.status == CalculationStatus.BLOCKED
        assert result.value is None
        assert any(issue.reason.value == "invalid_fact" for issue in result.validation_issues)
        assert any(
            normalized_exact in (issue.detail or "") or original_exact in (issue.detail or "")
            for issue in result.validation_issues
        )
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


_DOC_ID = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
_DOC_HASH = "b" * 64
_COUNTER = {"n": 0}


def _fact(
    session: Session,
    run_id: uuid.UUID,
    key: str,
    value: str,
    period: str,
    end: date,
    months: int | None,
) -> None:
    """One valid, evidence-backed canonical fact (so only period selection decides the result)."""
    if session.get(Document, _DOC_ID) is None:
        session.add(
            Document(
                id=_DOC_ID,
                filename="synthetic-rhp.pdf",
                doc_type=DocumentType.RHP,
                classification_method="manual",
                content_type="application/pdf",
                size_bytes=1,
                sha256=_DOC_HASH,
                confidentiality=Confidentiality.PUBLIC,
                is_synthetic=True,
                storage_key="synthetic/rhp.pdf",
            )
        )
        session.flush()
    _COUNTER["n"] += 1
    evidence_id = f"ev_period_{_COUNTER['n']}"
    session.add(
        Evidence(
            id=evidence_id,
            document_id=_DOC_ID,
            document_sha256=_DOC_HASH,
            page_number=1,
            bbox=[0, 0, 1, 1],
            text=value,
            method=ExtractionMethod.NATIVE_TEXT,
            origin=EvidenceOrigin.EXTRACTION,
        )
    )
    session.add(
        ExtractedField(
            run_id=run_id,
            document_id=_DOC_ID,
            field_key=key,
            role=FieldRole.CANONICAL,
            raw_value=value,
            value_decimal=Decimal(value),
            value_decimal_exact=value,
            original_value=Decimal(value),
            original_value_exact=value,
            original_unit="INR_crore",
            normalized_unit="INR_crore",
            period=period,
            period_start=None,  # extraction does not record a year's start date
            period_end=end,
            period_months=months,
            accounting_basis="consolidated_restated",
            evidence_id=evidence_id,
            method=ExtractionMethod.NATIVE_TEXT,
            validation_status=ValidationStatus.VALID,
        )
    )


def _three_years_and_a_stub(session: Session) -> uuid.UUID:
    run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    for year, revenue, pat in ((2024, "100", "10"), (2025, "200", "30"), (2026, "400", "80")):
        _fact(
            session,
            run.id,
            "fin.revenue_from_operations",
            revenue,
            f"FY{year}",
            date(year, 3, 31),
            12,
        )
        _fact(session, run.id, "fin.pat", pat, f"FY{year}", date(year, 3, 31), 12)
        _fact(session, run.id, "fin.total_income", revenue, f"FY{year}", date(year, 3, 31), 12)
    # A 3-month stub that must never be mixed with the full years.
    _fact(
        session,
        run.id,
        "fin.revenue_from_operations",
        "999",
        "3M_to_2026-06-30",
        date(2026, 6, 30),
        3,
    )
    _fact(session, run.id, "fin.pat", "999", "3M_to_2026-06-30", date(2026, 6, 30), 3)
    _fact(session, run.id, "fin.total_income", "999", "3M_to_2026-06-30", date(2026, 6, 30), 3)
    session.flush()
    return run.id


def _metric(results: tuple, key: str):  # type: ignore[no-untyped-def]
    return next(r for r in results if r.metric_key == key)


def test_growth_defaults_to_the_latest_two_full_years_and_ignores_the_stub() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        results = run_calculations(session, run_id)
        revenue = _metric(results, "financial.revenue_growth")
        assert revenue.status == CalculationStatus.COMPUTED
        assert revenue.value == Decimal("100")  # FY2026 400 vs FY2025 200
        assert {i.period.label for i in revenue.inputs if i.period} == {"FY2025", "FY2026"}
        assert _metric(results, "financial.pat_growth").value == Decimal("166.67")
        assert CalculationWarning.DEFAULT_PERIOD_SELECTED in revenue.warnings
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_margins_use_the_current_year_only() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        margin = _metric(run_calculations(session, run_id), "financial.pat_margin_total_income")
        assert margin.status == CalculationStatus.COMPUTED
        assert margin.value == Decimal("20")  # FY2026: 80 / 400
        assert CalculationWarning.DEFAULT_PERIOD_SELECTED in margin.warnings
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_a_reviewer_can_choose_the_years_and_the_default_note_goes_away() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        results = run_calculations(session, run_id, PeriodChoice(current="FY2025", prior="FY2024"))
        revenue = _metric(results, "financial.revenue_growth")
        assert revenue.value == Decimal("100")  # 200 vs 100
        assert CalculationWarning.DEFAULT_PERIOD_SELECTED not in revenue.warnings
        assert _metric(results, "financial.pat_margin_total_income").value == Decimal(
            "15"
        )  # 30/200
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_a_chosen_year_that_does_not_exist_blocks_instead_of_guessing() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        results = run_calculations(session, run_id, PeriodChoice(current="FY2030", prior="FY2029"))
        assert _metric(results, "financial.revenue_growth").status == CalculationStatus.BLOCKED
        assert (
            _metric(results, "financial.pat_margin_total_income").status
            == CalculationStatus.BLOCKED
        )
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_roe_averages_the_previous_and_current_year_end_equity() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        for end, label, equity in (
            (date(2025, 3, 31), "AS_AT_2025-03-31", "100"),
            (date(2026, 3, 31), "AS_AT_2026-03-31", "300"),
            (date(2026, 6, 30), "AS_AT_2026-06-30", "777"),
        ):
            _fact(session, run_id, "fin.total_equity", equity, label, end, None)
        session.flush()
        roe = _metric(run_calculations(session, run_id), "financial.roe_average_equity")
        assert roe.status == CalculationStatus.COMPUTED
        assert roe.value == Decimal("40")  # FY2026 PAT 80 / ((100 + 300) / 2)
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_debt_to_equity_reads_the_balance_sheet_at_the_current_year_end() -> None:
    session, engine = _session()
    try:
        run_id = _three_years_and_a_stub(session)
        for end, label, equity in (
            (date(2025, 3, 31), "AS_AT_2025-03-31", "500"),
            (date(2026, 3, 31), "AS_AT_2026-03-31", "1000"),
            (date(2026, 6, 30), "AS_AT_2026-06-30", "777"),
        ):
            _fact(session, run_id, "fin.total_equity", equity, label, end, None)
            _fact(session, run_id, "fin.borrowings_long_term", "200", label, end, None)
            _fact(session, run_id, "fin.borrowings_short_term", "100", label, end, None)
        session.flush()
        ratio = _metric(run_calculations(session, run_id), "financial.debt_to_equity")
        assert ratio.status == CalculationStatus.COMPUTED
        assert ratio.value == Decimal("0.3")  # (200 + 100) / 1000 at 31-Mar-2026
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_needs_review_canonical_fact_is_not_used_by_calculation_service() -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        session.add(
            ExtractedField(
                run_id=run.id,
                field_key="fin.revenue_from_operations",
                role=FieldRole.CANONICAL,
                raw_value="10",
                value_decimal=Decimal("10"),
                value_decimal_exact="10",
                original_value=Decimal("10"),
                original_value_exact="10",
                original_unit="INR_crore",
                normalized_unit="INR_crore",
                period="FY2025",
                period_end=date(2025, 3, 31),
                period_months=12,
                method=ExtractionMethod.NATIVE_TEXT,
                validation_status=ValidationStatus.NEEDS_REVIEW,
            )
        )
        session.flush()
        result = next(
            r
            for r in run_calculations(session, run.id)
            if r.metric_key == "financial.revenue_growth"
        )
        assert result.status == CalculationStatus.BLOCKED
        assert any(issue.reason.value == "invalid_fact" for issue in result.validation_issues)
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_service_calculates_and_reconciles_post_issue_share_valuations() -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        document_id = uuid.uuid4()
        document_hash = "a" * 64
        document = Document(
            id=document_id,
            filename="synthetic-rhp.pdf",
            doc_type=DocumentType.RHP,
            classification_method="manual",
            content_type="application/pdf",
            size_bytes=1,
            sha256=document_hash,
            confidentiality=Confidentiality.PUBLIC,
            is_synthetic=True,
            storage_key="synthetic/rhp.pdf",
        )
        session.add_all([run, document])
        session.flush()
        records = (
            ("capital.pre_offer_shares", "1000000", "shares"),
            ("issue.fresh_issue_shares", "200000", "shares"),
            ("capital.post_offer_shares", "1200000", "shares"),
            ("issue.price_band_low", "100", "INR_per_share"),
            ("issue.price_band_high", "110", "INR_per_share"),
        )
        fields = []
        for index, (key, value, unit) in enumerate(records):
            evidence_id = f"ev_calc_{index}"
            session.add(
                Evidence(
                    id=evidence_id,
                    document_id=document_id,
                    document_sha256=document_hash,
                    page_number=1,
                    bbox=[0, 0, 1, 1],
                    text=value,
                    method=ExtractionMethod.NATIVE_TEXT,
                    origin=EvidenceOrigin.EXTRACTION,
                )
            )
            fields.append(
                ExtractedField(
                    run_id=run.id,
                    document_id=document_id,
                    field_key=key,
                    role=FieldRole.CANONICAL,
                    raw_value=value,
                    value_decimal=Decimal(value),
                    value_decimal_exact=value,
                    original_value=Decimal(value),
                    original_value_exact=value,
                    original_unit=unit,
                    normalized_unit=unit,
                    evidence_id=evidence_id,
                    method=ExtractionMethod.NATIVE_TEXT,
                    validation_status=ValidationStatus.VALID,
                    entity="issuer",
                )
            )
        session.add_all(fields)
        session.flush()
        results = {result.metric_key: result for result in run_calculations(session, run.id)}
        assert results["capital.post_issue_shares"].status == CalculationStatus.COMPUTED
        assert results["capital.post_issue_shares"].value == Decimal("1200000")
        assert results["valuation.post_issue_market_cap_floor"].value == Decimal("12.00")
        assert results["valuation.post_issue_market_cap_cap"].value == Decimal("13.20")
        assert len(results["valuation.post_issue_market_cap_floor"].inputs) == 5
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]
