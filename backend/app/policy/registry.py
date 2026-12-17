"""Load policy bundles and determine eligibility without evaluating any rule."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date
from enum import StrEnum
from itertools import combinations
from typing import NoReturn, get_args

from app.policy.contracts import (
    Approval,
    PolicyBundle,
    PolicyDocument,
    RuleDefinition,
    Scope,
    Segment,
    Stage,
)


class Eligibility(StrEnum):
    ELIGIBLE = "eligible"
    NOT_APPROVED = "not_approved"
    INCOMPLETE = "incomplete"
    OUT_OF_EFFECTIVE_DATE = "out_of_effective_date"
    NOT_APPLICABLE = "not_applicable"
    AMBIGUOUS = "ambiguous"
    UNKNOWN_RULE = "unknown_rule"


@dataclass(frozen=True)
class TrustedApproval:
    """An attestation supplied by a trusted caller, never loaded from registry JSON."""

    bundle_hash: str
    policy_document: PolicyDocument
    rule_id: str
    rule_version: str
    approval: Approval


@dataclass(frozen=True)
class LoadedBundle:
    definition: PolicyBundle
    content_hash: str


@dataclass(frozen=True)
class Selection:
    state: Eligibility
    rule: RuleDefinition | None = None
    bundle: LoadedBundle | None = None


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_number(value: str) -> NoReturn:
    raise ValueError(f"unsupported JSON number {value!r}; use exact decimal strings")


def _load_bundle(source: str) -> LoadedBundle:
    data = json.loads(
        source,
        object_pairs_hook=_unique_object,
        parse_float=_reject_number,
        parse_constant=_reject_number,
    )
    canonical = json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return LoadedBundle(
        PolicyBundle.model_validate_json(canonical),
        hashlib.sha256(canonical.encode("ascii")).hexdigest(),
    )


def _scopes_overlap(first: Scope, second: Scope) -> bool:
    same_segment = first.segment == second.segment or "any" in (first.segment, second.segment)
    same_stage = first.stage == second.stage or "any" in (first.stage, second.stage)
    return (
        same_segment
        and same_stage
        and (first.effective_until is None or second.effective_from < first.effective_until)
        and (second.effective_until is None or first.effective_from < second.effective_until)
    )


@dataclass(frozen=True, init=False)
class PolicyRegistry:
    bundles: tuple[LoadedBundle, ...]
    _trusted: tuple[TrustedApproval, ...]

    def __init__(self, *sources: str, trusted_approvals: tuple[TrustedApproval, ...] = ()) -> None:
        # The public constructor derives hashes itself; it does not accept a caller's hash.
        object.__setattr__(self, "bundles", tuple(_load_bundle(source) for source in sources))
        object.__setattr__(self, "_trusted", tuple(trusted_approvals))
        self._check_versions()

    def _check_versions(self) -> None:
        identities: set[tuple[str, str]] = set()
        scopes: dict[str, list[Scope]] = {}
        for bundle in self.bundles:
            for rule in bundle.definition.rules:
                identity = (rule.rule_id, rule.rule_version)
                if identity in identities:
                    raise ValueError(f"duplicate rule version: {rule.rule_id}/{rule.rule_version}")
                identities.add(identity)
                if rule.status == "approved" and rule.scope is not None:
                    scopes.setdefault(rule.rule_id, []).append(rule.scope)
        for rule_id, versions in scopes.items():
            if any(_scopes_overlap(a, b) for a, b in combinations(versions, 2)):
                raise ValueError(f"overlapping approved rule versions: {rule_id}")

    @classmethod
    def from_json(
        cls, *sources: str, trusted_approvals: tuple[TrustedApproval, ...] = ()
    ) -> "PolicyRegistry":
        return cls(*sources, trusted_approvals=trusted_approvals)

    def _is_trusted(self, rule: RuleDefinition, bundle: LoadedBundle, as_of: date) -> bool:
        document = bundle.definition.policy_document
        approval = rule.approval
        return (
            rule.status == "approved"
            and document is not None
            and approval is not None
            and approval.approved_at.astimezone(UTC).date() <= as_of
            and TrustedApproval(
                bundle.content_hash, document, rule.rule_id, rule.rule_version, approval
            )
            in self._trusted
        )

    def select(
        self,
        rule_id: str,
        *,
        as_of: date,
        segment: Segment | None = None,
        stage: Stage | None = None,
    ) -> Selection:
        """Select using a supplied appraisal date and scope; never use wall-clock time."""
        for name, value, allowed in (
            ("segment", segment, get_args(Segment)),
            ("stage", stage, get_args(Stage)),
        ):
            if value is not None and (not isinstance(value, str) or value not in allowed):
                raise ValueError(f"invalid selection {name}: {value!r}; expected one of {allowed}")

        found = trusted = effective = False
        matches: list[Selection] = []
        for bundle in self.bundles:
            for rule in bundle.definition.rules:
                if rule.rule_id != rule_id:
                    continue
                found = True
                if not self._is_trusted(rule, bundle, as_of):
                    continue
                trusted = True
                scope = rule.scope
                if scope is None:
                    continue
                if as_of < scope.effective_from or (
                    scope.effective_until is not None and as_of >= scope.effective_until
                ):
                    continue
                effective = True
                if segment is not None and scope.segment not in ("any", segment):
                    continue
                if stage is not None and scope.stage not in ("any", stage):
                    continue
                incomplete = (scope.segment != "any" and segment is None) or (
                    scope.stage != "any" and stage is None
                )
                state = Eligibility.INCOMPLETE if incomplete else Eligibility.ELIGIBLE
                matches.append(Selection(state, rule, bundle))

        if len(matches) > 1:
            return Selection(Eligibility.AMBIGUOUS)
        if matches:
            return matches[0]
        if effective:
            return Selection(Eligibility.NOT_APPLICABLE)
        if trusted:
            return Selection(Eligibility.OUT_OF_EFFECTIVE_DATE)
        return Selection(Eligibility.NOT_APPROVED if found else Eligibility.UNKNOWN_RULE)
