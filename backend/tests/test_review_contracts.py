"""Review contracts preserve historical targets without granting reviewer authority."""

import json
from decimal import Decimal
from uuid import UUID

import pytest
import test_policy_orchestration as orchestration_fixtures
from pydantic import ValidationError
from test_policy_snapshots import _generation, _pins_hash, capture

from app.models import FieldRole, PolicyOutcome, ValidationStatus
from app.policy.canonical import canonical_json, seal_digest, strict_json_loads
from app.policy.orchestration import evaluate_and_persist
from app.policy.review_contracts import (
    FactReviewTarget,
    FindingReviewTarget,
    PolicyEvaluationReviewTarget,
    build_review_anchor,
    load_review_anchor,
)
from app.policy.snapshot_contracts import SealReference

generation = orchestration_fixtures.generation
session = orchestration_fixtures.session
source_capture = capture

_EXACT = "10.05000000000000000000000000001"


def _seal(generation):
    return SealReference(record_id=generation.generation_id, sha256=generation.digest())


def _fact_target(generation):
    fact = generation.canonical_facts[0]
    return FactReviewTarget(
        run_id=generation.run_id, generation=_seal(generation), fact_id=fact.fact_id, role=fact.role
    )


@pytest.fixture
def policy_case(session, generation):
    registry = orchestration_fixtures._registry(CAP=_EXACT, OTHER="1")
    # Real Module 4 writer, with multiple evaluations and a non-first target.
    row = evaluate_and_persist(
        session,
        registry,
        generation,
        [
            orchestration_fixtures._invocation(registry, generation, "OTHER"),
            orchestration_fixtures._invocation(registry, generation, "CAP"),
        ],
    )
    data = strict_json_loads(row.payload)
    before, selected = data["evaluations"]
    assert before["result"]["rule_id"] == "CAP"
    resolution = selected["resolution_seal"]
    target = PolicyEvaluationReviewTarget(
        run_id=generation.run_id,
        generation=_seal(generation),
        policy_batch_id=row.id,
        rule_id="OTHER",
        rule_version="test-1",
        resolution=SealReference.model_validate_json(canonical_json(resolution)),
        entry_sha256=seal_digest("auris.review-evaluation-entry.v1", selected),
    )
    return target, row, data


def _policy_anchor(target, generation, row, **overrides):
    batch = {
        "policy_batch_id": row.id,
        "policy_batch_payload": row.payload,
        "policy_batch_request_hash": row.request_hash,
        **overrides,
    }
    return build_review_anchor(target, generation, **batch)


def test_finding_anchor_retains_original_machine_finding_and_competing_evidence(source_capture):
    generation = _generation(source_capture)
    finding = generation.findings[0]
    target = FindingReviewTarget(
        run_id=generation.run_id, generation=_seal(generation), finding_id=finding.finding_id
    )
    anchor = build_review_anchor(target, generation)
    assert anchor.finding == finding
    assert tuple(fact.fact_id for fact in anchor.facts) == finding.candidate_ids
    assert tuple(item.evidence_id for item in anchor.evidence) == finding.evidence_ids
    assert anchor.evidence[0].text == "10.0500"
    assert anchor.evidence[0].page_number == 1
    assert anchor.evidence[0].location.system == "pdf_display_points"
    assert anchor.sources[0].object_version == "test-version"
    assert anchor.sources[0].sha256 == anchor.evidence[0].document_sha256
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


@pytest.mark.parametrize("candidate", [False, True])
def test_fact_anchor_keeps_original_reading_and_exact_value(source_capture, candidate):
    for entry in (source_capture["canonical_facts"][0], source_capture["candidates"][0]):
        entry.update(
            exact_value=_EXACT,
            original_value=_EXACT,
            original_unit=entry["unit"],
            entity="Issuer",
            period={"label": "FY2025", "kind": "FY", "end": "2025-03-31", "months": 12},
        )
    generation = _generation(source_capture)
    target = _fact_target(generation)
    if candidate:
        target = target.model_copy(
            update={"fact_id": generation.candidates[0].fact_id, "role": FieldRole.CANDIDATE}
        )
    anchor = build_review_anchor(target, generation)
    reading = next(fact for fact in anchor.facts if fact.fact_id == target.fact_id)
    assert reading.exact_value == reading.original_value == Decimal(_EXACT)
    assert reading.unit.value == "INR_crore"
    assert reading.entity == "Issuer"
    assert reading.period.end.isoformat() == "2025-03-31"
    assert reading.validation_status == ValidationStatus.VALID
    assert len(anchor.facts) == (1 if candidate else 3)
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


