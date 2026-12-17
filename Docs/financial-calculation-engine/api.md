# Metrics API

Both endpoints are scoped to an existing run. They are synchronous and do not trigger extraction or database migrations.

## Execute or refresh

`POST /api/runs/{run_id}/calculations`

No request body. Returns one result per supported metric (13 total), including blocked results. The call is idempotent for identical formula/engine/input snapshots. Changed snapshots create revisions. A missing run returns 404; database persistence failures return 500.

When re-extraction replaces fields, refresh calculations before following links. Use the top-level `lineage` on fresh results for current field IDs. The immutable `result_payload` records the original IDs.

## Retrieve results and history

`GET /api/runs/{run_id}/metrics`

Returns all calculation revisions and legacy Metric rows. Legacy rows have null exact/new fields and are not assigned invented historical statuses. New results expose `exact_value`, `unit`, `formula_id`, `formula_version`, `engine_version`, `calculation_status`, `freshness_status`, `warnings`, `validation_issues`, `blocking_reasons`, `lineage`, `revision`, `snapshot_hash`, and `computed_at`, alongside compatibility properties.

Computed response excerpt:

```json
{"metric_key":"financial.revenue_growth","exact_value":"12.34","unit":"percent","formula_id":"financial.revenue_growth.v1","formula_version":"1","calculation_status":"computed","freshness_status":"fresh","warnings":[],"blocking_reasons":[],"lineage":[{"field_key":"fin.revenue_from_operations","normalized_value":"112.34","evidence_id":"ev_example"}],"revision":1}
```

Blocked response excerpt:

```json
{"metric_key":"financial.pat_growth","exact_value":null,"calculation_status":"blocked","freshness_status":"fresh","blocking_reasons":["missing_input"],"validation_issues":[{"reason":"missing_input","field_key":"fin.pat","detail":"mandatory calculation input is missing"}]}
```

The exact response model appears in `/docs`. Basic and diluted EPS remain available through the existing run-fields endpoint; P/E does not fall back to weighted-average EPS.
