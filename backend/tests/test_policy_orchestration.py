"""Historical orchestration tests; approvals below are synthetic fixtures."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_policy_snapshots import _generation, _pins_hash
from test_policy_snapshots import capture as source_capture  # noqa: F401

from app.db import Base, make_engine
from app.extraction.units import Unit
from app.models import PolicyEvaluationBatch, PolicyTest, ReviewEvent, ReviewException, Run
from app.policy.canonical import strict_json_loads
from app.policy.evaluation import (
    EvaluationRequest,
    FactReference,
    InputLineage,
    MarketCapReading,
    MetricReference,
    UnresolvedReading,
)
from app.policy.orchestration import RuleEvaluationInput, evaluate_and_persist
from app.policy.registry import PolicyRegistry, TrustedApproval
from app.policy.snapshot_contracts import (
    EligibilityReason,
    FCEBatchManifest,
    MetricRevisionBinding,
    PCEInputResolution,
    SealReference,
)
from app.policy.snapshot_resolver import FactRequest, ResolutionRequest, resolve_inputs

_AS_OF = date(2026, 1, 2)
_FIELD = "issue.post_offer_market_cap_cap"
_FLOOR = "issue.post_offer_market_cap_floor"


@pytest.fixture
def generation(source_capture):  # noqa: F811
    source_capture["sources"][0]["document_type"] = "price_band_ad"
    source_capture["source_pins_sha256"] = _pins_hash(source_capture)
    for fact in (*source_capture["candidates"], *source_capture["canonical_facts"]):
        fact.update(
            field_key=_FIELD, original_value=fact["exact_value"], original_unit=fact["unit"]
        )
    source_capture["findings"] = []
    source_capture["as_of"] = _AS_OF.isoformat()
    return _generation(source_capture)


@pytest.fixture
def session(generation):
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            session.add(Run(id=generation.run_id, thread_id="policy", document_ids=[]))
            session.commit()
            yield session
    finally:
        engine.dispose()


def _registry(*, approved_at="2026-01-01T00:00:00Z", **thresholds):
    rules = [
        {
            "rule_id": rule_id,
            "rule_version": "test-1",
            "name": "Synthetic historical valuation rule",
            "description": "Not a production policy definition.",
            "evaluator": "market_cap",
            "status": "approved",
            "settings": {
                "evaluator": "market_cap",
                "operator": "gte",
                "threshold": threshold,
                "unit": "INR_crore",
                "precision": {"basis": "as_reported"},
                "price_basis": "band_cap",
            },
            "scope": {
                "segment": "mainboard",
                "stage": "appraisal",
                "effective_from": "2026-01-01",
            },
            "requirement": "mandatory",
            "clause": {"reference": "test clause", "evidence_refs": ["clause-1"]},
            "approval": {
                "approver_id": "test-only",
                "reference": "synthetic approval",
                "approved_at": approved_at,
            },
        }
        for rule_id, threshold in thresholds.items()
    ]
    source = json.dumps(
        {
            "schema_version": "auris.policy-registry/1",
            "policy_document": {"document_id": "test", "version": "test-1", "sha256": "a" * 64},
            "rules": rules,
        }
    )
    (bundle,) = PolicyRegistry.from_json(source).bundles
    attestations = tuple(
        TrustedApproval(
            bundle.content_hash,
            bundle.definition.policy_document,
            rule.rule_id,
            rule.rule_version,
            rule.approval,
        )
        for rule in bundle.definition.rules
        if rule.rule_id != "UNTRUSTED"
    )
    return PolicyRegistry.from_json(source, trusted_approvals=attestations)


def _invocation(registry, generation, rule_id, *, field=_FIELD, segment="mainboard"):
    (bundle,) = registry.bundles
    request = ResolutionRequest(
        resolution_id=UUID(int=int.from_bytes(rule_id.encode())),
        as_of=_AS_OF,
        rule_id=rule_id,
        rule_version="test-1",
        registry_bundle_sha256=bundle.content_hash,
        policy_document_sha256=bundle.definition.policy_document.sha256,
        segment=segment,
        stage="appraisal",
        facts=(FactRequest(role="market_cap", field_key=field),),
    )
    resolution = resolve_inputs(request, generation, sealed_at=generation.sealed_at)
    digest = resolution.digest()
    fact = generation.canonical_facts[0]
    reading = MarketCapReading(
        evaluator="market_cap",
        value=fact.exact_value,
        unit=Unit.INR_CRORE,
        value_basis="as_reported",
        price_basis="band_cap",
        lineage=InputLineage(
            generation=resolution.generation,
            snapshot=SealReference(record_id=resolution.resolution_id, sha256=digest),
            as_of=_AS_OF,
            records=(FactReference(fact_id=fact.fact_id, field_key=fact.field_key),),
            evidence_ids=(fact.evidence_id,),
        ),
    )
    return RuleEvaluationInput(
        EvaluationRequest(
            rule_id=rule_id,
            as_of=_AS_OF,
            evaluated_at=datetime(2026, 1, 2, tzinfo=UTC),
            segment=segment,
            stage="appraisal",
            reading=reading,
        ),
        resolution,
        digest,
    )


def _entries(row):
    return strict_json_loads(row.payload)["evaluations"]


def _count(session, model=PolicyEvaluationBatch):
    return session.scalar(select(func.count()).select_from(model))


def test_persists_exact_results_and_machine_provenance(session, generation):
    registry = _registry(CAP="10.05000000000000000000000000001")
    call = _invocation(registry, generation, "CAP")
    row = evaluate_and_persist(session, registry, generation, [call])
    session.commit()
    (item,) = _entries(session.get(PolicyEvaluationBatch, row.id))
    result = item["result"]
    assert result["outcome"] == "fail"
    assert result["live_eligible"] is False
    assert result["actual"] == "10.05"
    assert result["threshold"] == "10.05000000000000000000000000001"
    assert (result["rule_id"], result["rule_version"]) == ("CAP", "test-1")
    assert result["registry_bundle_sha256"] == registry.bundles[0].content_hash
    assert result["policy_document"]["sha256"] == "a" * 64
    assert result["evaluated_at"] == "2026-01-02T00:00:00.000000Z"
    assert item["resolution_seal"]["sha256"] == call.expected_resolution_sha256
    assert item["resolved_input"]["generation"]["sha256"] == generation.digest()
    assert result["reading"]["lineage"]["evidence_ids"] == list(
        call.request.reading.lineage.evidence_ids
    )
    assert result["reading"]["lineage"]["records"][0]["field_key"] == _FIELD
    assert all(_count(session, model) == 0 for model in (PolicyTest, ReviewEvent, ReviewException))


@pytest.mark.parametrize(
    ("generation_as_of", "reason"),
    [(date(2025, 12, 1), "input_blocked"), (None, "input_missing")],
)
def test_appraisal_date_provenance_required(session, generation, generation_as_of, reason):
    registry = _registry(CAP="0")
    generation = generation.model_copy(update={"as_of": generation_as_of})
    call = _invocation(registry, generation, "CAP")
    assert call.resolution.as_of == date(2026, 1, 2)
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reason"] == reason
    assert item["result"]["compared_value"] is None
    assert item["result"]["live_eligible"] is False
    assert item["resolved_input"]["as_of"] == "2026-01-02"


@pytest.mark.parametrize(
    ("approved_at", "outcome"),
    [
        ("2026-01-02T18:00:00Z", "manual_review"),
        ("2026-01-02T05:30:00+05:30", "pass"),  # Equal in UTC.
        ("2026-01-02T00:30:00+01:00", "pass"),  # Earlier in UTC.
    ],
)
def test_approval_must_not_postdate_evaluation(session, generation, approved_at, outcome):
    registry = _registry(approved_at=approved_at, CAP="0")
    call = _invocation(registry, generation, "CAP")
    assert call.request.evaluated_at == datetime(2026, 1, 2, tzinfo=UTC)
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["selection"] == "eligible"
    assert item["result"]["outcome"] == outcome
    assert item["result"]["live_eligible"] is False
    if outcome == "manual_review":
        assert item["result"]["reason"] == "input_blocked"
        assert item["result"]["compared_value"] is None


def test_mixed_rules_and_reordered_retry_reuse_the_batch(session, generation):
    registry = _registry(PASS="9", FAIL="11", UNTRUSTED="0", OTHER="0", INCOMPLETE="0")
    calls = [
        _invocation(registry, generation, "PASS"),
        _invocation(registry, generation, "FAIL"),
        _invocation(registry, generation, "OTHER", segment="sme"),
        _invocation(registry, generation, "UNTRUSTED"),
        _invocation(registry, generation, "INCOMPLETE", segment=None),
    ]
    first = evaluate_and_persist(session, registry, generation, calls)
    first_id = first.id
    session.commit()
    again = evaluate_and_persist(session, registry, generation, calls[::-1])
    assert again.id == first_id and _count(session) == 1
    assert {
        result["rule_id"]: (result["selection"], result["outcome"])
        for result in (entry["result"] for entry in _entries(again))
    } == {
        "PASS": ("eligible", "pass"),
        "FAIL": ("eligible", "fail"),
        "OTHER": ("not_applicable", None),
        "INCOMPLETE": ("incomplete", "manual_review"),
        "UNTRUSTED": ("not_approved", "manual_review"),
    }


def test_run_with_policy_evaluation_batch_cannot_be_deleted(session, generation):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    row = evaluate_and_persist(session, registry, generation, [call])
    batch_id, run_id, payload = row.id, row.run_id, row.payload
    session.commit()

    with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
        session.execute(delete(Run).where(Run.id == run_id))
        session.commit()
    session.rollback()

    assert session.get(Run, run_id) is not None
    retained = session.get(PolicyEvaluationBatch, batch_id)
    assert retained is not None
    assert retained.run_id == run_id
    assert retained.payload == payload


def test_batch_rolls_back_and_can_be_retried(session, generation):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    evaluate_and_persist(session, registry, generation, [call])
    session.rollback()
    assert _count(session) == 0
    evaluate_and_persist(session, registry, generation, [call])
    session.commit()
    assert _count(session) == 1
    later = replace(
        call,
        request=call.request.model_copy(
            update={"evaluated_at": call.request.evaluated_at + timedelta(seconds=1)}
        ),
    )
    evaluate_and_persist(session, registry, generation, [later])
    assert _count(session) == 2


@pytest.mark.parametrize("state", ["missing", "blocked", "stale", "ambiguous", "unsupported"])
def test_unresolved_input_is_never_a_pass(session, generation, state):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    reading = UnresolvedReading(evaluator="unresolved", state=state, detail="Test upstream reason")
    call = replace(call, request=call.request.model_copy(update={"reading": reading}))
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reason"] == f"input_{state}"


def test_missing_sealed_input_overrides_favourable_supplied_value(session, generation):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP", field=_FLOOR)
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["reason"] == "input_missing"
    assert item["result"]["outcome"] == "manual_review"


@pytest.mark.parametrize("change", ["value", "price_basis", "snapshot", "evidence", "metric"])
def test_unproven_readings_cannot_pass(session, generation, change):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    reading = call.request.reading
    lifted_metric = MetricReference(
        metric_id=UUID(int=25),
        metric_key="valuation.post_issue_market_cap_cap",
        revision=1,
        snapshot_hash="c" * 64,
        resolution_snapshot=reading.lineage.snapshot,
    )
    changes = {
        "value": {"value": Decimal("999")},
        "price_basis": {"price_basis": "band_floor"},
        "snapshot": {"lineage": reading.lineage.model_copy(update={"snapshot": None})},
        "evidence": {"lineage": reading.lineage.model_copy(update={"evidence_ids": ("other",)})},
        "metric": {"lineage": reading.lineage.model_copy(update={"records": (lifted_metric,)})},
    }
    reading = reading.model_copy(update=changes[change])
    call = replace(call, request=call.request.model_copy(update={"reading": reading}))
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reason"] == "input_unsupported"
    if change == "metric":
        assert (
            item["request"]["reading"]["lineage"]["records"][0]["metric_key"]
            == lifted_metric.metric_key
        )


def test_verified_batch_lineage_is_preserved_without_treating_metric_value_as_verified(
    session, generation
):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    source = call.resolution
    binding = MetricRevisionBinding(
        run_id=generation.run_id,
        metric_key="valuation.post_issue_market_cap_cap",
        revision=1,
        snapshot_hash="c" * 64,
        metric_content_sha256="d" * 64,
        inputs=source.inputs,
    )
    batch = FCEBatchManifest(
        schema_version="auris.fce-batch/1",
        batch_id=UUID(int=17),
        run_id=generation.run_id,
        generation_id=generation.generation_id,
        generation_seal_sha256=generation.digest(),
        request_sha256="e" * 64,
        bindings=(binding,),
        sealed_at=generation.sealed_at,
    )
    resolution = PCEInputResolution.model_validate(
        {
            **source.model_dump(),
            "batch": SealReference(record_id=batch.batch_id, sha256=batch.digest()),
            "requested_metric_keys": (binding.metric_key,),
            "metric_bindings": (binding,),
        }
    )
    snapshot = SealReference(record_id=resolution.resolution_id, sha256=resolution.digest())
    metric = MetricReference(
        metric_id=UUID(int=19),
        metric_key=binding.metric_key,
        revision=binding.revision,
        snapshot_hash=binding.snapshot_hash,
        resolution_snapshot=snapshot,
    )
    reading = call.request.reading
    reading = reading.model_copy(
        update={
            "lineage": reading.lineage.model_copy(
                update={"records": (metric,), "snapshot": snapshot}
            )
        }
    )
    call = RuleEvaluationInput(
        call.request.model_copy(update={"reading": reading}), resolution, snapshot.sha256
    )
    with pytest.raises(ValueError, match="requires its sealed FCE batch"):
        evaluate_and_persist(session, registry, generation, [call])
    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call], batch=batch))
    assert item["resolved_input"]["batch"]["sha256"] == batch.digest()
    assert item["resolved_input"]["metric_bindings"][0]["metric_content_sha256"] == "d" * 64
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reason"] == "input_unsupported"

    # A valid direct fact also cannot substitute for an unverified requested metric.
    direct = reading.model_copy(
        update={
            "lineage": reading.lineage.model_copy(
                update={
                    "records": (
                        FactReference(
                            fact_id=generation.canonical_facts[0].fact_id, field_key=_FIELD
                        ),
                    ),
                }
            )
        }
    )
    direct_call = replace(call, request=call.request.model_copy(update={"reading": direct}))
    (item,) = _entries(
        evaluate_and_persist(session, registry, generation, [direct_call], batch=batch)
    )
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reason"] == "input_unsupported"


@pytest.mark.parametrize("caller_reports_missing", [False, True])
def test_sealed_stale_reason_cannot_be_bypassed(session, generation, caller_reports_missing):
    registry = _registry(CAP="0")
    call = _invocation(registry, generation, "CAP")
    resolution = PCEInputResolution.model_validate_json(call.resolution.canonical_bytes())
    resolution = resolution.model_copy(
        update={"reasons": (*resolution.reasons, EligibilityReason.METRIC_STALE)}
    )
    call = replace(call, resolution=resolution, expected_resolution_sha256=resolution.digest())
    if caller_reports_missing:
        reading = UnresolvedReading(
            evaluator="unresolved", state="missing", detail="Caller reported missing data."
        )
        call = replace(call, request=call.request.model_copy(update={"reading": reading}))

    (item,) = _entries(evaluate_and_persist(session, registry, generation, [call]))
    assert item["result"]["reason"] == "input_stale"
    assert item["result"]["outcome"] == "manual_review"
    assert item["result"]["reading"]["state"] == "stale"
    if caller_reports_missing:
        assert item["request"]["reading"]["state"] == "missing"


def test_wrong_seal_or_mismatched_request_rejects_entire_batch(session, generation):
    registry = _registry(A="0", B="0")
    first = _invocation(registry, generation, "A")
    second = _invocation(registry, generation, "B")
    with pytest.raises(ValueError, match="seal digest mismatch"):
        evaluate_and_persist(
            session,
            registry,
            generation,
            [first, replace(second, expected_resolution_sha256="f" * 64)],
        )
    with pytest.raises(ValueError, match="scope or timestamp"):
        evaluate_and_persist(
            session,
            registry,
            generation,
            [first, replace(second, request=second.request.model_copy(update={"segment": "sme"}))],
        )
    with pytest.raises(ValueError, match="distinct rule IDs"):
        evaluate_and_persist(session, registry, generation, [first, first])
    assert _count(session) == 0
