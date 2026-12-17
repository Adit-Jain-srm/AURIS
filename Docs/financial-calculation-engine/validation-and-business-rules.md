# Validation and business rules

## Statuses

`calculation_status` preserves `computed`, `blocked`, `conditional`, or `manual_review`. `freshness_status` is independently `fresh` or `stale`. The old `Metric.status` remains a compatibility projection: computed maps to COMPUTED; all non-computed calculation statuses map conservatively to BLOCKED; a superseded snapshot maps to STALE. The exact calculation status is authoritative for new rows.

## Input eligibility

Only `FieldRole.CANONICAL` facts are selected. Existing validators also require `ValidationStatus.VALID`, evidence, compatible units, and valid required periods. `NEEDS_REVIEW`, INVALID, placeholders, missing evidence, and unsupported metadata block. Exact normalized/original Decimal strings are required for financial input rows; legacy rows without them block rather than silently using potentially rounded Numeric values.

## Selection and compatibility

Facts are loaded in deterministic order, but ordering is never used to resolve semantic ambiguity. Growth needs exactly two revenue/PAT periods; the earlier and later facts are assigned previous/current, and calculator validation checks period type, duration, ordering, entity, and basis. For single-period metrics the service requires a unique canonical fact per required key. ROE selects only balance-sheet facts exactly AS_AT the explicit PAT start/end dates. If selection is ambiguous, a structured INVALID_FACT or PERIOD_INCOMPATIBLE issue is produced.

## Missing, invalid, and reconciliation cases

Missing facts are passed as missing calculator inputs and become structured BLOCKED results. Adaptation errors become INVALID_FACT issues with the raw exact text in the issue where available. Share-count reconciliation remains independent and exact; a mismatch blocks both market-cap formulas. No extraction review exception is silently treated as approval.

## Conditional/manual review

Existing calculator functions emit COMPUTED or BLOCKED only. Persistence preserves CONDITIONAL and MANUAL_REVIEW should a future caller provide them, but orchestration does not synthesize either status without an approved policy rule. Legacy status projection never represents them as computed.