def test_missing_evidence_and_source_version_are_not_invented(source_capture):
    source_capture["sources"][0].pop("object_version")
    source_capture["ingestion"][0].pop("observed_object_version")
    source_capture["source_pins_sha256"] = _pins_hash(source_capture)
    source_capture["candidates"][0]["evidence_id"] = None
    source_capture["canonical_facts"] = []
    generation = _generation(source_capture)
    candidate = generation.candidates[0]
    target = FactReviewTarget(
        run_id=generation.run_id,
        generation=_seal(generation),
        fact_id=candidate.fact_id,
        role=FieldRole.CANDIDATE,
    )
    anchor = build_review_anchor(target, generation)
    assert anchor.facts[0].evidence_id is None
    assert anchor.evidence == anchor.documents == ()
    assert anchor.sources[0].object_version is None
    assert anchor.sources[0].declared_version is None


def test_policy_anchor_keeps_exact_selected_persisted_entry(policy_case, generation):
    target, row, batch = policy_case
    anchor = _policy_anchor(target, generation, row)
    assert anchor.evaluation.result.outcome == PolicyOutcome.PASS
    assert anchor.evaluation.resolution_seal == target.resolution
    assert anchor.evaluation.digest() == target.entry_sha256
    assert anchor.policy_batch_request_hash == row.request_hash
    assert anchor.evaluation.canonical_bytes() == canonical_json(batch["evaluations"][1])
    failed = batch["evaluations"][0]
    failed_target = target.model_copy(
        update={
            "rule_id": "CAP",
            "resolution": SealReference.model_validate_json(
                canonical_json(failed["resolution_seal"])
            ),
            "entry_sha256": seal_digest("auris.review-evaluation-entry.v1", failed),
        }
    )
    failed_anchor = _policy_anchor(failed_target, generation, row)
    assert failed_anchor.evaluation.result.outcome == PolicyOutcome.FAIL
    assert failed_anchor.evaluation.canonical_bytes() == canonical_json(failed)
    assert json.loads(failed_anchor.evaluation.canonical_bytes())["result"]["threshold"] == _EXACT
    for determinate in (anchor, failed_anchor):
        entry = determinate.evaluation
        assert entry.result.policy_document.sha256 == entry.resolved_input.policy_document_sha256
        assert entry.result.selection.value == "eligible"
        assert entry.result.applicability == "applicable"
        assert entry.resolved_input.state == "historical_only"
        assert (
            load_review_anchor(determinate.canonical_bytes().decode(), determinate.digest())
            == determinate
        )
    assert anchor.evidence[0].evidence_id == generation.canonical_facts[0].evidence_id
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


@pytest.mark.parametrize(
    ("outcome", "reading"),
    [
        ("pass", None),
        ("pass", {"evaluator": "unresolved", "state": "blocked", "detail": "blocked"}),
        ("fail", None),
        ("fail", {"evaluator": "unresolved", "state": "missing", "detail": "missing"}),
    ],
)
def test_resealed_determinate_outcome_requires_resolved_result_reading(
    policy_case, generation, outcome, reading
):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    result = packet["evaluation"]["result"]
    result["outcome"] = outcome
    result["reading"] = reading

    with pytest.raises(ValueError, match="determinate evaluation requires a resolved reading"):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize("outcome", ["pass", "fail", "conditional", "manual_review"])
def test_resealed_not_applicable_rejects_non_null_outcome(session, generation, outcome):
    anchor = _single_policy_anchor(session, generation, segment="sme")
    packet = json.loads(anchor.canonical_bytes())
    result = packet["evaluation"]["result"]
    assert result["selection"] == "not_applicable"
    assert result["applicability"] == "not_applicable"
    assert result["outcome"] is None
    result["outcome"] = outcome

    with pytest.raises(ValueError, match="not-applicable evaluation must not have an outcome"):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize("outcome", ["pass", "fail"])
