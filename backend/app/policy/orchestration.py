"""Run-scoped, historical evaluation orchestration and retry-safe persistence."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.models import DocumentType, ExceptionStatus, PolicyEvaluationBatch
from app.policy.canonical import canonical_json, seal_digest
from app.policy.contracts import RuleDefinition
from app.policy.evaluation import (
    EvaluationRequest,
    FactReference,
    MarketCapReading,
    Reading,
    UnresolvedReading,
    evaluate_rule,
)
from app.policy.registry import PolicyRegistry
from app.policy.snapshot_contracts import (
    EligibilityReason,
    ExtractionGenerationManifest,
    FCEBatchManifest,
    GenerationLocalInputBinding,
    PCEInputResolution,
    SealReference,
    load_sealed,
)


@dataclass(frozen=True)
class RuleEvaluationInput:
    request: EvaluationRequest
    resolution: PCEInputResolution
    expected_resolution_sha256: str


def _rule_for_resolution(
    registry: PolicyRegistry, resolution: PCEInputResolution
) -> RuleDefinition:
    for bundle in registry.bundles:
        if bundle.content_hash != resolution.registry_bundle_sha256:
            continue
        document = bundle.definition.policy_document
        if (document.sha256 if document else None) != resolution.policy_document_sha256:
            break
        for rule in bundle.definition.rules:
            if (rule.rule_id, rule.rule_version) == (resolution.rule_id, resolution.rule_version):
                return rule
        break
    raise ValueError("resolution does not identify a definition in the supplied registry")


def _matches_reported_market_cap(
    reading: MarketCapReading,
    resolution: PCEInputResolution,
    generation: ExtractionGenerationManifest,
    snapshot: SealReference,
) -> bool:
    # Only these catalogue fields explicitly establish a published price-band basis.
    field_key = {
        "band_floor": "issue.post_offer_market_cap_floor",
        "band_cap": "issue.post_offer_market_cap_cap",
    }.get(reading.price_basis)
    source = reading.lineage
    if (
        field_key is None
        or resolution.requested_metric_keys
        or reading.value_basis != "as_reported"
        or source.generation != resolution.generation
        or source.snapshot != snapshot
        or len(source.records) != 1
    ):
        return False
    record = source.records[0]
    if not isinstance(record, FactReference) or record.field_key != field_key:
        return False
    by_id = {fact.fact_id: fact for fact in generation.canonical_facts}
    selected = [
        item
        for item in resolution.inputs
        if isinstance(item, GenerationLocalInputBinding)
        and by_id[item.fact_id].field_key == field_key
    ]
    if len(selected) != 1:
        return False
    (item,) = selected
    fact = by_id[item.fact_id]
    return (
        item.fact_id == record.fact_id
        and item.exact_value == reading.value
        and item.unit == reading.unit
        and item.evidence_ids == source.evidence_ids
        and fact.period is None
        and fact.entity is None
        and not any(
            finding.status == ExceptionStatus.OPEN
            and (
                finding.field_key == fact.field_key
                or fact.selected_candidate_id in finding.candidate_ids
                or fact.evidence_id in finding.evidence_ids
            )
            for finding in generation.findings
        )
        and fact.original_value == reading.value
        and fact.original_unit == reading.unit
        and any(
            pin.document_id == fact.document_id and pin.document_type == DocumentType.PRICE_BAND_AD
            for pin in generation.sources
        )
    )


def _verified_reading(
    reading: Reading | None,
    resolution: PCEInputResolution,
    generation: ExtractionGenerationManifest,
    snapshot: SealReference,
    *,
    rule: RuleDefinition,
    evaluated_at: datetime,
) -> Reading | None:
    state: Literal["missing", "ambiguous", "blocked", "stale", "unsupported"]
    reason = set(resolution.reasons)
    if resolution.state == "blocked" or reason - {EligibilityReason.LIVE_NOT_ENABLED}:
        if EligibilityReason.METRIC_STALE in reason:
            state = "stale"
        elif EligibilityReason.INPUT_AMBIGUOUS in reason:
            state = "ambiguous"
        elif reason & {
            EligibilityReason.INPUT_MISSING,
            EligibilityReason.METRIC_BATCH_MISSING,
            EligibilityReason.METRIC_UNBOUND,
        }:
            state = "missing"
        elif EligibilityReason.UNSUPPORTED_INPUT in reason:
            state = "unsupported"
        else:
            state = "blocked"
        return UnresolvedReading(
            evaluator="unresolved",
            state=state,
            detail="The sealed resolution is blocked: "
            + ", ".join(item.value for item in resolution.reasons),
        )
    if reading is None or isinstance(reading, UnresolvedReading):
        return reading
    if isinstance(reading, MarketCapReading) and _matches_reported_market_cap(
        reading, resolution, generation, snapshot
    ):
        approval = rule.approval
        if generation.as_of is None:
            state = "missing"
            detail = "The sealed extraction generation has no appraisal date."
        elif generation.as_of != resolution.as_of:
            state = "blocked"
            detail = (
                f"Generation appraisal date {generation.as_of} differs from "
                f"resolution appraisal date {resolution.as_of}."
            )
        elif approval is None or approval.approved_at.utcoffset() is None:
            state = "blocked"
            detail = "The rule approval timestamp cannot be established."
        elif approval.approved_at.astimezone(UTC) > evaluated_at.astimezone(UTC):
            state = "blocked"
            detail = "The rule was approved after the evaluation timestamp."
        else:
            return reading
        return UnresolvedReading(
            evaluator="unresolved", state=state, detail=detail, lineage=reading.lineage
        )
    # Metric/batch identity is not proof of computed value or freshness. The generation
    # also does not bind opaque rating scales or policy-defined percentage calculations.
    return UnresolvedReading(
        evaluator="unresolved",
        state="unsupported",
        detail="The supplied reading is not established by the verified snapshot.",
    )


def evaluate_and_persist(
    session: Session,
    registry: PolicyRegistry,
    generation: ExtractionGenerationManifest,
    requests: Sequence[RuleEvaluationInput],
    *,
    batch: FCEBatchManifest | None = None,
) -> PolicyEvaluationBatch:
    """Persist one deterministic historical batch; caller owns the outer transaction.

    Expected resolution hashes must come from a separately held reference. This verifies
    consistency, not the authority of that reference or of the supplied registry's attestations.
    """
    ordered = sorted(requests, key=lambda item: item.request.rule_id)
    if not ordered or len({item.request.rule_id for item in ordered}) != len(ordered):
        raise ValueError("request must contain one or more distinct rule IDs")

    evaluations = []
    for item in ordered:
        request = item.request
        resolution = load_sealed(
            item.resolution.canonical_bytes().decode(),
            PCEInputResolution,
            item.expected_resolution_sha256,
        )
        resolution.verify_sources(generation, batch if resolution.batch is not None else None)
        if (request.rule_id, request.as_of, request.segment, request.stage) != (
            resolution.rule_id,
            resolution.as_of,
            resolution.segment,
            resolution.stage,
        ) or request.evaluated_at < resolution.sealed_at:
            raise ValueError("request rule, scope or timestamp differs from the sealed resolution")
        rule = _rule_for_resolution(registry, resolution)
        snapshot = SealReference(
            record_id=resolution.resolution_id, sha256=item.expected_resolution_sha256
        )
        # Timing adds a gate; evaluate_rule still enforces the registry's exact attestation.
        reading = _verified_reading(
            request.reading,
            resolution,
            generation,
            snapshot,
            rule=rule,
            evaluated_at=request.evaluated_at,
        )
        result = evaluate_rule(registry, request.model_copy(update={"reading": reading}))
        if result.rule_version is not None and (
            result.rule_version != resolution.rule_version
            or result.registry_bundle_sha256 != resolution.registry_bundle_sha256
        ):
            raise ValueError("registry selected a different rule version or bundle")
        evaluations.append(
            {
                "request": request.model_dump(mode="python"),
                "resolved_input": resolution.model_dump(mode="python"),
                "resolution_seal": snapshot.model_dump(mode="python"),
                "rule_definition": rule.model_dump(mode="python"),
                "result": result.model_dump(mode="python"),
            }
        )

    payload = {
        "schema_version": "auris.policy-evaluation-batch/1",
        "run_id": generation.run_id,
        "generation": SealReference(
            record_id=generation.generation_id, sha256=generation.digest()
        ).model_dump(mode="python"),
        "evaluations": evaluations,
    }
    return _persist_batch(session, generation.run_id, payload)


def _persist_batch(
    session: Session, run_id: UUID, payload: dict[str, object]
) -> PolicyEvaluationBatch:
    digest = seal_digest("auris.policy-evaluation-batch.v1", payload)
    encoded = canonical_json(payload).decode()
    dialect = session.get_bind().dialect.name
    statement: sqlite.Insert | postgresql.Insert
    if dialect == "sqlite":
        statement = sqlite.insert(PolicyEvaluationBatch)
    elif dialect == "postgresql":
        statement = postgresql.insert(PolicyEvaluationBatch)
    else:
        raise ValueError(f"unsupported policy persistence dialect: {dialect}")
    session.execute(
        statement.values(
            id=uuid4(), run_id=run_id, request_hash=digest, payload=encoded
        ).on_conflict_do_nothing(index_elements=["run_id", "request_hash"])
    )
    row = session.scalars(
        select(PolicyEvaluationBatch)
        .where(
            PolicyEvaluationBatch.run_id == run_id,
            PolicyEvaluationBatch.request_hash == digest,
        )
        .execution_options(populate_existing=True)
    ).one()
    if row.payload != encoded:
        raise ValueError("stored policy evaluation payload differs from the request digest")
    return row
