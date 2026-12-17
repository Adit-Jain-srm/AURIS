"""Strict, immutable contracts for versioned policy definitions."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.extraction.units import Unit

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
RuleId = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_-]{0,15}$")]
RuleVersion = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Evaluator = Literal[
    "credit_rating",
    "market_cap",
    "profitability",
    "free_float",
    "bank_holding",
    "concentration",
    "stop_loss",
    "exposure_limit",
]
Segment = Literal["mainboard", "sme"]
Stage = Literal["appraisal", "allotment", "post_acquisition"]


def _decimal_text(value: object) -> Decimal:
    if not isinstance(value, str):
        raise ValueError("financial thresholds must be decimal strings")
    # Decimal accepts whitespace, underscores and Unicode digits; the registry does not.
    if re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value) is None:
        raise ValueError("financial thresholds must be finite decimal strings")
    return Decimal(value)


ExactDecimal = Annotated[Decimal, BeforeValidator(_decimal_text)]
Minimum = Literal["gt", "gte"]
Maximum = Literal["lt", "lte"]


class PolicyContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class PolicyDocument(PolicyContract):
    document_id: Text
    version: Text
    sha256: Sha256


class Clause(PolicyContract):
    reference: Text
    evidence_refs: Annotated[tuple[Text, ...], Field(min_length=1)]


class Approval(PolicyContract):
    approver_id: Text
    reference: Text
    approved_at: AwareDatetime


class Scope(PolicyContract):
    segment: Segment | Literal["any"]
    stage: Stage | Literal["any"]
    effective_from: date
    effective_until: date | None = None

    @model_validator(mode="after")
    def check_interval(self) -> "Scope":
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValueError("effective_until must be after effective_from")
        return self


class Precision(PolicyContract):
    basis: Literal["as_reported", "unrounded", "round_half_up"]
    decimal_places: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def check_scale(self) -> "Precision":
        if (self.basis == "round_half_up") != (self.decimal_places is not None):
            raise ValueError("decimal_places is required only for round_half_up")
        return self


class RatingSettings(PolicyContract):
    evaluator: Literal["credit_rating"]
    operator: Minimum
    threshold: Text
    rating_scale_ref: Text
    accepted_outlooks: Annotated[tuple[Text, ...], Field(min_length=1)]
    max_age_days: Annotated[int, Field(ge=0)]


class MarketCapSettings(PolicyContract):
    evaluator: Literal["market_cap"]
    operator: Minimum
    threshold: ExactDecimal
    unit: Literal[Unit.INR_CRORE]
    precision: Precision
    price_basis: Literal["band_floor", "band_cap", "final_issue_price"]


class ProfitabilitySettings(PolicyContract):
    evaluator: Literal["profitability"]
    operator: Minimum
    threshold: Annotated[int, Field(gt=0)]
    unit: Literal[Unit.COUNT]
    profit_measure: Literal["pat", "pbt"]
    accounting_basis: Text
    period_basis: Literal["full_fiscal_years", "includes_stubs"]
    profit_definition_ref: Text


class FreeFloatSettings(PolicyContract):
    evaluator: Literal["free_float"]
    operator: Minimum
    threshold: ExactDecimal
    unit: Literal[Unit.PERCENT]
    precision: Precision
    public_holding_definition_ref: Text
    denominator_definition_ref: Text


class BankHoldingSettings(PolicyContract):
    evaluator: Literal["bank_holding"]
    operator: Maximum
    threshold: ExactDecimal
    unit: Literal[Unit.PERCENT]
    precision: Precision
    holding_definition_ref: Text
    denominator_definition_ref: Text


class ConcentrationSettings(PolicyContract):
    evaluator: Literal["concentration"]
    operator: Maximum
    threshold: ExactDecimal
    unit: Literal[Unit.INR_CRORE]
    precision: Precision
    exposure_scope: Literal["industry", "group", "industry_and_group"]
    exposure_definition_ref: Text


class StopLossSettings(PolicyContract):
    evaluator: Literal["stop_loss"]
    operator: Minimum
    threshold: ExactDecimal
    unit: Literal[Unit.PERCENT]
    precision: Precision
    acquisition_price_definition_ref: Text
    market_price_source_ref: Text


class ExposureLimitSettings(PolicyContract):
    evaluator: Literal["exposure_limit"]
    operator: Maximum
    threshold: ExactDecimal
    unit: Literal[Unit.INR_CRORE, Unit.PERCENT]
    precision: Precision
    exposure_scope: Literal["issuer", "annual", "industry", "group", "aggregate"]
    exposure_definition_ref: Text
    limit_base_ref: Text | None = None

    @model_validator(mode="after")
    def check_limit_base(self) -> "ExposureLimitSettings":
        if self.unit == Unit.PERCENT and self.limit_base_ref is None:
            raise ValueError("percentage exposure limits require a limit_base_ref")
        return self


Settings = Annotated[
    RatingSettings
    | MarketCapSettings
    | ProfitabilitySettings
    | FreeFloatSettings
    | BankHoldingSettings
    | ConcentrationSettings
    | StopLossSettings
    | ExposureLimitSettings,
    Field(discriminator="evaluator"),
]


class RuleDefinition(PolicyContract):
    rule_id: RuleId
    rule_version: RuleVersion
    name: Text
    description: Text
    evaluator: Evaluator
    status: Literal["draft", "approved", "retired"]
    unresolved: tuple[Text, ...] = ()
    settings: Settings | None = None
    scope: Scope | None = None
    requirement: Literal["mandatory", "optional"] | None = None
    clause: Clause | None = None
    approval: Approval | None = None

    @model_validator(mode="after")
    def check_definition(self) -> "RuleDefinition":
        if self.settings is not None and self.settings.evaluator != self.evaluator:
            raise ValueError("settings must match the rule evaluator")
        if self.status == "approved" and (
            self.unresolved
            or self.settings is None
            or self.scope is None
            or self.requirement is None
            or self.clause is None
            or self.approval is None
        ):
            raise ValueError("approved rules must be complete, with clause and approval provenance")
        return self


class PolicyBundle(PolicyContract):
    schema_version: Literal["auris.policy-registry/1"]
    policy_document: PolicyDocument | None = None
    rules: Annotated[tuple[RuleDefinition, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def check_bundle(self) -> "PolicyBundle":
        ids = {rule.rule_id for rule in self.rules}
        if len(ids) != len(self.rules):
            raise ValueError("duplicate rule ID within bundle")
        if self.policy_document is None and any(rule.status == "approved" for rule in self.rules):
            raise ValueError("approved rules require a policy document version and SHA-256")
        return self