def test_resealed_determinate_outcome_accepts_resolved_reading(policy_case, generation, outcome):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    result = packet["evaluation"]["result"]
    assert result["reading"] is not None
    assert result["reading"]["evaluator"] != "unresolved"
    result["outcome"] = outcome

    loaded = _load_resealed_policy_packet(packet)
    assert loaded.evaluation.result.outcome == PolicyOutcome(outcome)


def test_resealed_conditional_outcome_remains_non_determinate(policy_case, generation):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    packet["evaluation"]["result"]["outcome"] = "conditional"

    loaded = _load_resealed_policy_packet(packet)
    assert loaded.evaluation.result.outcome == PolicyOutcome.CONDITIONAL


def test_genuine_manual_review_with_blocked_input_remains_loadable(session, generation):
    anchor = _single_policy_anchor(session, generation, field="issue.missing")
    assert anchor.evaluation.resolved_input.state == "blocked"
    assert anchor.evaluation.result.outcome == PolicyOutcome.MANUAL_REVIEW
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


@pytest.mark.parametrize("mismatch", ["run", "generation", "seal", "role", "fact"])
def test_fact_target_rejects_wrong_anchor_identity(source_capture, mismatch):
    generation = _generation(source_capture)
    target = _fact_target(generation)
    target = target.model_copy(
        update={
            "run": {"run_id": UUID(int=100)},
            "generation": {
                "generation": target.generation.model_copy(update={"record_id": UUID(int=100)})
            },
            "seal": {"generation": target.generation.model_copy(update={"sha256": "9" * 64})},
            "role": {"role": FieldRole.CANDIDATE},
            "fact": {"fact_id": UUID(int=100)},
        }[mismatch]
    )
    with pytest.raises(ValueError, match=r"generation|target|seal"):
        build_review_anchor(target, generation)


@pytest.mark.parametrize(
    "mismatch", ["batch", "rule", "version", "resolution_id", "resolution_seal", "entry"]
)
def test_policy_target_rejects_wrong_entry_or_batch(policy_case, generation, mismatch):
    target, row, _ = policy_case
    changes = {
        "batch": {"policy_batch_id": UUID(int=100)},
        "rule": {"rule_id": "CAP"},  # exists, but its resolution and entry are different
        "version": {"rule_version": "test-2"},
        "resolution_id": {
            "resolution": target.resolution.model_copy(update={"record_id": UUID(int=100)})
        },
        "resolution_seal": {
            "resolution": target.resolution.model_copy(update={"sha256": "9" * 64})
        },
        "entry": {"entry_sha256": "9" * 64},
    }
    with pytest.raises(ValueError, match=r"target|identity"):
        _policy_anchor(target.model_copy(update=changes[mismatch]), generation, row)


def test_policy_anchor_rejects_duplicate_rule_and_modified_batch(policy_case, generation):
    target, row, batch = policy_case
    batch["evaluations"].append(batch["evaluations"][1])
    payload = canonical_json(batch).decode()
    with pytest.raises(ValueError, match="batch digest mismatch"):
        _policy_anchor(target, generation, row, policy_batch_payload=payload)
    with pytest.raises(ValueError, match="duplicate rule ID"):
        _policy_anchor(
            target,
            generation,
            row,
            policy_batch_payload=payload,
            policy_batch_request_hash=seal_digest("auris.policy-evaluation-batch.v1", batch),
        )


def test_anchor_rejects_tampering_and_malformed_digest(source_capture):
    generation = _generation(source_capture)
    anchor = build_review_anchor(_fact_target(generation), generation)
    data = json.loads(anchor.canonical_bytes())
    data["evidence"][0]["text"] = "tampered"
    with pytest.raises(ValueError, match="seal digest mismatch"):
        load_review_anchor(json.dumps(data), anchor.digest())
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest().upper())

    data["target"]["fact_id"] = str(UUID(int=100))
    with pytest.raises(ValidationError, match="anchor fact does not match"):
        load_review_anchor(json.dumps(data), seal_digest(anchor.seal_domain, data))


def test_anchor_rejects_duplicate_evidence_and_invalid_uuid(source_capture):
    generation = _generation(source_capture)
    anchor = build_review_anchor(_fact_target(generation), generation)
    data = json.loads(anchor.canonical_bytes())
    data["evidence"].append(data["evidence"][0])
    with pytest.raises(ValidationError, match="duplicate identity"):
        load_review_anchor(json.dumps(data), anchor.digest())
    data["evidence"].pop()
    data["target"]["fact_id"] = "not-a-uuid"
    with pytest.raises(ValidationError, match="UUID"):
        load_review_anchor(json.dumps(data), anchor.digest())


