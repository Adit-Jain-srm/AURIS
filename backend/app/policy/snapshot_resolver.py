"""Deterministic resolution of explicitly scoped inputs from frozen policy snapshots."""

from datetime import date
from typing import Literal
from uuid import UUID

from app.models import ValidationStatus
from app.policy.contracts import PolicyContract, RuleId, RuleVersion, Segment, Sha256, Stage, Text
from app.policy.snapshot_contracts import (
    CapturedFact,
    CapturedPeriod,
    EligibilityReason,
    ExtractionGenerationManifest,
    FCEBatchManifest,
    GenerationLocalInputBinding,
    Instant,
    MetricInput,
    MetricRevisionBinding,
    PCEInputResolution,
    SealReference,
    UnresolvedMetricInput,
)


class FactRequest(PolicyContract):
    """An exact scope; None matches absent metadata, not every available value."""

    role: Text
    field_key: Text
    period: CapturedPeriod | None = None
    entity: str | None = None
    accounting_basis: str | None = None

    def matches(self, fact: CapturedFact) -> bool:
        return (self.field_key, self.period, self.entity, self.accounting_basis) == (
            fact.field_key,
            fact.period,
            fact.entity,
            fact.accounting_basis,
        )


class ResolutionRequest(PolicyContract):
    resolution_id: UUID
    as_of: date
    rule_id: RuleId
    rule_version: RuleVersion
    registry_bundle_sha256: Sha256
    policy_document_sha256: Sha256 | None = None
    segment: Segment | None = None
    stage: Stage | None = None
    facts: tuple[FactRequest, ...] = ()
    metric_keys: tuple[Text, ...] = ()


def _resolve_fact(request: FactRequest, generation: ExtractionGenerationManifest) -> MetricInput:
    facts = tuple(fact for fact in generation.canonical_facts if request.matches(fact))
    candidates: tuple[CapturedFact, ...] = ()
    state: Literal["missing", "ambiguous", "blocked", "unsupported"]
    if not facts:
        state, detail = "missing", "No canonical fact matches the requested scope"
        candidates = tuple(item for item in generation.candidates if request.matches(item))
    elif len(facts) > 1:
        state, detail = "ambiguous", "Several canonical facts match the requested scope"
    else:
        fact = facts[0]
        if fact.validation_status != ValidationStatus.VALID:
            state, detail = "blocked", f"Canonical fact status is {fact.validation_status.value}"
        elif fact.evidence_id is None:
            state, detail = "blocked", "Canonical fact has no source evidence"
        elif (
            fact.exact_value is None
            or fact.unit is None
            or not fact.has_supported_numeric_reading()
        ):
            state, detail = "unsupported", "Canonical fact has no supported exact numeric input"
        else:
            return GenerationLocalInputBinding(
                generation_id=generation.generation_id,
                role=request.role,
                fact_id=fact.fact_id,
                evidence_ids=(fact.evidence_id,),
                exact_value=fact.exact_value,
                unit=fact.unit,
                period=fact.period,
                entity=fact.entity,
                accounting_basis=fact.accounting_basis,
            )
    return UnresolvedMetricInput(
        state=state,
        generation_id=generation.generation_id,
        role=request.role,
        field_key=request.field_key,
        detail=detail,
        fact_ids=tuple(fact.fact_id for fact in facts),
        candidate_ids=tuple(candidate.fact_id for candidate in candidates),
        evidence_ids=tuple(
            sorted(
                {
                    record.evidence_id
                    for record in (*facts, *candidates)
                    if record.evidence_id is not None
                }
            )
        ),
    )


def resolve_fact_inputs(
    generation: ExtractionGenerationManifest, requests: tuple[FactRequest, ...]
) -> tuple[MetricInput, ...]:
    """Return one binding per requested role in invocation order, without promoting candidates."""
    inputs = tuple(_resolve_fact(request, generation) for request in requests)
    generation.verify_inputs(inputs)
    return inputs


_UNRESOLVED_REASONS = {
    "missing": EligibilityReason.INPUT_MISSING,
    "ambiguous": EligibilityReason.INPUT_AMBIGUOUS,
    "blocked": EligibilityReason.INPUT_BLOCKED,
    "unsupported": EligibilityReason.UNSUPPORTED_INPUT,
}


def resolve_inputs(
    request: ResolutionRequest,
    generation: ExtractionGenerationManifest,
    *,
    sealed_at: Instant,
    batch: FCEBatchManifest | None = None,
) -> PCEInputResolution:
    """Bind direct facts and copy requested metric lineage, without using metric outputs."""
    if not request.facts and not request.metric_keys:
        raise ValueError("request must identify at least one fact or metric")
    if len(set(request.metric_keys)) != len(request.metric_keys):
        raise ValueError("duplicate requested metric key")
    if batch is not None and not request.metric_keys:
        raise ValueError("an FCE batch requires an explicit metric selection")

    inputs = resolve_fact_inputs(generation, request.facts)
    requested = tuple(sorted(request.metric_keys))
    bindings: tuple[MetricRevisionBinding, ...] = ()
    unbound: tuple[str, ...] = ()
    reasons = {EligibilityReason.LIVE_NOT_ENABLED}
    if batch is not None:
        available = {binding.metric_key: binding for binding in batch.bindings}
        bindings = tuple(available[key] for key in requested if key in available)
        unbound = tuple(key for key in requested if key not in available)
    elif requested:
        reasons.add(EligibilityReason.METRIC_BATCH_MISSING)
    if unbound:
        reasons.add(EligibilityReason.METRIC_UNBOUND)
    for item in (*inputs, *(item for binding in bindings for item in binding.inputs)):
        if isinstance(item, UnresolvedMetricInput):
            reasons.add(_UNRESOLVED_REASONS[item.state])
    resolution = PCEInputResolution(
        schema_version="auris.pce-input-resolution/1",
        resolution_id=request.resolution_id,
        run_id=generation.run_id,
        as_of=request.as_of,
        segment=request.segment,
        stage=request.stage,
        rule_id=request.rule_id,
        rule_version=request.rule_version,
        registry_bundle_sha256=request.registry_bundle_sha256,
        policy_document_sha256=request.policy_document_sha256,
        generation=SealReference(record_id=generation.generation_id, sha256=generation.digest()),
        batch=SealReference(record_id=batch.batch_id, sha256=batch.digest()) if batch else None,
        inputs=inputs,
        requested_metric_keys=requested,
        metric_bindings=bindings,
        unbound_metric_keys=unbound,
        state="historical_only" if reasons == {EligibilityReason.LIVE_NOT_ENABLED} else "blocked",
        reasons=tuple(sorted(reasons)),
        sealed_at=sealed_at,
    )
    resolution.verify_sources(generation, batch)
    return resolution
