"""Pure, historical policy evaluation over caller-resolved, evidence-backed readings.

The caller owns input resolution and the registry trust boundary. This module neither
authenticates attestations nor establishes that a metric or snapshot is current.
"""

import operator
from datetime import date
from decimal import ROUND_HALF_UP, Context, Decimal, DecimalException, InvalidOperation
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.extraction.units import Unit
from app.models import PolicyOutcome
from app.policy.contracts import (
    BankHoldingSettings,
    Clause,
    ConcentrationSettings,
    Evaluator,
    ExposureLimitSettings,
    FreeFloatSettings,
    MarketCapSettings,
    PolicyContract,
    PolicyDocument,
    Precision,
    ProfitabilitySettings,
    RatingSettings,
    RuleId,
    RuleVersion,
    Segment,
    Sha256,
    Stage,
    StopLossSettings,
    Text,
)
from app.policy.registry import Eligibility, PolicyRegistry
from app.policy.snapshot_contracts import Amount, CalendarDate, Instant, SealReference


class FactReference(PolicyContract):
    kind: Literal["fact"] = "fact"
    fact_id: UUID
    field_key: Text


class MetricReference(PolicyContract):
    kind: Literal["metric"] = "metric"
    metric_id: UUID
    metric_key: Text
    revision: Annotated[int, Field(gt=0)]
    snapshot_hash: Sha256  # FCE calculation input digest, not the PCE resolution seal.
    resolution_snapshot: SealReference


InputReference = Annotated[FactReference | MetricReference, Field(discriminator="kind")]


