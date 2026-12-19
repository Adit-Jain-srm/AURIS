"""Historical review anchors; seals do not establish authority, retention, or immutability."""

import hmac
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, model_validator

from app.models import FieldRole, PolicyOutcome, ValidationStatus
from app.policy.canonical import canonical_json, seal_digest, strict_json_loads
from app.policy.contracts import PolicyContract, RuleDefinition, RuleId, RuleVersion, Sha256
from app.policy.evaluation import EvaluationRequest, PolicyEvaluation, UnresolvedReading
from app.policy.registry import Eligibility
from app.policy.snapshot_contracts import (
    CapturedDocumentMetadata,
    CapturedEvidence,
    CapturedFact,
    CapturedFinding,
    EligibilityReason,
    ExtractionGenerationManifest,
    GenerationLocalInputBinding,
    Instant,
    PCEInputResolution,
    SealedContract,
    SealReference,
    SourcePin,
    load_sealed,
)


class _GenerationTarget(PolicyContract):
    run_id: UUID
    generation: SealReference


class FindingReviewTarget(_GenerationTarget):
    kind: Literal["finding"] = "finding"
    finding_id: UUID


class FactReviewTarget(_GenerationTarget):
    kind: Literal["fact"] = "fact"
    fact_id: UUID
    role: FieldRole


class PolicyEvaluationReviewTarget(_GenerationTarget):
    kind: Literal["policy_evaluation"] = "policy_evaluation"
    policy_batch_id: UUID
    rule_id: RuleId
    rule_version: RuleVersion
    resolution: SealReference
    entry_sha256: Sha256


ReviewCaseTarget = Annotated[
    FindingReviewTarget | FactReviewTarget | PolicyEvaluationReviewTarget,
    Field(discriminator="kind"),
]
_TARGET_ADAPTER = TypeAdapter(ReviewCaseTarget)


class PolicyEvaluationEntry(SealedContract):
    """The complete v1 Module 4 evaluation entry, with its own review identity."""

    seal_domain = "auris.review-evaluation-entry.v1"

    request: EvaluationRequest
    resolved_input: PCEInputResolution
    resolution_seal: SealReference
    rule_definition: RuleDefinition
    result: PolicyEvaluation

    @model_validator(mode="after")
    def check_identity(self) -> "PolicyEvaluationEntry":
        resolution, rule, result, request = (
            self.resolved_input,
            self.rule_definition,
            self.result,
            self.request,
        )
        if self.resolution_seal != SealReference(
            record_id=resolution.resolution_id, sha256=resolution.digest()
        ):
            raise ValueError("evaluation entry resolution seal mismatch")
        if (
            (rule.rule_id, rule.rule_version) != (resolution.rule_id, resolution.rule_version)
            or request.rule_id != rule.rule_id
            or result.rule_id != rule.rule_id
            or (result.rule_version is not None and result.rule_version != rule.rule_version)
            or (
                result.registry_bundle_sha256 is not None
                and result.registry_bundle_sha256 != resolution.registry_bundle_sha256
            )
        ):
            raise ValueError("evaluation entry rule identity mismatch")
        if (
            (request.as_of, request.segment, request.stage)
            != (resolution.as_of, resolution.segment, resolution.stage)
            or (result.as_of, result.segment, result.stage, result.evaluated_at)
            != (request.as_of, request.segment, request.stage, request.evaluated_at)
            or request.evaluated_at < resolution.sealed_at
        ):
            raise ValueError("evaluation entry appraisal context mismatch")
        if result.outcome is not None and (
            result.selection == Eligibility.NOT_APPLICABLE
            or result.applicability == "not_applicable"
        ):
            raise ValueError("not-applicable evaluation must not have an outcome")
        if result.outcome in (PolicyOutcome.PASS, PolicyOutcome.FAIL):
            if result.selection != Eligibility.ELIGIBLE or result.applicability != "applicable":
                raise ValueError(
                    "determinate evaluation requires eligible selection and applicability"
                )
            # Historical determination is allowed; every other resolution reason blocks it.
            if resolution.state != "historical_only" or resolution.reasons != (
                EligibilityReason.LIVE_NOT_ENABLED,
            ):
                raise ValueError("determinate evaluation requires a resolved historical input")
            if result.reading is None or isinstance(result.reading, UnresolvedReading):
                raise ValueError("determinate evaluation requires a resolved reading")
            if result.rule_version is None or result.registry_bundle_sha256 is None:
                raise ValueError("determinate evaluation requires rule version and registry hash")
            if (
                result.policy_document is None
                or resolution.policy_document_sha256 is None
                or result.policy_document.sha256 != resolution.policy_document_sha256
            ):
                raise ValueError("determinate evaluation requires a matching policy document hash")
            # Match registry coverage without making any claim about approval or re-evaluating.
            scope = rule.scope
            if (
                scope is None
                or request.as_of < scope.effective_from
                or (scope.effective_until is not None and request.as_of >= scope.effective_until)
                or scope.segment not in ("any", request.segment)
                or scope.stage not in ("any", request.stage)
            ):
                raise ValueError("determinate evaluation is outside the rule's effective scope")
        return self


