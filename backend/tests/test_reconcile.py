"""Choosing between sources: agreement, hierarchy, blanks, gaps, dates. No document needed."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from app.extraction.periods import Period, as_at, stub_period
from app.extraction.reconcile import agree, reconcile
from app.extraction.units import Unit
from app.models import DocumentType, ExceptionKind, Severity, ValidationStatus
from tests.factory import AD, ANCHOR, FY25, FY26, NSE, RHP, num, stamp, text, when


def kinds(result):  # type: ignore[no-untyped-def]
    return [f.kind for f in result.findings]


def other_than_missing(result):  # type: ignore[no-untyped-def]
    """Findings that are not just 'a mandatory field is absent' (tests supply few facts)."""
    return [f for f in result.findings if f.kind != ExceptionKind.MISSING_FIELD]


# --------------------------------------------------------------------------- agreement


def test_values_agree_at_the_precision_printed() -> None:
    assert agree(
        num("valuation.pe_cap_reported", "25.4", Unit.TIMES),
        num("valuation.pe_cap_reported", "25.43", Unit.TIMES),
    )
    assert not agree(
        num("valuation.pe_cap_reported", "25.41", Unit.TIMES),
        num("valuation.pe_cap_reported", "25.43", Unit.TIMES),
    )


def test_money_in_different_units_is_compared_in_crore() -> None:
    million = num("fin.pat", "234.50", Unit.INR_MILLION, period=FY26)
    crore = num("fin.pat", "23.45", Unit.INR_CRORE, period=FY26)
    assert agree(million, crore)
    assert not agree(million, num("fin.pat", "23.50", Unit.INR_CRORE, period=FY26))


def test_text_agrees_regardless_of_case_punctuation_and_abbreviation() -> None:
    assert agree(
        text("issuer.name", "EXAMPLE OPTICS LIMITED"),
        text("issuer.name", "Example Optics Ltd."),
    )
    assert not agree(
        text("issuer.name", "Example Optics Limited"),
        text("issuer.name", "Example Optics Private Limited"),
    )


def test_non_period_dependent_field_ignores_missing_vs_present_period_metadata() -> None:
    unperiodized = num("issue.price_band_low", "475", Unit.INR_PER_SHARE)
    periodized = num(
        "issue.price_band_low",
        "475",
        Unit.INR_PER_SHARE,
        period=FY26,
        document="other.pdf",
    )

    assert agree(unperiodized, periodized)
    result = reconcile([unperiodized, periodized])
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


# --------------------------------------------------------------------------- hierarchy and conflicts


def test_agreeing_sources_give_one_agreed_fact_citing_all() -> None:
    candidates = [
        num("issue.price_band_high", "500.00", Unit.INR_PER_SHARE, AD),
        num("issue.price_band_high", "500", Unit.INR_PER_SHARE, NSE),
    ]
    result = reconcile(candidates)
    fact = next(f for f in result.facts if f.key == "issue.price_band_high")
    assert fact.status == ValidationStatus.VALID
    assert sorted([fact.candidate, *fact.supporting]) == [0, 1]
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


def test_conflicting_explicit_period_starts_need_review_without_splitting_group() -> None:
    candidates = [
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("FY", date(2026, 3, 31), 12, date(2024, 4, 1)),
            page=1,
        ),
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1)),
            page=2,
            document="other.pdf",
        ),
    ]

    result = reconcile(candidates)

    assert len(result.facts) == 1
    fact = result.facts[0]
    assert fact.status == ValidationStatus.NEEDS_REVIEW
    assert fact.supporting == []
    assert {fact.candidate, *fact.competing} == {0, 1}
    conflict = next(f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT)
    assert set(conflict.candidates) == {0, 1}
    assert conflict.data["period_metadata_conflict"] is True
    assert [item["start"] for item in conflict.data["period_metadata"]] == [
        "2024-04-01",
        "2025-04-01",
    ]
    assert "2024-04-01" in conflict.detail and "2025-04-01" in conflict.detail


def test_missing_and_explicit_period_starts_need_review() -> None:
    candidates = [
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("FY", date(2026, 3, 31), 12),
            page=1,
        ),
        num(
            "fin.pat",
            "23.45",
            Unit.INR_CRORE,
            period=Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1)),
            page=2,
            document="other.pdf",
        ),
    ]

    result = reconcile(candidates)

    assert len(result.facts) == 1
    fact = result.facts[0]
    assert fact.status == ValidationStatus.NEEDS_REVIEW
    assert fact.supporting == []
    assert {fact.candidate, *fact.competing} == {0, 1}
    conflict = next(f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT)
    assert [item["start"] for item in conflict.data["period_metadata"]] == [
        None,
        "2025-04-01",
    ]


def test_same_group_fy_end_date_or_duration_mismatch_needs_review() -> None:
    period_pairs = [
        (
            Period("FY", date(2026, 3, 31), 12),
            Period("FY", date(2026, 3, 30), 12),
        ),
        (
            Period("FY", date(2026, 3, 31), 12),
            Period("FY", date(2026, 3, 31), 6),
        ),
    ]

    for first_period, second_period in period_pairs:
        result = reconcile(
            [
                num("fin.pat", "23.45", Unit.INR_CRORE, period=first_period, page=1),
                num(
                    "fin.pat",
                    "23.45",
                    Unit.INR_CRORE,
                    period=second_period,
                    page=2,
                    document="other.pdf",
                ),
            ]
        )

        assert len(result.facts) == 1
        fact = result.facts[0]
        assert fact.status == ValidationStatus.NEEDS_REVIEW
        assert fact.supporting == []
        assert len(fact.competing) == 1
        conflict = next(f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT)
        assert conflict.data["period_metadata_conflict"] is True


def test_identical_complete_period_metadata_still_reconciles_normally() -> None:
    period = Period("FY", date(2026, 3, 31), 12, date(2025, 4, 1))
    candidates = [
        num("fin.pat", "23.45", Unit.INR_CRORE, period=period, page=1),
        num("fin.pat", "23.45", Unit.INR_CRORE, period=period, page=2, document="other.pdf"),
    ]

    result = reconcile(candidates)

    assert len(result.facts) == 1
    assert result.facts[0].status == ValidationStatus.VALID
    assert sorted([result.facts[0].candidate, *result.facts[0].supporting]) == [0, 1]
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


def test_a_conflict_shows_the_most_authoritative_reading_but_needs_review_and_raises_an_exception() -> (
    None
):
    candidates = [
        num("issue.lot_size", "21", Unit.SHARES, AD),
        num("issue.lot_size", "22", Unit.SHARES, RHP),
    ]
    result = reconcile(candidates)
    fact = next(f for f in result.facts if f.key == "issue.lot_size")
    assert candidates[fact.candidate].source_type == RHP  # the RHP outranks an advertisement
    assert fact.status == ValidationStatus.NEEDS_REVIEW  # never silently settled
    conflict = next(f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT)
    assert conflict.severity == Severity.CRITICAL  # a mandatory field
    assert set(conflict.candidates) == {0, 1}
    assert "21" in conflict.detail and "22" in conflict.detail


def test_equal_authority_sources_that_disagree_are_flagged_as_such() -> None:
    candidates = [
        num("issue.price_band_low", "475", Unit.INR_PER_SHARE, AD),
        num("issue.price_band_low", "660", Unit.INR_PER_SHARE, NSE),
    ]
    result = reconcile(candidates)
    conflict = next(f for f in result.findings if f.kind == ExceptionKind.SOURCE_CONFLICT)
    assert conflict.data["same_tier"] is True


def test_the_same_fact_for_different_periods_is_not_a_conflict() -> None:
    candidates = [
        num("fin.pat", "23.45", Unit.INR_CRORE, period=FY26),
        num("fin.pat", "72.75", Unit.INR_CRORE, period=FY25),
    ]
    result = reconcile(candidates)
    assert len([f for f in result.facts if f.key == "fin.pat"]) == 2
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


def test_supported_period_kinds_and_stub_durations_keep_distinct_groups() -> None:
    periods = [
        FY26,
        stub_period(date(2026, 6, 30), start=date(2026, 4, 1)),
        stub_period(date(2026, 9, 30), start=date(2026, 4, 1)),
        as_at(date(2026, 3, 31)),
    ]
    candidates = [
        num("fin.pat", str(index + 1), Unit.INR_CRORE, period=period)
        for index, period in enumerate(periods)
    ]

    result = reconcile(candidates)

    assert len([fact for fact in result.facts if fact.key == "fin.pat"]) == len(periods)
    assert all(fact.status == ValidationStatus.VALID for fact in result.facts)
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


def test_different_companies_with_similar_names_stay_separate_entities() -> None:
    candidates = [
        num(
            "issue.selling_shareholder_shares",
            "1500000",
            Unit.SHARES,
            entity="Northwind Holdings Private Limited",
        ),
        num(
            "issue.selling_shareholder_shares",
            "1200000",
            Unit.SHARES,
            entity="Northwind Holdings Pte. Ltd.",
        ),
    ]
    result = reconcile(candidates)
    assert len(result.facts) == 2
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(result)


def test_ltd_and_limited_are_the_same_entity_across_documents() -> None:
    candidates = [
        num(
            "peer.pe",
            "45.67",
            Unit.TIMES,
            RHP,
            entity="Northwind Systems Limited",
        ),
        num("peer.pe", "45.67", Unit.TIMES, RHP, entity="NORTHWIND SYSTEMS LTD."),
    ]
    result = reconcile(candidates)
    assert len(result.facts) == 1 and result.facts[0].supporting


def test_list_fields_compare_names_as_sets() -> None:
    same = [
        text("issue.lead_managers", "Alpha Capital Limited", RHP),
        text("issue.lead_managers", "Beta Securities Limited", RHP),
        text("issue.lead_managers", "Beta Securities Ltd.", NSE),
        text("issue.lead_managers", "Alpha Capital Ltd", NSE),
    ]
    assert ExceptionKind.SOURCE_CONFLICT not in kinds(reconcile(same))
    different = [
        text("issue.lead_managers", "Alpha Capital Limited", RHP),
        text("issue.lead_managers", "Other Capital Limited", NSE),
    ]
    assert ExceptionKind.SOURCE_CONFLICT in kinds(reconcile(different))


def test_each_documents_own_print_time_is_never_compared_with_anothers() -> None:
    candidates = [
        stamp(datetime(2026, 10, 15, 12, 25), NSE, "nse.pdf"),
        stamp(datetime(2026, 10, 16, 14, 15), DocumentType.RATING_RATIONALE, "rating.pdf"),
    ]
    result = reconcile(candidates)
    assert len(result.facts) == 2 and not other_than_missing(result)


# --------------------------------------------------------------------------- blanks and gaps


def test_a_blank_with_no_other_source_is_a_placeholder_exception_not_a_value() -> None:
    blank = num(
        "issue.price_band_low",
        "[blank]",
        Unit.INR_PER_SHARE,
        RHP,
        status=ValidationStatus.PLACEHOLDER,
    )
    result = reconcile([blank])
    assert not [f for f in result.facts if f.key == "issue.price_band_low"]
    placeholder = next(f for f in result.findings if f.kind == ExceptionKind.PLACEHOLDER)
    assert placeholder.severity == Severity.BLOCKING  # mandatory and nothing else states it


def test_a_blank_is_forgiven_when_another_source_states_the_value() -> None:
    blank = num(
        "issue.price_band_low",
        "[blank]",
        Unit.INR_PER_SHARE,
        RHP,
        status=ValidationStatus.PLACEHOLDER,
    )
    value = num("issue.price_band_low", "475", Unit.INR_PER_SHARE, AD)
    result = reconcile([blank, value])
    fact = next(f for f in result.facts if f.key == "issue.price_band_low")
    assert candidates_of(result, [blank, value], fact).value == 475
    assert ExceptionKind.PLACEHOLDER not in kinds(result)


def candidates_of(result, candidates, fact):  # type: ignore[no-untyped-def]
    return candidates[fact.candidate]


def test_missing_mandatory_fields_are_reported_with_the_reason() -> None:
    present = [text("issuer.name", "Example Limited")]
    result = reconcile(present, uploaded_types={RHP})
    missing = [f for f in result.findings if f.kind == ExceptionKind.MISSING_FIELD]
    keys = {f.field_key for f in missing}
    assert "issue.lot_size" in keys  # looked for in an uploaded RHP and not found
    assert "rating.long_term" in keys
    rating = next(f for f in missing if f.field_key == "rating.long_term")
    assert rating.data["no_document"] is True and "rating_rationale" in rating.detail
    lot = next(f for f in missing if f.field_key == "issue.lot_size")
    assert lot.data["no_document"] is False


def test_a_missing_year_is_named_when_other_years_were_found() -> None:
    candidates = [
        num("fin.revenue_from_operations", "1234.56", Unit.INR_MILLION, RHP, period=FY26),
        num("fin.revenue_from_operations", "1543.21", Unit.INR_MILLION, RHP, period=FY25),
        num("fin.pat", "234.50", Unit.INR_MILLION, RHP, period=FY26),
    ]
    result = reconcile(candidates, uploaded_types={RHP})
    gaps = [
        f
        for f in result.findings
        if f.field_key == "fin.pat" and f.kind == ExceptionKind.MISSING_FIELD
    ]
    assert [g.data["period"] for g in gaps] == ["FY2025"]


# --------------------------------------------------------------------------- confidence and dates


def test_low_ocr_confidence_on_a_chosen_reading_is_flagged() -> None:
    result = reconcile([num("issue.lot_size", "21", Unit.SHARES, AD, confidence=0.71)])
    low = next(f for f in result.findings if f.kind == ExceptionKind.LOW_CONFIDENCE)
    assert "71%" in low.detail
    assert not [
        f
        for f in reconcile([num("issue.lot_size", "21", Unit.SHARES, AD, confidence=0.97)]).findings
        if f.kind == ExceptionKind.LOW_CONFIDENCE
    ]


def test_dates_must_tell_a_possible_story() -> None:
    ok = [
        when("issue.rhp_date", date(2026, 10, 10)),
        when("issue.date_anchor", date(2026, 10, 14)),
        when("issue.date_open", date(2026, 10, 15)),
        when("issue.date_close", date(2026, 10, 19)),
    ]
    assert ExceptionKind.CHRONOLOGY not in kinds(reconcile(ok))
    bad = [*ok[:3], when("issue.date_close", date(2026, 10, 12))]
    result = reconcile(bad)
    assert ExceptionKind.CHRONOLOGY in kinds(result)
    assert (
        "bid opening date is after bid closing date"
        in next(f.title for f in result.findings if f.kind == ExceptionKind.CHRONOLOGY).lower()
    )


def test_anchor_letter_dated_after_bidding_opened_is_critical() -> None:
    candidates = [
        when("issue.date_open", date(2026, 10, 15)),
        when("anchor.date", date(2026, 10, 16), ANCHOR),
    ]
    assert any(
        f.severity == Severity.CRITICAL
        for f in reconcile(candidates).findings
        if f.kind == ExceptionKind.CHRONOLOGY
    )


def test_stale_snapshots_are_flagged_only_when_an_appraisal_time_is_set() -> None:
    old = stamp(datetime(2026, 10, 15, 12, 25), NSE, "nse.pdf")
    assert not other_than_missing(reconcile([old]))  # no appraisal time: nothing to compare with
    now = datetime(2026, 10, 17, 9, 0)
    stale = reconcile([old], as_of=now, max_snapshot_age=timedelta(hours=24))
    assert ExceptionKind.STALE_DATA in kinds(stale)
    assert not other_than_missing(reconcile([old], as_of=datetime(2026, 10, 15, 18, 0)))
    future = reconcile([stamp(datetime(2026, 10, 20, 9, 0), NSE, "n.pdf")], as_of=now)
    assert ExceptionKind.CHRONOLOGY in kinds(future)


def test_a_draft_policy_reading_always_needs_review() -> None:
    draft = num(
        "policy.mainboard.free_float_min_pct",
        "10",
        Unit.PERCENT,
        DocumentType.INVESTMENT_POLICY,
        status=ValidationStatus.NEEDS_REVIEW,
    )
    fact = next(
        f for f in reconcile([draft]).facts if f.key == "policy.mainboard.free_float_min_pct"
    )
    assert fact.status == ValidationStatus.NEEDS_REVIEW
