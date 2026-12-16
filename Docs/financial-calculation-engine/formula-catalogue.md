# Formula catalogue

All formula versions are currently `1`. Arithmetic uses `Decimal`; percentage and P/E outputs are rounded only at the end to `0.01` with `ROUND_HALF_UP`. Monetary inputs are normalized to INR crore by the existing unit utility. Share counts and per-share prices retain their native units.

| Formula ID / metric | Formula | Required canonical inputs | Output | Period and basis |
|---|---|---|---|---|
| `financial.revenue_growth.v1` / `financial.revenue_growth` | `(current − previous) / previous × 100` | `fin.revenue_from_operations` twice | percent | Same supported type and duration; current ends later; same entity and accounting basis. Exactly two periods must be available to orchestration. |
| `financial.pat_growth.v1` / `financial.pat_growth` | `(current − previous) / previous × 100` | `fin.pat` twice | percent | As above; negative/zero previous PAT blocks. |
| `financial.ebitda_margin.v1` / `financial.ebitda_margin` | EBITDA / revenue × 100 | `kpi.ebitda`, `fin.revenue_from_operations` | percent | Exact compatible reporting period; matching basis/entity. |
| `financial.pat_margin_total_income.v1` / `financial.pat_margin_total_income` | PAT / total income × 100 | `fin.pat`, `fin.total_income` | percent | Exact compatible reporting period; matching basis/entity. |
| `financial.roe_average_equity.v1` / `financial.roe_average_equity` | PAT / `((opening equity + closing equity)/2)` × 100 | `fin.pat`, `fin.total_equity` at exact start and end | percent | PAT FY/stub with explicit boundaries; equity AS_AT dates match exact boundaries; same entity and basis. |
| `financial.debt_to_equity.v1` / `financial.debt_to_equity` | (long + short borrowings) / total equity | `fin.borrowings_long_term`, `fin.borrowings_short_term`, `fin.total_equity` | times | Same exact period, entity, and accounting basis. Lease liabilities excluded. |
| `capital.post_issue_shares.v1` / `capital.post_issue_shares` | pre-offer + fresh issue | `capital.pre_offer_shares`, `issue.fresh_issue_shares`; reconcile `capital.post_offer_shares` | shares | Issue-level. OFS excluded; extracted post-offer count must match exactly. |
| `valuation.post_issue_market_cap_floor.v1` / `valuation.post_issue_market_cap_floor` | reconciled shares × low price / 10,000,000 | share inputs above, `issue.price_band_low`, `issue.price_band_high` | INR crore | Issue-level; both positive endpoints required and low < high. |
| `valuation.post_issue_market_cap_cap.v1` / `valuation.post_issue_market_cap_cap` | reconciled shares × high price / 10,000,000 | share inputs above, `issue.price_band_low`, `issue.price_band_high` | INR crore | Same requirements. |
| `valuation.pe_floor_diluted.v1` / `valuation.pe_floor_diluted` | floor price / diluted EPS | `issue.price_band_low`, `fin.eps_diluted` | times | Current catalogue states reported P/E uses FY2026 diluted EPS. |
| `valuation.pe_cap_diluted.v1` / `valuation.pe_cap_diluted` | cap price / diluted EPS | `issue.price_band_high`, `fin.eps_diluted` | times | Same selection. |

## Validation notes

All formulas block missing, invalid, non-canonical, unsupported-unit, missing-evidence, or invalid-period inputs. Growth blocks a zero prior denominator; negative prior PAT blocks, while negative revenue is allowed with warning. Margin negative denominators are allowed with their metric-specific warning; zero blocks. ROE blocks zero/negative average equity. Debt-to-equity blocks zero/negative equity and negative borrowing components. Share calculation blocks negative counts and any mismatch. Market cap requires positive shares/prices and ordered band endpoints. P/E blocks zero or negative diluted EPS and non-positive prices.

The orchestration layer blocks when multiple facts remain possible; it does not silently choose a period, entity, or accounting basis. EPS calculation is unavailable if there is not exactly one eligible FY2026 diluted EPS fact. The unperiodized `valuation.eps_weighted_diluted` field is never used as a fallback.
