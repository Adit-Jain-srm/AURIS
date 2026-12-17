from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.calculations.contracts import CalculationStatus
from app.calculations.service import run_calculations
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


def test_growth_with_more_than_two_periods_blocks_instead_of_selecting_latest() -> None:
    session, engine = _session()
    try:
        run = Run(status=RunStatus.CREATED, thread_id=str(uuid.uuid4()), document_ids=[])
        session.add(run)
        session.flush()
        for year in (2024, 2025, 2026):
            value = str(year)
            session.add(
                ExtractedField(
                    run_id=run.id,
                    field_key="fin.revenue_from_operations",
                    role=FieldRole.CANONICAL,
                    raw_value=value,
                    value_decimal=Decimal(value),
                    value_decimal_exact=value,
                    original_value=Decimal(value),
                    original_value_exact=value,
                    original_unit="INR_crore",
                    normalized_unit="INR_crore",
                    period=f"FY{year}",
                    period_end=date(year, 3, 31),
                    period_months=12,
                    method=ExtractionMethod.NATIVE_TEXT,
                    validation_status=ValidationStatus.VALID,
                )
            )
        session.flush()
        result = next(
            r
            for r in run_calculations(session, run.id)
            if r.metric_key == "financial.revenue_growth"
        )
        assert result.status == CalculationStatus.BLOCKED
        assert len(result.inputs) == 3
        assert any(
            issue.reason.value == "period_incompatible" for issue in result.validation_issues
        )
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