def _target_references(
    target: ReviewCaseTarget,
    facts: dict[UUID, CapturedFact],
    finding: CapturedFinding | None,
    entry: PolicyEvaluationEntry | None,
) -> tuple[set[UUID], set[str]]:
    if isinstance(target, FindingReviewTarget):
        if finding is None or finding.finding_id != target.finding_id or entry is not None:
            raise ValueError("anchor finding does not match the review target")
        if any(
            ref not in facts or facts[ref].role != FieldRole.CANDIDATE
            for ref in finding.candidate_ids
        ):
            raise ValueError("anchor finding must cite its captured candidates")
        return set(finding.candidate_ids), set(finding.evidence_ids)

    if isinstance(target, FactReviewTarget):
        fact = facts.get(target.fact_id)
        if fact is None or fact.role != target.role or finding is not None or entry is not None:
            raise ValueError("anchor fact does not match the review target")
        return {fact.fact_id}, set()

    if entry is None or finding is not None:
        raise ValueError("policy anchor requires its exact evaluation entry")
    resolution = entry.resolved_input
    if (
        resolution.run_id != target.run_id
        or resolution.generation != target.generation
        or (resolution.rule_id, resolution.rule_version) != (target.rule_id, target.rule_version)
        or entry.resolution_seal != target.resolution
        or entry.digest() != target.entry_sha256
    ):
        raise ValueError("evaluation entry identity does not match the review target")

    fact_ids: set[UUID] = set()
    evidence_ids: set[str] = set()
    # Use the sealed inputs, not the caller's reading. Check the same reading and citation
    # relationships as generation verification, but only against the captured subset.
    for item in (
        *resolution.inputs,
        *(item for metric in resolution.metric_bindings for item in metric.inputs),
    ):
        evidence_ids.update(item.evidence_ids)
        if isinstance(item, GenerationLocalInputBinding):
            fact = facts.get(item.fact_id)
            if (
                fact is None
                or fact.role != FieldRole.CANONICAL
                or (fact.exact_value, fact.unit, fact.period, fact.entity, fact.accounting_basis)
                != (item.exact_value, item.unit, item.period, item.entity, item.accounting_basis)
            ):
                raise ValueError("bound input does not match the captured canonical reading")
            if fact.validation_status != ValidationStatus.VALID:
                raise ValueError("bound input requires a VALID canonical fact")
            if not fact.has_supported_numeric_reading() or item.evidence_ids != (fact.evidence_id,):
                raise ValueError("bound input requires a supported reading with matching evidence")
            fact_ids.add(item.fact_id)
        else:
            linked = []
            for refs, role in (
                (item.fact_ids, FieldRole.CANONICAL),
                (item.candidate_ids, FieldRole.CANDIDATE),
            ):
                for ref in refs:
                    fact = facts.get(ref)
                    if (
                        fact is None
                        or fact.role != role
                        or (item.field_key is not None and fact.field_key != item.field_key)
                    ):
                        raise ValueError(
                            "unresolved input reference does not match a captured reading"
                        )
                    linked.append(fact)
            if set(item.evidence_ids) - {fact.evidence_id for fact in linked}:
                raise ValueError("unresolved input evidence must cite its linked readings")
            if set(item.evidence_ids) & set(item.contextual_evidence_ids):
                raise ValueError("reading evidence and contextual evidence must be distinct")
            fact_ids.update(item.fact_ids)
            fact_ids.update(item.candidate_ids)
            evidence_ids.update(item.contextual_evidence_ids)
    return fact_ids, evidence_ids


