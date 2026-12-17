# Financial Calculation Engine — Overview

## Purpose and scope

The engine converts eligible canonical extracted facts into deterministic financial metrics. It performs no LLM arithmetic and does not make investment decisions. Evidence remains attached to every input, while calculation status and lifecycle freshness are stored separately.

## End-to-end flow

1. Extraction persists canonical facts, exact normalized/original Decimal text, units, periods, entity, accounting basis, evidence, and validation status.
2. `CalculationInput.from_extracted_field()` adapts persisted facts without converting Decimal values to float.
3. `run_calculations()` in `backend/app/calculations/service.py` selects only canonical facts. Missing, ambiguous, review-required, malformed, and legacy precision-limited inputs block.
4. Existing calculation functions produce `CalculationResult` contracts; P/E uses diluted FY2026 EPS only, matching the field catalogue's reported P/E basis.
5. `persist_result()` stores an exact result string, versioned JSON audit payload, and an exact-only Numeric compatibility projection. Snapshot uniqueness prevents duplicate rows.
6. `POST /api/runs/{run_id}/calculations` refreshes results; `GET /api/runs/{run_id}/metrics` returns all immutable revisions with freshness state.

## Components

| Component | Responsibility |
|---|---|
| `app/calculations/contracts.py` | Input, lineage, result, and status contracts |
| `app/calculations/validation.py` | Shared validation and structured issues |
| `growth.py`, `margins.py`, `ratios.py`, `share_capital.py` | Existing deterministic formulas |
| `valuation.py` | Diluted FY2026 EPS P/E at band floor/cap |
| `anchor.py` | Reconcile investor-level shares and the letter total before recording allocation and concentration |
| `service.py` | Run-scoped deterministic selection and orchestration |
| `persistence.py` | Exact serialization, fingerprints, idempotency, revisions |
| `api/metrics.py` | Run-scoped execute/retrieve endpoints |
| `models.py`, Alembic `0005` | Exact and versioned result storage |

## Supported calculations

Revenue growth, PAT growth, EBITDA margin, PAT margin, ROE, debt-to-equity, post-issue shares, [free float and proposed bank holding](formula-catalogue.md#holding-inputs), post-issue market-cap floor/cap, diluted-EPS P/E floor/cap and [anchor allocation and concentration](formula-catalogue.md#anchor-inputs). Basic and diluted reported EPS remain extracted facts. Valuation uses diluted EPS only.

## Setup and execution

Use the normal backend setup and migrate explicitly with `alembic upgrade head` after reviewing migration `0005`. The application does not apply migrations. To calculate an existing run, call `POST /api/runs/{run_id}/calculations`; fetch persisted history with `GET /api/runs/{run_id}/metrics`.

## Status

Calculation execution is explicit, not yet a node in the automatic LangGraph extraction workflow. See [known limitations](testing-and-limitations.md).
