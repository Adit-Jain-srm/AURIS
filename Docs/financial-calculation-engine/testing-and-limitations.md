# Testing and known limitations

## Test coverage

`tests/test_calculations.py` covers formula behavior and financial validation. `test_calculation_persistence.py` covers exact string round trips, Numeric compatibility, status/warning/issue/lineage preservation, idempotency, revisions, and formula/engine identity. `test_calculation_service.py` covers missing inputs and rejection of legacy precision-limited facts. `test_calculation_api.py` covers run scope, execution, retrieval, and idempotent requests. Existing extraction, reconciliation, and API regression tests remain part of the backend suite.

Run from `backend/`:

```powershell
..\.venv\Scripts\python.exe -m pytest tests/test_calculations.py tests/test_calculation_persistence.py tests/test_calculation_service.py tests/test_calculation_api.py -q
..\.venv\Scripts\python.exe -m pytest tests -q
..\.venv\Scripts\python.exe -m ruff check app tests
..\.venv\Scripts\python.exe -m compileall -q app tests
git diff --check
```

## Limitations

- Calculation execution is explicit by API; the existing LangGraph extraction workflow is not changed to run calculations automatically.
- The service returns one result per formula and blocks ambiguous multi-period/entity/basis single-metric selection. Growth accepts exactly two period facts; larger histories require an explicit period-selection request in a future API.
- Diluted P/E uses the catalogued FY2026 reported basis. EPS from other periods, multiple FY2026 candidates, or only the unperiodized weighted EPS field block. Basic EPS remains a reported fact, not a diluted valuation fallback.
- Historical extracted rows with only Numeric values cannot recover lost precision and therefore block when used by the new service until re-extracted with exact fields.
- `CONDITIONAL` and `MANUAL_REVIEW` are faithfully persistable, but the engine has no policy layer to generate them.
- Migration `0005` must be applied by an operator. No migration or frontend build is performed by this change.
