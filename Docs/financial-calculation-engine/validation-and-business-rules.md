# Validation and business rules

## Statuses

`calculation_status` preserves `computed`, `blocked`, `conditional`, or `manual_review`. `freshness_status` is independently `fresh` or `stale`. The old `Metric.status` remains a compatibility projection: computed maps to COMPUTED; all non-computed calculation statuses map conservatively to BLOCKED; a superseded snapshot maps to STALE. The exact calculation status is authoritative for new rows.

## Input eligibility

Only `FieldRole.CANONICAL` facts are selected. Existing validators also require `ValidationStatus.VALID`, evidence, compatible units, and valid required periods. `NEEDS_REVIEW`, INVALID, placeholders, missing evidence, and unsupported metadata block. Exact normalized/original Decimal strings are required for financial input rows; legacy rows without them block rather than silently using potentially rounded Numeric values.

## Selection and compatibility

For multiple financial years, the [period selector](../../backend/app/calculations/service.py) honours `current_period` and `prior_period`. With no selection it uses the latest full year and the previous available full year. A default selection on ambiguous history carries a warning. Keys with a single fact retain that reading. If a requested year is absent from a multi-year series, the metric blocks.

Growth requires two eligible observations after selection. The validator checks their order, duration, entity and accounting basis. A single-period metric needs one eligible observation per key. ROE checks opening and closing equity against the PAT period boundaries. Remaining ambiguity produces a structured issue.

## Missing, invalid, and reconciliation cases

Missing facts are passed as missing calculator inputs and become structured BLOCKED results. Adaptation errors become INVALID_FACT issues with the raw exact text in the issue where available. Share-count reconciliation remains independent and exact; a mismatch blocks both market-cap formulas. No extraction review exception is silently treated as approval.

## Conditional/manual review

The calculation engine emits `computed` or `blocked`. The persistence model can also represent `conditional` and `manual_review`. The [policy workflow](../contracts/policy-rules.md) records its own outcomes separately. A computed amount does not imply a passing policy check.