@pytest.mark.parametrize(
    "payload", ['{"a": 1, "a": 2}', '{"a": 1.25}', '{"a": NaN}', '{"a": Infinity}', '{"a":']
)
def test_anchor_wire_parser_rejects_noncanonical_json_values(payload):
    with pytest.raises(ValueError):
        load_review_anchor(payload, "a" * 64)


def _load_resealed_policy_packet(packet):
    entry = packet["evaluation"]
    packet["target"]["entry_sha256"] = seal_digest("auris.review-evaluation-entry.v1", entry)
    return load_review_anchor(
        canonical_json(packet).decode(), seal_digest("auris.review-case-anchor.v1", packet)
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"exact_value": "999.00000000000000000000000000001"}, "captured canonical reading"),
        ({"unit": "INR"}, "captured canonical reading"),
        ({"validation_status": "needs_review"}, "VALID canonical fact"),
    ],
)
def test_resealed_policy_anchor_rejects_mismatched_reading(
    policy_case, generation, change, message
):
    target, row, _ = policy_case
    anchor = _policy_anchor(target, generation, row)
    packet = json.loads(anchor.canonical_bytes())
    resolved = packet["evaluation"]["resolved_input"]["inputs"][0]
    canonical = next(fact for fact in packet["facts"] if fact["fact_id"] == resolved["fact_id"])
    selected = next(
        fact for fact in packet["facts"] if fact["fact_id"] == canonical["selected_candidate_id"]
    )
    canonical.update(change)
    selected.update(change)
    assert packet["evaluation"]["resolution_seal"]["sha256"] == target.resolution.sha256

    with pytest.raises(ValueError, match=message):
        load_review_anchor(canonical_json(packet).decode(), seal_digest(anchor.seal_domain, packet))


@pytest.mark.parametrize("field", ["rule_version", "registry_bundle_sha256"])
def test_resealed_pass_requires_result_provenance(policy_case, generation, field):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    assert packet["evaluation"]["result"]["outcome"] == "pass"
    packet["evaluation"]["result"][field] = None
    with pytest.raises(
        ValueError, match="determinate evaluation requires rule version and registry hash"
    ):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize(
    "change",
    [
        {"segment": "sme"},
        {"stage": "allotment"},
        {"effective_from": "2026-01-03"},
        {"effective_until": "2026-01-02"},
    ],
)
def test_resealed_pass_rejects_outside_rule_scope(policy_case, generation, change):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    packet["evaluation"]["rule_definition"]["scope"].update(change)
    with pytest.raises(ValueError, match="outside the rule's effective scope"):
        _load_resealed_policy_packet(packet)


def _single_policy_anchor(session, generation, **invocation_options):
    registry = orchestration_fixtures._registry(REVIEW="1")
    call = orchestration_fixtures._invocation(registry, generation, "REVIEW", **invocation_options)
    row = evaluate_and_persist(session, registry, generation, [call])
    (entry,) = strict_json_loads(row.payload)["evaluations"]
    target = PolicyEvaluationReviewTarget(
        run_id=generation.run_id,
        generation=_seal(generation),
        policy_batch_id=row.id,
        rule_id="REVIEW",
        rule_version="test-1",
        resolution=SealReference.model_validate_json(canonical_json(entry["resolution_seal"])),
        entry_sha256=seal_digest("auris.review-evaluation-entry.v1", entry),
    )
    return _policy_anchor(target, generation, row)


def test_not_applicable_anchor_is_valid_outside_rule_scope(session, generation):
    anchor = _single_policy_anchor(session, generation, segment="sme")
    assert anchor.evaluation.result.applicability == "not_applicable"
    assert anchor.evaluation.result.outcome is None
    assert anchor.evaluation.rule_definition.scope.segment == "mainboard"
    assert anchor.evaluation.request.segment == "sme"
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


def _update_resolution_seal(packet):
    entry = packet["evaluation"]
    entry["resolution_seal"]["sha256"] = seal_digest(
        "auris.pce-input-resolution.v1", entry["resolved_input"]
    )
    packet["target"]["resolution"] = entry["resolution_seal"]