def _linked_readings(
    ids: set[UUID], facts: dict[UUID, CapturedFact], evidence_ids: set[str]
) -> set[UUID]:
    linked = set(ids)
    for key in ids:
        fact = facts.get(key)
        if fact is None:
            raise ValueError("anchor refers to an absent captured fact")
        if fact.role == FieldRole.CANONICAL:
            selected = facts.get(fact.selected_candidate_id) if fact.selected_candidate_id else None
            if selected is None or selected.reading() != fact.reading():
                raise ValueError("anchor canonical fact requires its matching selected candidate")
            for ref in (selected.fact_id, *fact.supporting_ids, *fact.competing_ids):
                candidate = facts.get(ref)
                if (
                    candidate is None
                    or candidate.role != FieldRole.CANDIDATE
                    or candidate.field_key != fact.field_key
                ):
                    raise ValueError("anchor canonical lineage refers to an invalid candidate")
                linked.add(ref)
    evidence_ids.update(fact.evidence_id for key in linked if (fact := facts[key]).evidence_id)
    return linked


class ReviewCaseAnchor(SealedContract):
    """Frozen target and captured lineage, independent of mutable extraction projections."""

    seal_domain = "auris.review-case-anchor.v1"
    schema_version: Literal["auris.review-case-anchor/1"]
    target: ReviewCaseTarget
    # Full-generation verification is needed for original candidate/source membership and
    # chronology. The independently retrieved batch envelope is needed for batch membership
    # and its request hash. Neither verification establishes reviewer identity or approval.
    generation_sealed_at: Instant
    finding: CapturedFinding | None = None
    facts: tuple[CapturedFact, ...]
    evidence: tuple[CapturedEvidence, ...]
    sources: tuple[SourcePin, ...]
    documents: tuple[CapturedDocumentMetadata, ...]
    policy_batch_request_hash: Sha256 | None = None
    evaluation: PolicyEvaluationEntry | None = None

    @model_validator(mode="after")
    def check_target_and_sources(self) -> "ReviewCaseAnchor":
        if isinstance(self.target, PolicyEvaluationReviewTarget) != (
            self.policy_batch_request_hash is not None
        ):
            raise ValueError("only a policy anchor requires the policy batch request hash")
        if self.evaluation is not None and (
            self.evaluation.resolved_input.sealed_at < self.generation_sealed_at
        ):
            raise ValueError("resolution predates its sealed extraction generation")
        facts = {item.fact_id: item for item in self.facts}
        evidence = {item.evidence_id: item for item in self.evidence}
        sources = {item.document_id: item for item in self.sources}
        documents = {item.document_id: item for item in self.documents}
        for index, items in (
            (facts, self.facts),
            (evidence, self.evidence),
            (sources, self.sources),
            (documents, self.documents),
        ):
            if len(index) != len(items):
                raise ValueError("duplicate identity in review anchor")
        ids, citations = _target_references(self.target, facts, self.finding, self.evaluation)
        if _linked_readings(ids, facts, citations) != facts.keys() or citations != evidence.keys():
            raise ValueError("anchor facts or evidence do not match the target references")
        source_ids = {item.document_id for item in self.evidence}
        source_ids.update(item.document_id for item in self.facts if item.document_id is not None)
        if source_ids != sources.keys() or documents.keys() - source_ids:
            raise ValueError("anchor sources do not match the captured readings")
        for item in self.evidence:
            if sources[item.document_id].sha256 != item.document_sha256:
                raise ValueError("anchor evidence source hash mismatch")
        for fact in self.facts:
            if fact.evidence_id is not None:
                item = evidence[fact.evidence_id]
                if (fact.document_id, fact.page_number) != (item.document_id, item.page_number):
                    raise ValueError("anchor fact evidence does not match its source page")
        object.__setattr__(self, "facts", tuple(facts[key] for key in sorted(facts)))
        object.__setattr__(self, "evidence", tuple(evidence[key] for key in sorted(evidence)))
        object.__setattr__(self, "sources", tuple(sources[key] for key in sorted(sources)))
        object.__setattr__(self, "documents", tuple(documents[key] for key in sorted(documents)))
        return self


