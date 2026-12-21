# Persistence and audit design

## Schema and migration

[Migration 0005](../../backend/alembic/versions/0005_calculation_results.py) introduces exact financial inputs and versioned results. Apply the full migration chain with `alembic upgrade head`. New extraction columns `value_decimal_exact` and `original_value_exact` retain exact decimal strings. Metric columns include `exact_value`, formula ID/version, calculation and freshness status, snapshot hash, revision, and versioned `result_payload`. Existing Metric rows retain null new fields; no historical status or precision is inferred.

## Decimal policy

`exact_value` and every Decimal nested in JSON are canonical strings. JSON serializers never emit financial Decimals as JSON numbers. The existing `Numeric(38,10)` output is populated only if it represents the Decimal exactly; otherwise it is NULL. Input Numeric columns remain compatibility projections. Newly extracted values are exact in text columns; old rows without exact source values are blocked until re-extracted. The [metrics API](api.md) reads these revisions without running migrations.

## Payload and lineage

`result_payload.schema_version` is 1. It stores metric/formula/engine identity, exact result, unit, calculation status, warnings, all blocking reasons, structured validation issues, and ordered inputs. Each input contains source row ID, canonical field key, exact normalized/original values, units, period kind/start/end/months and label, entity, accounting basis, evidence/document IDs, source role, and validation status. The immutable `result_payload.inputs` preserves field IDs at calculation time.
The API's top-level `inputs` and `lineage` link to the current fields on fresh results.
Re-extraction marks the run's versioned results stale before replacing the source fields.
Recalculating an identical snapshot reconnects these live links without changing the original payload or revision.
Use the stored evidence IDs to trace historical snapshots whose field rows have been replaced.

## Identity, idempotency, and revisions

SHA-256 identity covers metric key, formula ID/version, engine version, calculation status/value, warnings/issues, and ordered source snapshot. Regenerated extracted row UUIDs are excluded; source/evidence identifiers and values remain included. Database uniqueness on `(run_id, metric_key, snapshot_hash)` prevents duplicate snapshots; `(run_id, metric_key, revision)` arbitrates revision numbers. Inserts use a savepoint and retry after a concurrent unique conflict. Same snapshot returns its existing row. Changed input or formula/engine version creates a new revision; older derived revisions become STALE while their result payload remains unchanged.

## Compatibility

Legacy `value`, `formula`, `status`, `blocked_reason`, `engine_version`, and `inputs` remain. The `value` is exact-only compatibility data and can be null where precision/scale exceeds Numeric(38,10). Existing legacy Metric records are not backfilled with calculation statuses or inferred fingerprints.

## Follow a changed value

Use `GET /api/runs/{run_id}/metrics` to compare revisions. Inspect `GET /api/runs/{run_id}/review/propagations` for the downstream changes and the [review audit](../review-orchestration.md#change-propagation) for the actor and reason. A recalculation does not restore an invalidated approval.