def test_resealed_policy_anchor_rejects_resolution_before_generation(policy_case, generation):
    target, row, batch = policy_case
    anchor = _policy_anchor(target, generation, row)
    assert anchor.generation_sealed_at == anchor.evaluation.resolved_input.sealed_at
    packet = json.loads(anchor.canonical_bytes())
    entry = packet["evaluation"]
    entry["resolved_input"]["sealed_at"] = "2025-12-31T23:59:59.000000Z"
    _update_resolution_seal(packet)

    with pytest.raises(ValueError, match="resolution predates"):
        _load_resealed_policy_packet(packet)

    batch["evaluations"][1] = entry
    earlier_target = target.model_copy(
        update={
            "resolution": SealReference.model_validate_json(
                canonical_json(entry["resolution_seal"])
            ),
            "entry_sha256": seal_digest("auris.review-evaluation-entry.v1", entry),
        }
    )
    with pytest.raises(ValueError, match="resolution predates"):
        _policy_anchor(
            earlier_target,
            generation,
            row,
            policy_batch_payload=canonical_json(batch).decode(),
            policy_batch_request_hash=seal_digest("auris.policy-evaluation-batch.v1", batch),
        )


def test_unresolved_missing_policy_reading_stays_missing(session, generation):
    anchor = _single_policy_anchor(session, generation, field="issue.missing")
    (missing,) = anchor.evaluation.resolved_input.inputs
    assert missing.state == "missing"
    assert anchor.facts == anchor.evidence == anchor.sources == ()
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor


def test_resealed_unresolved_input_cannot_disagree_with_captured_field(session, generation):
    data = json.loads(generation.canonical_bytes())
    data["canonical_facts"][0]["validation_status"] = "needs_review"
    blocked_generation = _generation(data)
    anchor = _single_policy_anchor(session, blocked_generation)
    packet = json.loads(anchor.canonical_bytes())
    (item,) = packet["evaluation"]["resolved_input"]["inputs"]
    assert item["state"] == "blocked"
    assert item["fact_ids"]
    assert load_review_anchor(anchor.canonical_bytes().decode(), anchor.digest()) == anchor

    item["field_key"] = "issue.other_field"
    _update_resolution_seal(packet)
    with pytest.raises(ValueError, match="unresolved input reference"):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize("outcome", ["pass", "fail"])
def test_resealed_determinate_outcome_rejects_blocked_resolution(session, generation, outcome):
    anchor = _single_policy_anchor(session, generation, field="issue.missing")
    packet = json.loads(anchor.canonical_bytes())
    entry = packet["evaluation"]
    assert entry["resolved_input"]["state"] == "blocked"
    assert entry["result"]["outcome"] == "manual_review"
    entry["result"]["outcome"] = outcome
    with pytest.raises(ValueError, match="requires a resolved historical input"):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize("field", ["selection", "applicability"])
def test_resealed_pass_rejects_not_applicable_state(policy_case, generation, field):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    assert packet["evaluation"]["result"]["outcome"] == "pass"
    packet["evaluation"]["result"][field] = "not_applicable"
    with pytest.raises(ValueError, match="not-applicable evaluation must not have an outcome"):
        _load_resealed_policy_packet(packet)


def test_resealed_pass_rejects_blocking_reason_in_historical_resolution(policy_case, generation):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    resolution = packet["evaluation"]["resolved_input"]
    assert resolution["state"] == "historical_only"
    resolution["reasons"] = sorted([*resolution["reasons"], "input_missing"])
    _update_resolution_seal(packet)
    with pytest.raises(ValueError, match="requires a resolved historical input"):
        _load_resealed_policy_packet(packet)


@pytest.mark.parametrize(
    "problem", ["mismatched", "missing_result_document", "missing_resolution_hash"]
)
def test_resealed_pass_requires_matching_policy_document_hash(policy_case, generation, problem):
    target, row, _ = policy_case
    packet = json.loads(_policy_anchor(target, generation, row).canonical_bytes())
    entry = packet["evaluation"]
    if problem == "mismatched":
        entry["result"]["policy_document"]["sha256"] = "f" * 64
    elif problem == "missing_result_document":
        entry["result"]["policy_document"] = None
    else:
        entry["resolved_input"]["policy_document_sha256"] = None
        _update_resolution_seal(packet)
    with pytest.raises(ValueError, match="requires a matching policy document hash"):
        _load_resealed_policy_packet(packet)
