"""Deterministic evaluator tests; every executable policy definition is synthetic."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.extraction.units import Unit
from app.models import PolicyOutcome
from app.policy.evaluation import (
    EvaluationReason,
    EvaluationRequest,
    FactReference,
    HoldingPercentageReading,
    InputLineage,
    MarketCapReading,
    MetricReference,
    RatingReading,
    UnresolvedReading,
    evaluate_rule,
)
from app.policy.registry import Eligibility, PolicyRegistry, TrustedApproval
from app.policy.snapshot_contracts import SealReference

_AS_OF = date(2026, 5, 2)
_STAMP = datetime(2026, 5, 3, tzinfo=UTC)
_DRAFTS = Path(__file__).resolve().parents[1] / "policy_registry" / "drafts.json"


def _registry(settings, *, trusted=True):
    source = json.dumps(
        {
            "schema_version": "auris.policy-registry/1",
            "policy_document": {"document_id": "synthetic", "version": "test", "sha256": "a" * 64},
            "rules": [
                {
                    "rule_id": "TEST",
                    "rule_version": "test-1",
                    "name": "Synthetic comparison",
                    "description": "Not a production definition",
                    "evaluator": settings["evaluator"],
                    "status": "approved",
                    "settings": settings,
                    "scope": {
                        "segment": "mainboard",
                        "stage": "appraisal",
                        "effective_from": "2026-04-01",
                        "effective_until": "2026-06-01",
                    },
                    "requirement": "mandatory",
                    "clause": {"reference": "Synthetic clause", "evidence_refs": ["clause"]},
                    "approval": {
                        "approver_id": "test-only",
                        "reference": "test-only",
                        "approved_at": "2026-04-01T00:00:00Z",
                    },
                }
            ],
        }
    )
    registry = PolicyRegistry.from_json(source)
    if not trusted:
        return registry
    (bundle,) = registry.bundles
    (rule,) = bundle.definition.rules
    return PolicyRegistry.from_json(
        source,
        trusted_approvals=(
            TrustedApproval(
                bundle.content_hash,
                bundle.definition.policy_document,
                rule.rule_id,
                rule.rule_version,
                rule.approval,
            ),
        ),
    )


def _request(reading=None, **changes):
    return EvaluationRequest.model_validate(
        {
            **{
                "rule_id": "TEST",
                "as_of": _AS_OF,
                "evaluated_at": _STAMP,
                "segment": "mainboard",
                "stage": "appraisal",
                "reading": reading,
            },
            **changes,
        }
    )


@pytest.fixture
def lineage():
    snapshot = SealReference(record_id=UUID(int=2), sha256="b" * 64)
    return InputLineage(
        generation=SealReference(record_id=UUID(int=1), sha256="a" * 64),
        snapshot=snapshot,
        as_of=_AS_OF,
        records=(
            FactReference(fact_id=UUID(int=3), field_key="test.fact"),
            MetricReference(
                metric_id=UUID(int=4),
                metric_key="test.metric",
                revision=2,
                snapshot_hash="c" * 64,
                resolution_snapshot=snapshot,
            ),
        ),
        evidence_ids=("fact-evidence", "second-evidence", "scale-table"),
    )


@pytest.fixture
def cap_settings():
    return {
        "evaluator": "market_cap",
        "operator": "gte",
        "threshold": "12.35",
        "unit": "INR_crore",
        "precision": {"basis": "unrounded"},
        "price_basis": "band_cap",
    }


def _cap(lineage, value=Decimal("12.35"), **changes):
    return MarketCapReading.model_validate(
        {
            **{
                "evaluator": "market_cap",
                "value": value,
                "unit": Unit.INR_CRORE,
                "value_basis": "unrounded",
                "price_basis": "band_cap",
                "lineage": lineage,
            },
            **changes,
        }
    )


def test_shipped_drafts_never_compare():
    registry = PolicyRegistry.from_json(_DRAFTS.read_text(encoding="utf-8"))
    (bundle,) = registry.bundles
    for rule in bundle.definition.rules:
        result = evaluate_rule(registry, _request(rule_id=rule.rule_id))
        assert result.selection == Eligibility.NOT_APPROVED
        assert result.outcome == PolicyOutcome.MANUAL_REVIEW
        assert result.rule_version == rule.rule_version
        assert result.evaluator == rule.evaluator
        assert result.threshold is None and result.live_eligible is False


@pytest.mark.parametrize(
    ("change", "trusted", "selection", "applicability", "outcome"),
    [
        ({}, False, Eligibility.NOT_APPROVED, "undetermined", PolicyOutcome.MANUAL_REVIEW),
        ({"segment": "sme"}, True, Eligibility.NOT_APPLICABLE, "not_applicable", None),
        (
            {"as_of": date(2026, 6, 1)},
            True,
            Eligibility.OUT_OF_EFFECTIVE_DATE,
            "undetermined",
            PolicyOutcome.MANUAL_REVIEW,
        ),
        (
            {"segment": None},
            True,
            Eligibility.INCOMPLETE,
            "undetermined",
            PolicyOutcome.MANUAL_REVIEW,
        ),
        (
            {"rule_id": "UNKNOWN"},
            True,
            Eligibility.UNKNOWN_RULE,
            "undetermined",
            PolicyOutcome.MANUAL_REVIEW,
        ),
    ],
)
def test_registry_selection_controls_applicability(
    cap_settings, lineage, change, trusted, selection, applicability, outcome
):
    result = evaluate_rule(
        _registry(cap_settings, trusted=trusted), _request(_cap(lineage), **change)
    )
    assert result.selection == selection
    assert result.applicability == applicability
    assert result.outcome == outcome
    assert result.explanation == f"Registry selection is {selection.value}."
    assert result.compared_value is None and not result.live_eligible


@pytest.mark.parametrize(
    "state", ["missing", "blocked", "ambiguous", "stale", "unsupported", "conflicting"]
)
def test_unresolved_readings_cannot_pass(state, cap_settings, lineage):
    reading = UnresolvedReading(
        evaluator="unresolved",
        state=state,
        detail="Upstream resolution could not use this reading",
        lineage=lineage,
    )
    result = evaluate_rule(_registry(cap_settings), _request(reading))
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert result.reason == f"input_{state}"
    assert result.reading == reading


@pytest.mark.parametrize(
    "value", [True, 12.5, Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")]
)
def test_reject_unusable_numeric_types(value, lineage):
    with pytest.raises(ValidationError):
        _cap(lineage, value)


@pytest.mark.parametrize(
    ("operator", "outcome"), [("gt", PolicyOutcome.FAIL), ("gte", PolicyOutcome.PASS)]
)
def test_exact_threshold_and_lineage(operator, outcome, cap_settings, lineage):
    amount = Decimal("876543210.12345678901234567890123456789")
    settings = {**cap_settings, "operator": operator, "threshold": str(amount)}
    reading = _cap(lineage, amount)
    with localcontext() as ctx:
        ctx.prec = 1
        result = evaluate_rule(_registry(settings), _request(reading))
    assert result.outcome == outcome
    assert result.actual == result.compared_value == result.threshold == amount
    assert result.reading == reading
    assert result.evaluated_at == _STAMP and result.as_of == _AS_OF
    assert result.evaluator_version == "1"
    assert result.clause is not None and result.clause.evidence_refs == ("clause",)
    assert result.rule_version == "test-1" and result.unit == Unit.INR_CRORE
    assert not result.live_eligible


def test_round_half_up_uses_approved_scale_without_rounding_policy_threshold(cap_settings, lineage):
    settings = {**cap_settings, "precision": {"basis": "round_half_up", "decimal_places": 2}}
    with localcontext() as ctx:
        ctx.prec = 1
        result = evaluate_rule(_registry(settings), _request(_cap(lineage, Decimal("12.345"))))
    assert result.outcome == PolicyOutcome.PASS
    assert result.actual == Decimal("12.345")
    assert result.compared_value == result.threshold == Decimal("12.35")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"unit": Unit.INR}, EvaluationReason.UNIT_MISMATCH),
        ({"price_basis": "band_floor"}, EvaluationReason.DEFINITION_MISMATCH),
        ({"price_basis": "final_issue_price"}, EvaluationReason.DEFINITION_MISMATCH),
        ({"value_basis": "as_reported"}, EvaluationReason.PRECISION_UNSUPPORTED),
        ({"value": Decimal("-1")}, EvaluationReason.OUT_OF_RANGE),
    ],
)
def test_cap_rejects_wrong_source_semantics(changes, reason, cap_settings, lineage):
    reading = MarketCapReading.model_validate({**_cap(lineage).model_dump(), **changes})
    result = evaluate_rule(_registry(cap_settings), _request(reading))
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW and result.reason == reason


@pytest.mark.parametrize(
    ("evaluator", "operator", "outcome"),
    [
        ("free_float", "gte", PolicyOutcome.PASS),
        ("bank_holding", "lt", PolicyOutcome.FAIL),
        ("bank_holding", "lte", PolicyOutcome.PASS),
    ],
)
def test_pre_resolved_percentages_use_explicit_definitions_and_operators(
    evaluator, operator, outcome, lineage
):
    holding_key = (
        "public_holding_definition_ref" if evaluator == "free_float" else "holding_definition_ref"
    )
    settings = {
        "evaluator": evaluator,
        "operator": operator,
        "threshold": "7.25",
        "unit": "percent",
        "precision": {"basis": "as_reported"},
        holding_key: "test eligible holdings",
        "denominator_definition_ref": "test denominator",
    }
    reading = HoldingPercentageReading(
        evaluator=evaluator,
        value=Decimal("7.25"),
        unit=Unit.PERCENT,
        value_basis="as_reported",
        holding_definition_ref="test eligible holdings",
        denominator_definition_ref="test denominator",
        denominator_value=Decimal("180"),
        denominator_unit=Unit.SHARES,
        lineage=lineage,
        denominator_lineage=lineage,
    )
    registry = _registry(settings)
    result = evaluate_rule(registry, _request(reading))
    assert result.outcome == outcome and result.actual == Decimal("7.25")
    assert result.reading == reading
    for updates, reason in (
        ({"denominator_value": Decimal("0")}, EvaluationReason.ZERO_DENOMINATOR),
        ({"denominator_unit": Unit.TEXT}, EvaluationReason.UNIT_MISMATCH),
        ({"denominator_value": Decimal("-1")}, EvaluationReason.NEGATIVE_DENOMINATOR),
        ({"denominator_definition_ref": "some other base"}, EvaluationReason.DEFINITION_MISMATCH),
        (
            {
                "denominator_lineage": InputLineage.model_validate(
                    {**lineage.model_dump(), "snapshot": None, "records": (lineage.records[0],)}
                )
            },
            EvaluationReason.DEFINITION_MISMATCH,
        ),
    ):
        changed = HoldingPercentageReading.model_validate({**reading.model_dump(), **updates})
        blocked = evaluate_rule(registry, _request(changed))
        assert blocked.outcome == PolicyOutcome.MANUAL_REVIEW and blocked.reason == reason


@pytest.mark.parametrize("metric_backed", [False, True])
def test_valid_fact_and_metric_lineage_round_trip(lineage, metric_backed):
    if not metric_backed:
        lineage = InputLineage.model_validate(
            {**lineage.model_dump(), "snapshot": None, "records": (lineage.records[0],)}
        )
    else:
        metric = lineage.records[1]
        assert metric.resolution_snapshot == lineage.snapshot
        assert metric.snapshot_hash != lineage.snapshot.sha256  # Different digest domains.
    assert InputLineage.model_validate_json(lineage.model_dump_json()) == lineage


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("duplicate_fact", "duplicate lineage record"),
        ("duplicate_metric", "duplicate lineage record"),
        ("duplicate_evidence", "duplicate lineage evidence"),
        ("no_snapshot", "requires a PCE snapshot seal"),
        ("wrong_snapshot_id", "does not match the lineage snapshot seal"),
        ("wrong_snapshot_hash", "does not match the lineage snapshot seal"),
    ],
)
def test_lineage_rejects_malformed_references(lineage, case, message):
    fact, metric = lineage.records
    changes = {
        "duplicate_fact": {
            "records": (fact, metric, fact.model_copy(update={"field_key": "different.key"}))
        },
        "duplicate_metric": {"records": (fact, metric, metric.model_copy(update={"revision": 3}))},
        "duplicate_evidence": {"evidence_ids": ("same", "same")},
        "no_snapshot": {"snapshot": None},
        "wrong_snapshot_id": {
            "snapshot": SealReference(record_id=UUID(int=99), sha256=lineage.snapshot.sha256)
        },
        "wrong_snapshot_hash": {
            "snapshot": SealReference(record_id=lineage.snapshot.record_id, sha256="c" * 64)
        },
    }
    with pytest.raises(ValidationError, match=message):
        InputLineage.model_validate({**lineage.model_dump(), **changes[case]})


def _rating_registry():
    return _registry(
        {
            "evaluator": "credit_rating",
            "operator": "gte",
            "threshold": "Y",
            "rating_scale_ref": "synthetic scale",
            "accepted_outlooks": ["neutral"],
            "max_age_days": 2,
        }
    )


@pytest.fixture
def rating_reading(lineage):
    return RatingReading(
        evaluator="credit_rating",
        grade="A",
        outlook="neutral",
        agency="test agency",
        observed_on=date(2026, 4, 30),
        scale_ref="synthetic scale",
        weakest_to_strongest=("Y", "A", "Z"),
        scale_evidence_ids=("scale-table",),
        lineage=lineage,
    )


@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ({}, EvaluationReason.RATING_SCALE_UNVERIFIED),
        ({"weakest_to_strongest": ("Z", "A", "Y")}, EvaluationReason.RATING_SCALE_UNVERIFIED),
        ({"outlook": "negative"}, EvaluationReason.RATING_SCALE_UNVERIFIED),
        ({"observed_on": date(2026, 4, 29)}, EvaluationReason.INPUT_STALE),
        ({"observed_on": date(2026, 5, 3)}, EvaluationReason.INPUT_UNSUPPORTED),
        ({"scale_ref": "other"}, EvaluationReason.DEFINITION_MISMATCH),
    ],
)
def test_rating_requires_more_than_a_matching_scale_name_and_supplied_order(
    rating_reading, updates, reason
):
    reading = RatingReading.model_validate({**rating_reading.model_dump(), **updates})
    result = evaluate_rule(_rating_registry(), _request(reading))
    assert result.selection == Eligibility.ELIGIBLE
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW and result.reason == reason
    assert result.reading == reading
    assert result.reading.scale_evidence_ids == ("scale-table",)
    assert result.actual == "A" and result.threshold == "Y"


@pytest.mark.parametrize(
    ("evidence_ids", "message"),
    [
        (("scale-table", "scale-table"), "duplicate rating-scale evidence"),
        (("not-in-lineage",), "included in the reading lineage"),
        ((), "at least 1 item"),
    ],
)
def test_rating_scale_evidence_must_be_declared_unique_and_in_lineage(
    rating_reading, evidence_ids, message
):
    with pytest.raises(ValidationError, match=message):
        RatingReading.model_validate(
            {**rating_reading.model_dump(), "scale_evidence_ids": evidence_ids}
        )


@pytest.mark.parametrize("state", ["ambiguous", "conflicting"])
def test_unresolved_agency_readings_are_retained_without_choosing_an_agency(lineage, state):
    reading = UnresolvedReading(
        evaluator="unresolved",
        state=state,
        detail="Agency readings cannot be resolved under the approved policy",
        lineage=lineage,
    )
    result = evaluate_rule(_rating_registry(), _request(reading))
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert result.reason == f"input_{state}"
    assert result.reading == reading


@pytest.fixture(
    params=[
        {
            "evaluator": "profitability",
            "operator": "gte",
            "threshold": 4,
            "unit": "count",
            "profit_measure": "pat",
            "accounting_basis": "standalone",
            "period_basis": "full_fiscal_years",
            "profit_definition_ref": "test profit",
        },
        {
            "evaluator": "concentration",
            "operator": "lte",
            "threshold": "8",
            "unit": "INR_crore",
            "precision": {"basis": "unrounded"},
            "exposure_scope": "group",
            "exposure_definition_ref": "test exposure",
        },
        {
            "evaluator": "stop_loss",
            "operator": "gte",
            "threshold": "-3",
            "unit": "percent",
            "precision": {"basis": "unrounded"},
            "acquisition_price_definition_ref": "test entry",
            "market_price_source_ref": "test quote",
        },
        {
            "evaluator": "exposure_limit",
            "operator": "lte",
            "threshold": "8",
            "unit": "percent",
            "precision": {"basis": "unrounded"},
            "exposure_scope": "aggregate",
            "exposure_definition_ref": "test exposure",
            "limit_base_ref": "test limit base",
        },
    ],
)
def incomplete_settings(request):
    return request.param


def test_partial_registry_settings_do_not_authorize_guessed_semantics(incomplete_settings, lineage):
    result = evaluate_rule(_registry(incomplete_settings), _request(_cap(lineage)))
    assert result.selection == Eligibility.ELIGIBLE
    assert result.applicability == "applicable"
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert result.reason == EvaluationReason.UNSPECIFIED_POLICY_SEMANTICS
    assert result.compared_value is None and not result.live_eligible


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (None, EvaluationReason.INPUT_MISSING),
        ("missing", EvaluationReason.INPUT_MISSING),
        ("ambiguous", EvaluationReason.INPUT_AMBIGUOUS),
        ("conflicting", EvaluationReason.INPUT_CONFLICTING),
        ("stale", EvaluationReason.INPUT_STALE),
        ("blocked", EvaluationReason.INPUT_BLOCKED),
        ("unsupported", EvaluationReason.INPUT_UNSUPPORTED),
    ],
)
def test_input_reason_takes_precedence_over_incomplete_policy(incomplete_settings, state, reason):
    reading = (
        UnresolvedReading(evaluator="unresolved", state=state, detail=f"Input is {state}.")
        if state is not None
        else None
    )
    result = evaluate_rule(_registry(incomplete_settings), _request(reading))
    assert result.selection == Eligibility.ELIGIBLE
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert result.reason == reason
    assert result.explanation == (
        reading.detail if reading else "No resolved reading was supplied."
    )
    assert result.reading == reading
    assert result.compared_value is None and not result.live_eligible


def test_ready_measurement_from_another_appraisal_date_is_not_usable(cap_settings, lineage):
    reading = _cap(lineage.model_copy(update={"as_of": date(2026, 5, 1)}))
    result = evaluate_rule(_registry(cap_settings), _request(reading))
    assert result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert result.reason == EvaluationReason.INPUT_STALE


def test_incompatible_settings_are_rejected_by_existing_registry(cap_settings):
    with pytest.raises(ValidationError):
        _registry({**cap_settings, "operator": "lt"})