def _select_evaluation(
    target: PolicyEvaluationReviewTarget, batch_id: UUID, payload: str, request_hash: str
) -> PolicyEvaluationEntry:
    if batch_id != target.policy_batch_id:
        raise ValueError("policy batch ID does not match the review target")
    if re.fullmatch(r"[0-9a-f]{64}", request_hash) is None:
        raise ValueError("policy batch request hash must be lowercase SHA-256 hex")
    data = strict_json_loads(payload)
    if not isinstance(data, dict) or data.keys() != {
        "schema_version",
        "run_id",
        "generation",
        "evaluations",
    }:
        raise ValueError("invalid policy evaluation batch envelope")
    generation = SealReference.model_validate_json(canonical_json(data["generation"]))
    if (
        data["schema_version"] != "auris.policy-evaluation-batch/1"
        or data["run_id"] != str(target.run_id)
        or generation != target.generation
    ):
        raise ValueError(
            "policy batch version, run, or generation does not match the review target"
        )
    if not hmac.compare_digest(seal_digest("auris.policy-evaluation-batch.v1", data), request_hash):
        raise ValueError("policy evaluation batch digest mismatch")

    entries = data["evaluations"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("policy evaluation batch must contain evaluation entries")
    by_rule: dict[str, PolicyEvaluationEntry] = {}
    for raw_entry in entries:
        encoded = canonical_json(raw_entry)
        entry = PolicyEvaluationEntry.model_validate_json(encoded)
        if entry.canonical_bytes() != encoded:
            raise ValueError("policy evaluation entry is not in its canonical persisted form")
        rule_id = entry.rule_definition.rule_id
        if rule_id in by_rule:
            raise ValueError("duplicate rule ID in policy evaluation batch")
        by_rule[rule_id] = entry
    selected = by_rule.get(target.rule_id)
    if selected is None:
        raise ValueError("target rule is absent from the policy evaluation batch")
    return selected


def build_review_anchor(
    target: ReviewCaseTarget,
    generation: ExtractionGenerationManifest,
    *,
    policy_batch_id: UUID | None = None,
    policy_batch_payload: str | None = None,
    policy_batch_request_hash: str | None = None,
) -> ReviewCaseAnchor:
    """Capture a historical target from a verified generation reference, not live ORM rows."""
    target = _TARGET_ADAPTER.validate_json(canonical_json(target.model_dump(mode="python")))
    generation = load_sealed(
        generation.canonical_bytes().decode(),
        ExtractionGenerationManifest,
        target.generation.sha256,
    )
    if (target.run_id, target.generation.record_id) != (
        generation.run_id,
        generation.generation_id,
    ):
        raise ValueError("generation run or ID does not match the review target")
    finding = None
    entry = None
    if isinstance(target, FindingReviewTarget):
        finding = next(
            (item for item in generation.findings if item.finding_id == target.finding_id), None
        )
    if isinstance(target, PolicyEvaluationReviewTarget):
        if (
            policy_batch_id is None
            or policy_batch_payload is None
            or policy_batch_request_hash is None
        ):
            raise ValueError("policy target requires its stored batch ID, payload and request hash")
        entry = _select_evaluation(
            target, policy_batch_id, policy_batch_payload, policy_batch_request_hash
        )
        resolution = entry.resolved_input
        generation.verify_inputs(resolution.inputs)
        generation.verify_inputs(
            tuple(item for metric in resolution.metric_bindings for item in metric.inputs)
        )
    elif any(
        value is not None
        for value in (policy_batch_id, policy_batch_payload, policy_batch_request_hash)
    ):
        raise ValueError("non-policy targets cannot carry a policy batch")

    facts = {item.fact_id: item for item in (*generation.candidates, *generation.canonical_facts)}
    ids, citations = _target_references(target, facts, finding, entry)
    selected = tuple(facts[key] for key in sorted(_linked_readings(ids, facts, citations)))
    evidence = tuple(item for item in generation.evidence if item.evidence_id in citations)
    source_ids = {item.document_id for item in evidence}
    source_ids.update(item.document_id for item in selected if item.document_id is not None)
    return ReviewCaseAnchor(
        schema_version="auris.review-case-anchor/1",
        target=target,
        generation_sealed_at=generation.sealed_at,
        finding=finding,
        facts=selected,
        evidence=evidence,
        sources=tuple(item for item in generation.sources if item.document_id in source_ids),
        documents=tuple(item for item in generation.documents if item.document_id in source_ids),
        policy_batch_request_hash=policy_batch_request_hash,
        evaluation=entry,
    )


def load_review_anchor(source: str, expected_digest: str) -> ReviewCaseAnchor:
    """Load a strictly parsed anchor and check its independently held digest."""
    return load_sealed(source, ReviewCaseAnchor, expected_digest)
