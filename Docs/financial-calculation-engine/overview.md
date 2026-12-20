# Financial calculation engine

## Purpose and scope

The engine converts eligible canonical extracted facts into deterministic financial metrics. It performs no LLM arithmetic and does not make investment decisions. Evidence remains attached to every input, while calculation status and lifecycle freshness are stored separately.

[Formulas](formula-catalogue.md) · [API](api.md) · [Validation](validation-and-business-rules.md) · [Persistence](persistence-and-audit.md) · [Tests](testing-and-limitations.md)

## End-to-end flow

1. Extraction persists canonical facts, exact normalized/original Decimal text, units, periods, entity, accounting basis, evidence, and validation status.
2. `CalculationInput.from_extracted_field()` adapts persisted facts without converting Decimal values to float.
3. `run_calculations()` in `backend/app/calculations/service.py` selects only canonical facts. Missing, ambiguous, review-required, malformed, and legacy precision-limited inputs block.
4. Calculation functions produce `CalculationResult` contracts; P/E uses diluted FY2026 EPS only, matching the field catalogue's reported P/E basis.
5. `persist_result()` stores an exact result string, versioned JSON audit payload, and an exact-only Numeric compatibility projection. Snapshot uniqueness prevents duplicate rows.
6. `POST /api/runs/{run_id}/calculations` refreshes results; `GET /api/runs/{run_id}/metrics` returns all immutable revisions with freshness state.

## Components

| Component | Responsibility |
|---|---|
| `app/calculations/contracts.py` | Input, lineage, result, and status contracts |
| `app/calculations/validation.py` | Shared validation and structured issues |
| `growth.py`, `margins.py`, `ratios.py`, `share_capital.py` | Growth, margins, leverage and share reconciliation |
| `valuation.py` | Diluted FY2026 EPS P/E at band floor/cap |
| `anchor.py` | Reconcile investor-level shares and the letter total before recording allocation and concentration |
| `exposure.py` | Internal and regulatory headroom in percentage points and INR crore |
| `what_if.py` | Read-only price scenarios for valuation |
| `service.py` | Run-scoped deterministic selection and orchestration |
| `persistence.py` | Exact serialization, fingerprints, idempotency, revisions |
| `api/metrics.py` | Run-scoped execute/retrieve endpoints |
| `models.py`, Alembic `0005` | Exact and versioned result storage |

## Supported calculations

The [formula catalogue](formula-catalogue.md) covers **19 metrics**. Six describe financial performance and leverage, three cover capital and holdings, four cover valuation, two describe anchor allocations and four measure exposure headroom. The service retains blocked results alongside computed figures.

## Setup and execution

Run `alembic upgrade head` from `backend/` for a local installation. The [workflow](../../backend/app/workflow/graph.py) calculates metrics after recording the extraction manifest and before evaluating policy. A resumed review rechecks facts and recalculates affected results.

An analyst can [refresh metrics with a period choice](api.md) or preview another price. The [synthetic rehearsal](../mvp-readiness.md) checks the calculation path without staff credentials.
