# Formula catalogue

The [calculation service](../../backend/app/calculations/service.py) implements 19 metrics at formula version `1`. Arithmetic uses `Decimal`; percentage and P/E outputs are rounded only at the end to `0.01` with `ROUND_HALF_UP`. Monetary inputs are normalized to INR crore by the existing unit utility. Share counts and per-share prices retain their native units.

| Formula ID / metric | Formula | Required canonical inputs | Output | Period and basis |
|---|---|---|---|---|
| `financial.revenue_growth.v1` / `financial.revenue_growth` | `(current − previous) / previous × 100` | `fin.revenue_from_operations` twice | percent | Same supported type and duration; current ends later; same entity and accounting basis. Two periods must remain after year selection. |
| `financial.pat_growth.v1` / `financial.pat_growth` | `(current − previous) / previous × 100` | `fin.pat` twice | percent | As above; negative/zero previous PAT blocks. |
| `financial.ebitda_margin.v1` / `financial.ebitda_margin` | EBITDA / revenue × 100 | `kpi.ebitda`, `fin.revenue_from_operations` | percent | Exact compatible reporting period; matching basis/entity. |
| `financial.pat_margin_total_income.v1` / `financial.pat_margin_total_income` | PAT / total income × 100 | `fin.pat`, `fin.total_income` | percent | Exact compatible reporting period; matching basis/entity. |
| `financial.roe_average_equity.v1` / `financial.roe_average_equity` | PAT / `((opening equity + closing equity)/2)` × 100 | `fin.pat`, `fin.total_equity` at exact start and end | percent | PAT FY/stub with explicit boundaries; equity AS_AT dates match exact boundaries; same entity and basis. |
| `financial.debt_to_equity.v1` / `financial.debt_to_equity` | (long + short borrowings) / total equity | `fin.borrowings_long_term`, `fin.borrowings_short_term`, `fin.total_equity` | times | Same exact period, entity, and accounting basis. Lease liabilities excluded. |
| `capital.post_issue_shares.v1` / `capital.post_issue_shares` | pre-offer + fresh issue | `capital.pre_offer_shares`, `issue.fresh_issue_shares`; reconcile `capital.post_offer_shares` | shares | Issue-level. OFS excluded; extracted post-offer count must match exactly. |
| `holding.free_float_pct.v1` / `holding.free_float_pct` | eligible post-issue free float shares / reconciled shares × 100 | share inputs above and `holding.free_float_shares` | percent | A reported count after exclusions is required. |
| `holding.bank_post_issue_pct.v1` / `holding.bank_post_issue_pct` | (existing + proposed allotment) / reconciled shares × 100 | share inputs above, `holding.bank_existing_shares`, `holding.bank_proposed_allotment_shares` | percent | Proposed bank position on a post-issue share basis. |
| `valuation.post_issue_market_cap_floor.v1` / `valuation.post_issue_market_cap_floor` | reconciled shares × low price / 10,000,000 | share inputs above, `issue.price_band_low`, `issue.price_band_high` | INR crore | Issue-level; both positive endpoints required and low < high. |
| `valuation.post_issue_market_cap_cap.v1` / `valuation.post_issue_market_cap_cap` | reconciled shares × high price / 10,000,000 | share inputs above, `issue.price_band_low`, `issue.price_band_high` | INR crore | Same requirements. |
| `valuation.pe_floor_diluted.v1` / `valuation.pe_floor_diluted` | floor price / diluted EPS | `issue.price_band_low`, `fin.eps_diluted` | times | Current catalogue states reported P/E uses FY2026 diluted EPS. |
| `valuation.pe_cap_diluted.v1` / `valuation.pe_cap_diluted` | cap price / diluted EPS | `issue.price_band_high`, `fin.eps_diluted` | times | Same selection. |
| `anchor.largest_allocation_pct.v1` / `anchor.largest_allocation_pct` | 100 × largest investor share count / total anchor shares | `anchor.investor_shares`, `anchor.total_shares` | percent | One reconciled letter. |
| `anchor.allocation_crore.v1` / `anchor.allocation_crore` | total anchor shares × price per share / 10,000,000 | same share counts, `anchor.allocation_price`, `anchor.letter_total_amount` | INR crore | Require exact agreement with the printed amount before rounding. |
| `exposure.headroom_internal_pct.v1` / `exposure.headroom_internal_pct` | internal limit − utilisation | Internal limit and utilisation | percentage points | Same exposure deck |
| `exposure.headroom_regulatory_pct.v1` / `exposure.headroom_regulatory_pct` | regulatory limit − utilisation | Regulatory limit and utilisation | percentage points | Same exposure deck |
| `exposure.headroom_internal_crore.v1` / `exposure.headroom_internal_crore` | exposure × (internal limit − utilisation) / utilisation | Exposure, internal limit and utilisation | INR crore | Same deck, positive utilisation |
| `exposure.headroom_regulatory_crore.v1` / `exposure.headroom_regulatory_crore` | exposure × (regulatory limit − utilisation) / utilisation | Exposure, regulatory limit and utilisation | INR crore | Same deck, positive utilisation |

