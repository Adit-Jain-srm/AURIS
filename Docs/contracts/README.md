# AURIS contracts

The agreements every part of AURIS builds against. Where a contract is defined in code, the code
is the source of truth and generated schema and catalogue files have regression tests.

| Contract | Where |
|---|---|
| Implementation boundaries | this page |
| Source inventory (what documents are needed, and their status) | this page |
| Field inventory: every fact, its unit, period, authoritative source and output section | [`FIELD_CATALOGUE.md`](../../backend/app/extraction/FIELD_CATALOGUE.md) (generated; test-checked) |
| Records, DB schema, evidence IDs, state transitions, API routes, worker contract, fixture formats | [`data-contracts.md`](data-contracts.md) |
| Policy rules R01–R07 and their unresolved definitions | [`policy-rules.md`](policy-rules.md) |
| JSON Schemas (worker output, candidate, vision answer, vision replay, answer key) | [`schemas/`](schemas) (generated; test-checked) |

## Implementation boundaries

[System architecture](../architecture.md) · [Review workflow](../review-orchestration.md) · [Policy registry](policy-registry.md)

| Producer | Records and guarantees |
| --- | --- |
| Ingestion | Documents, numbered pages and source evidence. A duplicate file hash is rejected. |
| Extraction | Candidate and canonical facts, supporting regions and exceptions. Extraction reads ingestion text so it cannot reuse its own citations as input. |
| Calculation | [Versioned metrics](../financial-calculation-engine/overview.md) from eligible facts. Invalid or ambiguous inputs return blocking reasons. |
| Policy | Seven draft rules, input snapshots and separate human determinations. Unconfirmed definitions require manual review. |
| Review | Corrections supersede prior rows. A decision records the actor and reason. Changed inputs invalidate dependent results and sign-offs. |
| Exports | Draft workbook, note in DOCX and PDF, exception report and audit ZIP. Downloading a release requires a current approval and separate release action. |

The optional [vision fallback](data-contracts.md#vision-llm-fallback) and [narrative provider](data-contracts.md#ai-generated-analysis-narrative_sections) are disabled by default. A model reading requires review. All financial arithmetic goes through the calculation engine. The software never makes an investment decision or executes a trade.

## Source inventory

The [synthetic packet](../../fixtures/synthetic/packet/documents) exercises every reader. The [private packet guide](../../usecase%202_IPO%20Working%20Note6811419/README.md) covers the supplied documents and reference templates.

| Required source | Document type | Extraction worker | Synthetic stand-in (`fixtures/synthetic/packet/`) |
|---|---|---|---|
| Approved Tonbo RHP | `rhp` | `rhp` | `rhp.pdf` |
| Price-band advertisements | `price_band_ad` | `offer_ads` | `price_band_ad.pdf` (scanned) |
| NSE / post-anchor snapshots | `market_snapshot` | `market` | `nse_parameters.pdf` |
| Anchor allocation letter | `anchor_letter` | `anchor` | `anchor_allocation.pdf` |
| Licensed rating rationale | `rating_rationale` | `rating` | `rating_rationale.pdf` |
| Scanned investment policy | `investment_policy` | `policy` | `investment_policy.pdf` (scanned) |
| CME exposure data | `cme_exposure` | `exposure` | `cme_exposure.pptx` |
| Sample IPO Working template | `template_ipo_working` | none (registered only) | [Generated workbook](../../frontend/public/examples/ipo-working.xlsx) |
| Sample IC Note template | `template_ic_note` | none (registered only) | [Generated note](../../frontend/public/examples/ic-note.docx) |

The fixture layouts were written alongside the readers. Use the [rehearsal](../mvp-readiness.md) for reproducibility and the [scorecard](../evaluation-scorecard.md) for development results.
