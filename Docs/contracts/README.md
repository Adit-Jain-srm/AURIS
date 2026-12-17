# AURIS contracts (Sprint 0: scope and contracts)

The agreements every part of AURIS builds against. Where a contract is defined in code, the code
is the source of truth and a test keeps the copy here in step with it.

| Contract | Where |
|---|---|
| MVP scope and dependency boundaries | this page |
| Source inventory (what documents are needed, and their status) | this page |
| Field inventory: every fact, its unit, period, authoritative source and output section | [`FIELD_CATALOGUE.md`](../../backend/app/extraction/FIELD_CATALOGUE.md) (generated; test-checked) |
| Records, DB schema, evidence IDs, state transitions, API routes, worker contract, fixture formats | [`data-contracts.md`](data-contracts.md) |
| Policy rules R01–R07 and their unresolved definitions | [`policy-rules.md`](policy-rules.md) |
| JSON Schemas (worker output, candidate, vision answer, vision replay, answer key) | [`schemas/`](schemas) (generated; test-checked) |

## MVP scope freeze (proposed; for team sign-off)

*AI extracts. Code calculates. Humans approve.* The MVP is the P0 path from the sprint plan
([issue #1](https://github.com/Adit-Jain-srm/AURIS/issues/1)):

upload → cited extraction → verification → Decimal metrics → policy → correction → recomputation → approval → export

| Area | In the MVP (P0) | State in this repository |
|---|---|---|
| Foundation (Sprint 0) | registry, SHA-256, native text + TOC, scanned-page OCR, evidence crops, dashboard, registry, evidence viewer, draft export templates | built and tested |
| Development gold set (Sprint 0) | 30+ manually verified fields with page references, kept apart from extraction inputs | synthetic key committed (78 facts, true by construction, not hand-checked against a real document); the Tonbo key is local, git-ignored, AI-assisted and **awaiting manual verification** |
| Extraction & verification (Sprint 1) | typed workers per document, JSON Schema contract, gated Vision-LLM fallback, candidates vs canonical facts, source hierarchy, conflict / missing / stale / redacted / chronology checks, unit, period, basis and share-denominator normalisation | built and tested on synthetic documents |
| Financial engine (Sprint 1) | one Decimal engine, ratios, valuation, share ledger and anchor allocation with formula lineage | 15 metrics with versioned results and blocking reasons, available through the [run API](../financial-calculation-engine/api.md) |
| Policy engine (Sprint 1) | R01–R07 returning Pass / Fail / Conditional / Manual Review | not built (the `policy_tests` table exists; rules listed as NOT EVALUATED in exports) |
| Review and approval (Sprint 2) | exception workbench, corrections as new rows, maker-checker, append-only audit | not built (the `review_events` table exists and is append-only) |
| Reports (Sprint 2) | IPO Working XLSX, IC Note DOCX, exception and audit reports | downloadable drafts, exception and compliance workbook, and audit ZIP. Policy, metric and review records appear when persisted |

**Out of the MVP (P2, start only after P0 is stable):** evidence graph, policy history and
replay, version diffs, dual-extractor arbitration, confidence calibration, drift monitoring,
entity resolution, scenario workspace, XBRL, live market adapters, OPA, SSO / RBAC, WORM
archive. **Never in scope:** automatic investment decisions or trades, live scraping without
authorisation, external model processing of confidential or licensed documents without
permission.

## Dependency boundaries

Each layer reads only the stored records of the layer before it, never the layer's internals.

```
ingestion ──▶ documents, document_pages, evidence(origin=ingestion)
extraction ─▶ reads document_pages + ingestion evidence; writes extracted_fields
              (candidates and canonical facts), evidence(origin=extraction), exceptions
analytics ──▶ (Sprint 1) reads canonical facts with validation_status = valid only; writes metrics
policy ─────▶ (Sprint 1) reads metrics + canonical facts; writes policy_tests
review ─────▶ (Sprint 2) appends review_events; corrections are new extracted_fields rows (supersedes_id)
exports ────▶ read records only; never re-read a document, never compute
```

- **One canonical evidence store** (`evidence`), [**one financial engine**](../financial-calculation-engine/overview.md), **one
  catalogue** of field keys (`app/extraction/catalog.py`).
- A value that is `needs_review` must not feed a calculation or a policy decision until a
  reviewer confirms it.
- The only path for a model to read a page is the gated Vision-LLM fallback
  ([data-contracts.md § Vision fallback](data-contracts.md#vision-llm-fallback)). It is off by
  default, and its readings are always `needs_review`.

## Source inventory

Real documents are **never** committed. `/data/`, `/private/`, `fixtures/real/` and `.env` are
git-ignored. Whether the approved Tonbo pack has been obtained is an owner action recorded
outside this repository. Each type has an extractor and a synthetic stand-in, so the whole path
runs without it.

| Required source | Document type | Extraction worker | Synthetic stand-in (`fixtures/synthetic/packet/`) |
|---|---|---|---|
| Approved Tonbo RHP | `rhp` | `rhp` | `rhp.pdf` |
| Price-band advertisements | `price_band_ad` | `offer_ads` | `price_band_ad.pdf` (scanned) |
| NSE / post-anchor snapshots | `market_snapshot` | `market` | `nse_parameters.pdf` |
| Anchor allocation letter | `anchor_letter` | `anchor` | `anchor_allocation.pdf` |
| Licensed rating rationale | `rating_rationale` | `rating` | `rating_rationale.pdf` |
| Scanned investment policy | `investment_policy` | `policy` | `investment_policy.pdf` (scanned) |
| CME exposure data | `cme_exposure` | `exposure` | `cme_exposure.pptx` |
| Sample IPO Working template | `template_ipo_working` | none (registered only) | none: export layout is a proposed mapping |
| Sample IC Note template | `template_ic_note` | none (registered only) | none: export layout is a proposed mapping |

The synthetic packet was written to match the extractors' layouts, so it shows the path works;
it is **not** an accuracy measure. Any result on it is labelled SYNTHETIC and is not a Tonbo
result.
