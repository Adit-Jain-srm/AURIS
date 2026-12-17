"""Registry validation; all approvals and executable settings here are synthetic."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.policy.contracts import MarketCapSettings
from app.policy.registry import Eligibility, PolicyRegistry, TrustedApproval

AS_OF = date(2026, 5, 1)
DRAFTS = Path(__file__).resolve().parents[1] / "policy_registry" / "drafts.json"


@pytest.fixture
def synthetic() -> dict[str, Any]:
    return {
        "schema_version": "auris.policy-registry/1",
        "policy_document": {
            "document_id": "synthetic-doc",
            "version": "test-1",
            "sha256": "a" * 64,
        },
        "rules": [
            {
                "rule_id": "TEST_CAP",
                "rule_version": "1",
                "name": "Synthetic registry test",
                "description": "Not an approved production or Tonbo rule",
                "evaluator": "market_cap",
                "status": "approved",
                "settings": {
                    "evaluator": "market_cap",
                    "operator": "gt",
                    "threshold": "876543210.12345678901234567890123456789",
                    "unit": "INR_crore",
                    "precision": {"basis": "as_reported"},
                    "price_basis": "band_cap",
                },
                "scope": {
                    "segment": "mainboard",
                    "stage": "appraisal",
                    "effective_from": "2026-04-01",
                    "effective_until": "2026-06-01",
                },
                "requirement": "mandatory",
                "clause": {"reference": "test clause", "evidence_refs": ["synthetic-page-1"]},
                "approval": {
                    "approver_id": "test-only",
                    "reference": "synthetic decision",
                    "approved_at": "2026-04-01T00:00:00Z",
                },
            }
        ],
    }


def _trust(source: str) -> TrustedApproval:
    (bundle,) = PolicyRegistry.from_json(source).bundles
    (rule,) = bundle.definition.rules
    assert bundle.definition.policy_document is not None
    assert rule.approval is not None
    return TrustedApproval(
        bundle.content_hash,
        bundle.definition.policy_document,
        rule.rule_id,
        rule.rule_version,
        rule.approval,
    )


def _state(registry: PolicyRegistry, as_of: date = AS_OF) -> Eligibility:
    return registry.select("TEST_CAP", as_of=as_of, segment="mainboard", stage="appraisal").state


def test_shipped_rules_are_unresolved_and_ineligible() -> None:
    registry = PolicyRegistry.from_json(DRAFTS.read_text(encoding="utf-8"))
    rules = registry.bundles[0].definition.rules
    assert {r.rule_id for r in rules} == {f"R{i:02}" for i in range(1, 8)}
    for rule in rules:
        assert rule.status == "draft" and rule.unresolved
        assert rule.settings is rule.approval is rule.scope is rule.requirement is None
        assert registry.select(rule.rule_id, as_of=AS_OF).state == Eligibility.NOT_APPROVED


def test_duplicate_json_key_is_rejected_at_nested_level(synthetic: dict[str, Any]) -> None:
    source = json.dumps(synthetic).replace('"operator": "gt"', '"operator": "gt", "operator": "lt"')
    with pytest.raises(ValueError, match="duplicate JSON key: operator"):
        PolicyRegistry.from_json(source)


def test_duplicate_rule_id_in_one_bundle_is_rejected(synthetic: dict[str, Any]) -> None:
    other = deepcopy(synthetic["rules"][0])
    other["rule_version"] = "2"
    synthetic["rules"].append(other)
    with pytest.raises(ValidationError, match="duplicate rule ID"):
        PolicyRegistry.from_json(json.dumps(synthetic))


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("rule", "extra", True),
        ("rule", "evaluator", "eval"),
        ("settings", "evaluator", "eval"),
        ("settings", "operator", "lt"),
        ("settings", "unit", "percent"),
        ("settings", "threshold", 123),
        ("settings", "threshold", "Infinity"),
        ("settings", "threshold", "NaN"),
        ("settings", "threshold", "-Infinity"),
        ("settings", "threshold", "sNaN"),
        ("settings", "precision", {"basis": "as_reported", "decimal_places": 2}),
        ("settings", "precision", {"basis": "round_half_up"}),
        ("scope", "effective_until", "2026-04-01"),
    ],
)
def test_strict_rule_settings(
    synthetic: dict[str, Any], section: str, key: str, value: object
) -> None:
    rule = synthetic["rules"][0]
    (rule if section == "rule" else rule[section])[key] = value
    with pytest.raises(ValidationError):
        PolicyRegistry.from_json(json.dumps(synthetic))


@pytest.mark.parametrize("value", [1.25, float("nan"), float("inf"), -float("inf")])
def test_json_float_tokens_are_not_policy_thresholds(
    synthetic: dict[str, Any], value: float
) -> None:
    synthetic["rules"][0]["settings"]["threshold"] = value
    with pytest.raises(ValueError, match="unsupported JSON number"):
        PolicyRegistry.from_json(json.dumps(synthetic))


@pytest.mark.parametrize(
    ("section", "value", "message"),
    [
        ("policy_document", None, "require a policy document"),
        ("policy_document", {"document_id": "d", "version": "1", "sha256": "not-a-hash"}, "sha256"),
        ("clause", {"reference": "test", "evidence_refs": []}, "evidence_refs"),
        ("approval", None, "approval provenance"),
        (
            "approval",
            {"approver_id": "x", "reference": "x", "approved_at": "2026-04-01"},
            "approved_at",
        ),
        ("unresolved", ["operator not approved"], "must be complete"),
    ],
)
def test_approved_claim_needs_complete_provenance(
    synthetic: dict[str, Any], section: str, value: object, message: str
) -> None:
    target = synthetic if section == "policy_document" else synthetic["rules"][0]
    target[section] = value
    with pytest.raises(ValidationError, match=message):
        PolicyRegistry.from_json(json.dumps(synthetic))


def test_exact_decimals_and_hash_are_deterministic(synthetic: dict[str, Any]) -> None:
    source = json.dumps(synthetic)
    reordered = json.dumps(synthetic, sort_keys=True, indent=2)
    (bundle,) = PolicyRegistry.from_json(source).bundles
    assert bundle.content_hash == PolicyRegistry.from_json(reordered).bundles[0].content_hash
    settings = bundle.definition.rules[0].settings
    assert isinstance(settings, MarketCapSettings)
    assert str(settings.threshold) == "876543210.12345678901234567890123456789"
    assert settings.threshold == Decimal(synthetic["rules"][0]["settings"]["threshold"])
    assert settings.model_dump(mode="json")["threshold"] == str(settings.threshold)


def test_only_external_exact_attestation_can_make_rule_eligible(synthetic: dict[str, Any]) -> None:
    source = json.dumps(synthetic)
    assert _state(PolicyRegistry.from_json(source)) == Eligibility.NOT_APPROVED
    attestation = _trust(source)
    wrong_document = attestation.policy_document.model_copy(update={"sha256": "b" * 64})
    wrong_approver = attestation.approval.model_copy(update={"approver_id": "another-person"})
    for untrusted in (
        replace(attestation, policy_document=wrong_document),
        replace(attestation, approval=wrong_approver),
        replace(attestation, rule_version="2"),
    ):
        assert _state(PolicyRegistry.from_json(source, trusted_approvals=(untrusted,))) == (
            Eligibility.NOT_APPROVED
        )
    assert _state(PolicyRegistry.from_json(source, trusted_approvals=(attestation,))) == (
        Eligibility.ELIGIBLE
    )
    synthetic["rules"][0]["settings"]["threshold"] = "42"
    changed = PolicyRegistry.from_json(json.dumps(synthetic), trusted_approvals=(attestation,))
    assert changed.bundles[0].content_hash != attestation.bundle_hash
    assert _state(changed) == Eligibility.NOT_APPROVED


def test_effective_interval_and_scope_boundaries(synthetic: dict[str, Any]) -> None:
    synthetic["rules"][0]["approval"]["approved_at"] = "2026-03-01T00:00:00Z"
    source = json.dumps(synthetic)
    registry = PolicyRegistry.from_json(source, trusted_approvals=(_trust(source),))
    assert _state(registry, date(2026, 3, 31)) == Eligibility.OUT_OF_EFFECTIVE_DATE
    assert _state(registry, date(2026, 4, 1)) == Eligibility.ELIGIBLE
    assert _state(registry, date(2026, 5, 31)) == Eligibility.ELIGIBLE
    assert _state(registry, date(2026, 6, 1)) == Eligibility.OUT_OF_EFFECTIVE_DATE
    assert (
        registry.select("TEST_CAP", as_of=AS_OF, segment="sme").state == Eligibility.NOT_APPLICABLE
    )
    assert registry.select("TEST_CAP", as_of=AS_OF).state == Eligibility.INCOMPLETE
    assert registry.select("UNKNOWN", as_of=AS_OF).state == Eligibility.UNKNOWN_RULE


def test_future_approval_does_not_authorize_historical_selection(synthetic: dict[str, Any]) -> None:
    synthetic["rules"][0]["approval"]["approved_at"] = "2026-05-03T00:00:00Z"
    source = json.dumps(synthetic)
    registry = PolicyRegistry.from_json(source, trusted_approvals=(_trust(source),))
    assert _state(registry) == Eligibility.NOT_APPROVED


def test_duplicate_versions_and_overlapping_scope_are_rejected(synthetic: dict[str, Any]) -> None:
    first = json.dumps(synthetic)
    rule = synthetic["rules"][0]
    rule["settings"]["threshold"] = "9.99"
    with pytest.raises(ValueError, match="duplicate rule version"):
        PolicyRegistry.from_json(first, json.dumps(synthetic))

    rule["rule_version"] = "2"
    rule["scope"]["segment"] = "any"
    with pytest.raises(ValueError, match="overlapping approved rule versions"):
        PolicyRegistry.from_json(first, json.dumps(synthetic))

    rule["scope"]["effective_from"] = "2026-06-01"
    rule["scope"]["effective_until"] = None
    second = json.dumps(synthetic)
    registry = PolicyRegistry.from_json(
        first, second, trusted_approvals=(_trust(first), _trust(second))
    )
    chosen = registry.select(
        "TEST_CAP", as_of=date(2026, 6, 1), segment="mainboard", stage="appraisal"
    )
    assert chosen.state == Eligibility.ELIGIBLE
    assert chosen.rule is not None and chosen.rule.rule_version == "2"


def test_disjoint_scopes_require_context_to_select_a_version(synthetic: dict[str, Any]) -> None:
    first = json.dumps(synthetic)
    rule = synthetic["rules"][0]
    rule["rule_version"] = "2"
    rule["scope"]["segment"] = "sme"
    second = json.dumps(synthetic)
    registry = PolicyRegistry.from_json(
        first, second, trusted_approvals=(_trust(first), _trust(second))
    )
    assert (
        registry.select("TEST_CAP", as_of=AS_OF, stage="appraisal").state == Eligibility.AMBIGUOUS
    )
    assert _state(registry) == Eligibility.ELIGIBLE


@pytest.mark.parametrize("scope", ["issuer", "annual", "industry", "group", "aggregate"])
def test_exposure_limits_are_typed_extensions(synthetic: dict[str, Any], scope: str) -> None:
    rule = synthetic["rules"][0]
    rule["evaluator"] = "exposure_limit"
    rule["settings"] = {
        "evaluator": "exposure_limit",
        "operator": "lt",
        "threshold": "0.125",
        "unit": "percent",
        "precision": {"basis": "unrounded"},
        "exposure_scope": scope,
        "exposure_definition_ref": "synthetic-exposure-v1",
    }
    with pytest.raises(ValidationError, match="limit_base_ref"):
        PolicyRegistry.from_json(json.dumps(synthetic))
    rule["settings"]["limit_base_ref"] = "synthetic-base-v1"
    assert _state(PolicyRegistry.from_json(json.dumps(synthetic))) == Eligibility.NOT_APPROVED


def test_retired_rule_is_ineligible_even_with_matching_attestation(
    synthetic: dict[str, Any],
) -> None:
    approved = json.dumps(synthetic)
    assert _state(PolicyRegistry.from_json(approved, trusted_approvals=(_trust(approved),))) == (
        Eligibility.ELIGIBLE
    )

    synthetic["rules"][0]["status"] = "retired"
    retired = json.dumps(synthetic)
    # Rebuild the attestation for the retired bytes to isolate the definition-status gate.
    registry = PolicyRegistry.from_json(retired, trusted_approvals=(_trust(retired),))
    assert _state(registry) == Eligibility.NOT_APPROVED


def test_valid_evaluator_identifiers_must_agree(synthetic: dict[str, Any]) -> None:
    synthetic["rules"][0]["evaluator"] = "free_float"
    with pytest.raises(ValidationError, match="settings must match the rule evaluator"):
        PolicyRegistry.from_json(json.dumps(synthetic))


@pytest.mark.parametrize(
    ("field", "value"),
    [("effective_from", "2026-02-29"), ("effective_until", "2026-04-31")],
)
def test_malformed_calendar_dates_are_rejected(
    synthetic: dict[str, Any], field: str, value: str
) -> None:
    synthetic["rules"][0]["scope"][field] = value
    with pytest.raises(ValidationError, match=field):
        PolicyRegistry.from_json(json.dumps(synthetic))


@pytest.mark.parametrize("selector", ["segment", "stage"])
@pytest.mark.parametrize("wildcard", [False, True], ids=["specific-scope", "wildcard-scope"])
def test_invalid_runtime_context_is_not_eligible_or_a_known_mismatch(
    synthetic: dict[str, Any], selector: str, wildcard: bool
) -> None:
    context: dict[str, Any] = {"segment": "mainboard", "stage": "appraisal"}
    if wildcard:
        synthetic["rules"][0]["scope"][selector] = "any"
    source = json.dumps(synthetic)
    registry = PolicyRegistry.from_json(source, trusted_approvals=(_trust(source),))
    assert registry.select("TEST_CAP", as_of=AS_OF, **context).state == Eligibility.ELIGIBLE

    context[selector] = "not-a-supported-selector"
    with pytest.raises(ValueError, match=rf"invalid selection {selector}:"):
        registry.select("TEST_CAP", as_of=AS_OF, **context)


def test_policy_document_version_must_match_even_when_hash_matches(
    synthetic: dict[str, Any],
) -> None:
    source = json.dumps(synthetic)
    attestation = _trust(source)
    assert _state(PolicyRegistry.from_json(source, trusted_approvals=(attestation,))) == (
        Eligibility.ELIGIBLE
    )

    different_version = attestation.policy_document.model_copy(update={"version": "test-2"})
    assert different_version.sha256 == attestation.policy_document.sha256
    mismatched = replace(attestation, policy_document=different_version)
    assert _state(PolicyRegistry.from_json(source, trusted_approvals=(mismatched,))) == (
        Eligibility.NOT_APPROVED
    )
