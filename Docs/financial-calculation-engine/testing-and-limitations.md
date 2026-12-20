# Testing and known limitations

## Test coverage

`tests/test_calculations.py` covers formula behavior and financial validation. `test_calculation_persistence.py` covers exact string round trips, Numeric compatibility, status/warning/issue/lineage preservation, idempotency, revisions, and formula/engine identity. `test_calculation_service.py` covers missing inputs and rejection of legacy precision-limited facts. `test_calculation_api.py` covers run scope, execution, retrieval, and idempotent requests. Existing extraction, reconciliation, and API regression tests remain part of the backend suite.

Run from `backend/` with the [virtual environment](../development.md#run-the-api) active.

```sh
python -m pytest tests/test_calculations.py tests/test_calculation_persistence.py tests/test_calculation_service.py tests/test_calculation_api.py tests/test_exposure.py tests/test_anchor_calculations.py -q
python -m pytest tests -q
python -m ruff check app tests
python -m compileall -q app tests
git diff --check
```

## Limitations

- The graph runs calculations before policy review. [Period selection](api.md) supports current and prior years. Conflicting entities or bases still block affected metrics.
- Free float and proposed bank holding need explicitly labelled eligible share counts. A pre-issue holding cannot establish either result.
- Diluted P/E uses the catalogued FY2026 reported basis. EPS from other periods, multiple FY2026 candidates, or only the unperiodized weighted EPS field block. Basic EPS remains a reported fact, not a diluted valuation fallback.
- Historical extracted rows with only Numeric values cannot recover lost precision and therefore block when used by the new service until re-extracted with exact fields.
- The [spreadsheet check](../mvp-readiness.md#verify-the-spreadsheet) covers computed synthetic results. It cannot verify a formula whose required input is missing from that packet.