## Exposure headroom

The [exposure calculator](../../backend/app/calculations/exposure.py) uses `exposure.capital_market_total`, `exposure.utilisation_pct_networth` and the applicable `exposure.limit_internal_pct_networth` or `exposure.limit_regulatory_pct_networth`. The percentage difference is in points. A crore result requires a usable utilisation denominator. Negative headroom is reported and flagged. These figures describe the reported exposure. A policy verdict requires a separate determination.

## Anchor inputs

Use valid, cited canonical facts from a single letter. Each named investor occurs once after
case and whitespace normalisation. Positive whole share counts must sum to the positive
letter total. Category and scheme subtotals would double count those shares and are excluded.
An absent or inconsistent price or amount blocks the money result independently of the share
distribution. Both outputs use half-up rounding to two places. Concentration describes the
largest named investor in that allocation. R06 requires separate approved group mappings and
exposure limits.

## Holding inputs

The market snapshot can supply a line such as `Post-issue free float shares: 1,250,000`.
The capital market exposure deck can supply `Bank existing shares: 10,000` and
`Bank proposed allotment shares: 15,000`. Each label and its whole-share count must be
on a separate line. These synthetic examples illustrate the supported layout.

Both metrics require the pre-offer count plus fresh shares to match a positive post-offer
count. Missing counts, conflicting readings, mixed issuers and holdings above 100% block
the result. A printed zero is valid. Pre-offer public ownership cannot establish free float.
The reporting basis follows the proposed [R04 and R05 definitions](../contracts/policy-rules.md).
Policy owners still need to confirm exclusions, group scope, denominator and timing.
These percentages carry no compliance verdict.

## Validation notes

All formulas block missing, invalid, non-canonical, unsupported-unit, missing-evidence, or invalid-period inputs. Growth blocks a zero prior denominator; negative prior PAT blocks, while negative revenue is allowed with warning. Margin negative denominators are allowed with their metric-specific warning; zero blocks. ROE blocks zero/negative average equity. Debt-to-equity blocks zero/negative equity and negative borrowing components. Share calculation blocks negative counts and any mismatch. Market cap requires positive shares/prices and ordered band endpoints. P/E blocks zero or negative diluted EPS and non-positive prices. When both endpoints are present, both P/E results require an ordered band and cite both prices. All share and valuation inputs must agree on the issuer.

The [period selector](api.md#execute-or-refresh) narrows multi-year inputs first. Remaining ambiguity in period, entity or accounting basis blocks that result. EPS calculation is unavailable if there is not exactly one eligible FY2026 diluted EPS fact. The unperiodized `valuation.eps_weighted_diluted` field is never used as a fallback.