class InputLineage(PolicyContract):
    generation: SealReference
    snapshot: SealReference | None = None
    as_of: CalendarDate
    records: Annotated[tuple[InputReference, ...], Field(min_length=1)]
    evidence_ids: Annotated[tuple[Text, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def check_references(self) -> "InputLineage":
        identities = {
            (record.kind, record.fact_id if isinstance(record, FactReference) else record.metric_id)
            for record in self.records
        }
        if len(identities) != len(self.records):
            raise ValueError("duplicate lineage record reference")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("duplicate lineage evidence ID")
        for record in self.records:
            if isinstance(record, MetricReference):
                if self.snapshot is None:
                    raise ValueError("metric lineage requires a PCE snapshot seal")
                if record.resolution_snapshot != self.snapshot:
                    raise ValueError("metric reference does not match the lineage snapshot seal")
        return self


class RatingReading(PolicyContract):
    evaluator: Literal["credit_rating"]
    grade: Text
    outlook: Text
    agency: Text
    observed_on: CalendarDate
    scale_ref: Text
    # Preserve the upstream claim for review; the registry does not attest to this ordering.
    weakest_to_strongest: Annotated[tuple[Text, ...], Field(min_length=1)]
    scale_evidence_ids: Annotated[tuple[Text, ...], Field(min_length=1)]
    lineage: InputLineage

    @model_validator(mode="after")
    def check_scale(self) -> "RatingReading":
        if len(set(self.weakest_to_strongest)) != len(self.weakest_to_strongest):
            raise ValueError("ordered rating scale contains duplicate grades")
        references = set(self.scale_evidence_ids)
        if len(references) != len(self.scale_evidence_ids):
            raise ValueError("duplicate rating-scale evidence ID")
        if references - set(self.lineage.evidence_ids):
            raise ValueError("rating-scale evidence IDs must be included in the reading lineage")
        return self


class MarketCapReading(PolicyContract):
    evaluator: Literal["market_cap"]
    value: Amount
    unit: Unit
    value_basis: Literal["as_reported", "unrounded"]
    price_basis: Literal["band_floor", "band_cap", "final_issue_price"]
    lineage: InputLineage


class HoldingPercentageReading(PolicyContract):
    """A resolved percentage, not an instruction to calculate one from share counts."""

    evaluator: Literal["free_float", "bank_holding"]
    value: Amount
    unit: Unit
    value_basis: Literal["as_reported", "unrounded"]
    holding_definition_ref: Text
    denominator_definition_ref: Text
    denominator_value: Amount
    denominator_unit: Unit
    # The resolved reading preserves both the percentage and denominator lineage.
    lineage: InputLineage
    denominator_lineage: InputLineage


class UnresolvedReading(PolicyContract):
    evaluator: Literal["unresolved"]
    state: Literal["missing", "ambiguous", "blocked", "stale", "unsupported", "conflicting"]
    detail: Text
    lineage: InputLineage | None = None


Reading = Annotated[
    RatingReading | MarketCapReading | HoldingPercentageReading | UnresolvedReading,
    Field(discriminator="evaluator"),
]


class EvaluationRequest(PolicyContract):
    rule_id: RuleId
    as_of: CalendarDate
    evaluated_at: Instant
    segment: Segment | None = None
    stage: Stage | None = None
    reading: Reading | None = None


class EvaluationReason(StrEnum):
    RULE_NOT_ELIGIBLE = "rule_not_eligible"
    RULE_NOT_APPLICABLE = "rule_not_applicable"
    UNSPECIFIED_POLICY_SEMANTICS = "unspecified_policy_semantics"
    INPUT_MISSING = "input_missing"
    INPUT_AMBIGUOUS = "input_ambiguous"
    INPUT_BLOCKED = "input_blocked"
    INPUT_STALE = "input_stale"
    INPUT_UNSUPPORTED = "input_unsupported"
    INPUT_CONFLICTING = "input_conflicting"
    DEFINITION_MISMATCH = "definition_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    PRECISION_UNSUPPORTED = "precision_unsupported"
    OUT_OF_RANGE = "out_of_range"
    ZERO_DENOMINATOR = "zero_denominator"
    NEGATIVE_DENOMINATOR = "negative_denominator"
    THRESHOLD_MET = "threshold_met"
    THRESHOLD_NOT_MET = "threshold_not_met"
    OUTLOOK_NOT_ACCEPTED = "outlook_not_accepted"
    RATING_SCALE_UNVERIFIED = "rating_scale_unverified"


class PolicyEvaluation(PolicyContract):
    rule_id: RuleId
    rule_version: RuleVersion | None = None
    evaluator: Evaluator | None = None
    evaluator_version: Literal["1"] | None = None
    registry_bundle_sha256: Sha256 | None = None
    policy_document: PolicyDocument | None = None
    definition_status: Literal["draft", "approved", "retired"] | None = None
    clause: Clause | None = None
    selection: Eligibility
    applicability: Literal["applicable", "not_applicable", "undetermined"]
    outcome: PolicyOutcome | None
    reason: EvaluationReason
    explanation: Text
    threshold: Decimal | int | str | None = None
    actual: Decimal | str | None = None
    compared_value: Decimal | None = None
    unit: Unit | None = None
    operator: Literal["gt", "gte", "lt", "lte"] | None = None
    precision: Precision | None = None
    # Includes exact source values, evidence, fact/metric and generation/snapshot references.
    reading: Reading | None = None
    as_of: date
    evaluated_at: Instant
    segment: Segment | None = None
    stage: Stage | None = None
    live_eligible: Literal[False] = False


class _Decision(PolicyContract):
    outcome: PolicyOutcome
    reason: EvaluationReason
    explanation: Text
    compared_value: Decimal | None = None


def _review(reason: EvaluationReason, explanation: str) -> _Decision:
    return _Decision(outcome=PolicyOutcome.MANUAL_REVIEW, reason=reason, explanation=explanation)


def _compared(passed: bool, explanation: str, value: Decimal | None = None) -> _Decision:
    return _Decision(
        outcome=PolicyOutcome.PASS if passed else PolicyOutcome.FAIL,
        reason=EvaluationReason.THRESHOLD_MET if passed else EvaluationReason.THRESHOLD_NOT_MET,
        explanation=explanation,
        compared_value=value,
    )


def _rating(settings: RatingSettings, reading: RatingReading, as_of: date) -> _Decision:
    if settings.rating_scale_ref != reading.scale_ref:
        return _review(
            EvaluationReason.DEFINITION_MISMATCH, "The approved rating scale is required."
        )
    if reading.observed_on > as_of:
        return _review(EvaluationReason.INPUT_UNSUPPORTED, "The rating postdates the appraisal.")
    if (as_of - reading.observed_on).days > settings.max_age_days:
        return _review(EvaluationReason.INPUT_STALE, "The rating exceeds the approved maximum age.")
    # A policy scale reference and caller-supplied evidence IDs do not attest to approved order.
    return _review(
        EvaluationReason.RATING_SCALE_UNVERIFIED,
        "The registry names the scale but cannot verify its approved grade order or evidence.",
    )


_NumericSettings = MarketCapSettings | FreeFloatSettings | BankHoldingSettings
_NumericReading = MarketCapReading | HoldingPercentageReading


def _numeric(settings: _NumericSettings, reading: _NumericReading) -> _Decision:
    if reading.unit != settings.unit:
        return _review(EvaluationReason.UNIT_MISMATCH, "The input must use the approved unit.")
    if isinstance(reading, MarketCapReading) and isinstance(settings, MarketCapSettings):
        if reading.price_basis != settings.price_basis:
            return _review(
                EvaluationReason.DEFINITION_MISMATCH, "The approved price basis is required."
            )
    elif isinstance(reading, HoldingPercentageReading) and isinstance(
        settings, FreeFloatSettings | BankHoldingSettings
    ):
        holding_ref = (
            settings.public_holding_definition_ref
            if isinstance(settings, FreeFloatSettings)
            else settings.holding_definition_ref
        )
        if (reading.holding_definition_ref, reading.denominator_definition_ref) != (
            holding_ref,
            settings.denominator_definition_ref,
        ) or (reading.lineage.generation, reading.lineage.snapshot) != (
            reading.denominator_lineage.generation,
            reading.denominator_lineage.snapshot,
        ):
            return _review(
                EvaluationReason.DEFINITION_MISMATCH,
                "The percentage and denominator must match the approved definitions and snapshot.",
            )
        if reading.denominator_unit in {Unit.TEXT, Unit.DATE, Unit.DATETIME}:
            return _review(EvaluationReason.UNIT_MISMATCH, "The denominator must be numeric.")
        if reading.denominator_value == 0:
            return _review(EvaluationReason.ZERO_DENOMINATOR, "The denominator is zero.")
        if reading.denominator_value < 0:
            return _review(EvaluationReason.NEGATIVE_DENOMINATOR, "The denominator is negative.")
    else:
        return _review(EvaluationReason.INPUT_UNSUPPORTED, "The reading does not match the rule.")

    actual = reading.value
    if actual < 0 or (reading.unit == Unit.PERCENT and actual > 100):
        return _review(EvaluationReason.OUT_OF_RANGE, "The resolved measurement is out of range.")
    precision = settings.precision
    if precision.basis == "round_half_up":
        places = precision.decimal_places
        if reading.value_basis != "unrounded" or places is None or places > 10_000:
            return _review(
                EvaluationReason.PRECISION_UNSUPPORTED,
                "Rounding requires an unrounded value and a supported explicit scale.",
            )
        quantum = Decimal((0, (1,), -places))
        # Size the isolated context for one carry digit. Never change the policy threshold.
        adjusted = 0 if actual.is_zero() else actual.adjusted()
        context = Context(
            prec=max(1, adjusted + places + 2),
            rounding=ROUND_HALF_UP,
            Emin=-30_000,
            Emax=30_000,
            traps=[InvalidOperation],
        )
        try:
            actual = actual.quantize(quantum, context=context)
        except DecimalException:
            return _review(
                EvaluationReason.PRECISION_UNSUPPORTED,
                "The configured rounding is not representable.",
            )
    elif precision.basis != reading.value_basis:
        return _review(
            EvaluationReason.PRECISION_UNSUPPORTED,
            "The input's precision basis differs from the approved comparison basis.",
        )
    compare = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}[
        settings.operator
    ]
    return _compared(
        compare(actual, settings.threshold),
        f"Compared the {precision.basis} value using the approved {settings.operator} operator.",
        actual,
    )


def _dispatch(settings: object, reading: Reading | None, as_of: date) -> _Decision:
    if reading is None:
        return _review(EvaluationReason.INPUT_MISSING, "No resolved reading was supplied.")
    if isinstance(reading, UnresolvedReading):
        return _review(EvaluationReason(f"input_{reading.state}"), reading.detail)
    if isinstance(settings, ProfitabilitySettings):
        return _review(
            EvaluationReason.UNSPECIFIED_POLICY_SEMANTICS,
            "The rule does not define the exact reporting window and qualifying history.",
        )
    if isinstance(settings, ConcentrationSettings | ExposureLimitSettings):
        return _review(
            EvaluationReason.UNSPECIFIED_POLICY_SEMANTICS,
            "The rule does not establish the approved aggregation method and limit base.",
        )
    if isinstance(settings, StopLossSettings):
        return _review(
            EvaluationReason.UNSPECIFIED_POLICY_SEMANTICS,
            "The rule does not define the return convention and stop-loss lifecycle.",
        )
    if not isinstance(
        settings, RatingSettings | MarketCapSettings | FreeFloatSettings | BankHoldingSettings
    ):
        raise ValueError("unsupported policy evaluator settings")
    if settings.evaluator != reading.evaluator:
        return _review(EvaluationReason.INPUT_UNSUPPORTED, "The reading does not match the rule.")
    sources = (
        (reading.lineage, reading.denominator_lineage)
        if isinstance(reading, HoldingPercentageReading)
        else (reading.lineage,)
    )
    if any(source.as_of != as_of for source in sources):
        return _review(EvaluationReason.INPUT_STALE, "The input was not resolved for this date.")
    if isinstance(settings, RatingSettings) and isinstance(reading, RatingReading):
        return _rating(settings, reading, as_of)
    if not isinstance(settings, RatingSettings) and not isinstance(reading, RatingReading):
        return _numeric(settings, reading)
    raise ValueError("malformed evaluator settings or reading")


def evaluate_rule(registry: PolicyRegistry, request: EvaluationRequest) -> PolicyEvaluation:
    """Evaluate a registry selection without access to clocks, storage, or live policy state."""
    selection = registry.select(
        request.rule_id, as_of=request.as_of, segment=request.segment, stage=request.stage
    )
    rule, bundle = selection.rule, selection.bundle
    if rule is None:
        # Expose provenance only when the registry identifies one definition. This is not approval.
        matches = [
            (candidate, source)
            for source in registry.bundles
            for candidate in source.definition.rules
            if candidate.rule_id == request.rule_id
        ]
        if len(matches) == 1:
            rule, bundle = matches[0]
    settings = rule.settings if rule is not None else None
    reading = request.reading
    applicability: Literal["applicable", "not_applicable", "undetermined"] = "undetermined"
    decision = _review(
        EvaluationReason.RULE_NOT_ELIGIBLE, f"Registry selection is {selection.state.value}."
    )
    if selection.state == Eligibility.NOT_APPLICABLE:
        applicability = "not_applicable"
        decision = _review(
            EvaluationReason.RULE_NOT_APPLICABLE, f"Registry selection is {selection.state.value}."
        )
    elif selection.state == Eligibility.ELIGIBLE:
        applicability = "applicable"
        if rule is None or settings is None or settings.evaluator != rule.evaluator:
            raise ValueError("eligible rule is missing its validated evaluator settings")
        decision = _dispatch(settings, reading, request.as_of)

    actual: str | Decimal | None = None
    if isinstance(reading, RatingReading):
        actual = reading.grade
    elif isinstance(reading, MarketCapReading | HoldingPercentageReading):
        actual = reading.value
    return PolicyEvaluation(
        rule_id=request.rule_id,
        rule_version=rule.rule_version if rule else None,
        evaluator=rule.evaluator if rule else None,
        evaluator_version="1" if rule else None,
        registry_bundle_sha256=bundle.content_hash if bundle else None,
        policy_document=bundle.definition.policy_document if bundle else None,
        definition_status=rule.status if rule else None,
        clause=rule.clause if rule else None,
        selection=selection.state,
        applicability=applicability,
        outcome=None if applicability == "not_applicable" else decision.outcome,
        reason=decision.reason,
        explanation=decision.explanation,
        threshold=settings.threshold if settings else None,
        actual=actual,
        compared_value=decision.compared_value,
        operator=settings.operator if settings else None,
        unit=getattr(settings, "unit", None),
        precision=getattr(settings, "precision", None),
        reading=reading,
        as_of=request.as_of,
        evaluated_at=request.evaluated_at,
        segment=request.segment,
        stage=request.stage,
    )
