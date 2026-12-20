# Data contracts

Records, identifiers, state transitions, API routes, the worker contract and fixture formats.
The code is the source of truth: `backend/app/models.py` (records), `backend/alembic/versions/`
(schema), `backend/app/extraction/contract.py` (worker contract) and the generated JSON Schemas
in [`schemas/`](schemas).

## Records

| Record (table) | What it is | Key rules |
|---|---|---|
| **Document** (`documents`) | One uploaded file | Unique by SHA-256 (a second upload of the same bytes is refused with 409). Carries type, how the type was decided (`manual` or `heuristic`, never "verified"), version label, document date, owner, confidentiality, `is_synthetic`, ingestion time, ingest version. |
| **DocumentPage** (`document_pages`) | One physical page | `page_number` is the 1-based physical PDF page; the printed label (i, ii, 1…) is kept apart. Page kind (native / scanned / empty), text, chapter path, OCR status and engine, redacted regions. |
| **Evidence** (`evidence`) | An immutable, citable region of a page | Stable ID (below), document hash, page, box in PDF points, text, method (`native_text`, `ocr`, `vision_llm`, `manual`), confidence (none for a native text layer), `origin` (`ingestion` = what the page says; `extraction` = a region cut out to cite a value), image crop. Never updated. |
| **Run** (`runs`) | One pass of the workflow over chosen documents | LangGraph thread ID, document IDs, status, error, and a manifest: workflow / ingest / extraction versions, OCR engine, each document's SHA-256, issues. |
| **ExtractedField** (`extracted_fields`) | A reading (`role = candidate`) or an agreed fact (`role = canonical`) | Value as printed (`raw_value`, `original_value`, `original_unit`) and normalised (`value_decimal` / `value_date` / `value_text`, `normalized_unit`); period, `period_start`, `period_end`, `period_months`; accounting basis; entity; document, page and evidence ID; method, confidence, extractor; validation status; source priority. A canonical row names the candidate it was taken from (`selected_candidate_id`). A correction is a **new** row pointing at the row it replaces (`supersedes_id`). |
| **Metric** (`metrics`) | One versioned calculation result | Exact decimal string, unit, formula and engine versions, input lineage, validation issues, revision and snapshot hash. Calculation status is separate from `fresh` or `stale` freshness. |
| **PolicyTest** (`policy_tests`) | One rule evaluated for one run | Rule ID and version, clause, operator, threshold, actual value, outcome (`pass` / `fail` / `conditional` / `manual_review`), evidence and metric IDs, explanation, `inputs` and `input_hash`. `source` is `engine` (always `manual_review` while the rules are unconfirmed) or `reviewer` (a person's determination, with `actor`, superseding the engine row). `freshness_status` turns `stale` when the inputs change; rows are never deleted. |
| **Exception** (`exceptions`) | Something a person must look at | Kind, severity (`blocking` > `critical` > `conditional` > `informational`), status, field key, title, detail, evidence IDs, competing candidate IDs. |
| **ReviewEvent** (`review_events`) | One human decision | Actor, action (`correct`, `confirm`, `waive`, `comment`, `approve`, `reject`, `submit`, `release`, `determine`, `resume`), target, before / after (with the re-verification result), rationale, time. **Append-only**: an update or delete through the application raises an error (an ORM guard; there is no database trigger). |
| **SignOff** (`sign_offs`) | One maker, checker or release decision | Stage, status (`active`, `rejected`, `invalidated`, `superseded`), actor, rationale, the content hash it covers, its parent sign-off, the review event, a summary with pending and failed policy outcomes. Invalidated (not deleted) when anything it covers changes. |
| **ReportSection** (`report_sections`) | What one report section shows | Section key, revision, `fresh` / `stale`, inputs and their hash. The revision goes up when the content changes. |
| **ChangePropagation** (`change_propagations`) | What one decision changed downstream | Trigger event, changed fields, and the metrics, policy rules, report sections and sign-offs affected and changed. Append-only. |

See [review-orchestration.md](../review-orchestration.md) for how these are used.

**Database schema.** Alembic migrations `0001` through `0009` create the schema. Revision
`0006` adds policy evaluation batches and `0007` adds review orchestration. Revisions `0008` and `0009` add narrative sections and review cases. CI runs
`alembic check` to detect model drift. New readings and results retain exact decimal strings
(`value_decimal_exact`, `original_value_exact` and `exact_value`). Calculation inputs need both
exact readings. Legacy `NUMERIC(38,10)` projections can lose precision. Enumerations are stored as `VARCHAR(32)` (not native database enums), so adding a
value needs no migration.

## Evidence IDs

```
ev_ + first 32 hex characters of
    SHA-256( document_sha256 | page_number | method | x0,y0,x1,y1 | SHA-256(text with whitespace collapsed) )
```

The box is in PDF points (origin top-left), each coordinate printed to one decimal place.
Re-extracting the same file gives the same IDs, so citations survive re-runs. Different text
in the same box (a new OCR model, say) gives a new ID, so an evidence record never silently
changes. Code: `backend/app/ingestion/evidence.py`.

## State transitions

**Document**

```
registered ──▶ extracting ──▶ extracted
     │              └───────▶ failed
     └──▶ unsupported   (registered and fingerprinted; no reader for the format)
```

`POST /api/documents/{id}/extract` re-reads a document from any state except `extracting`
(409). PDFs and PowerPoint decks are read; XLSX, DOCX, CSV and images are registered only.

**Run**

```
created ──▶ running ──▶ completed
            │    └────▶ failed ──(POST /resume, if the checkpoint has steps left)──▶ running
            └──▶ interrupted ──(POST /resume: re-verify, recompute, gate again)──▶ running
```

A run is `interrupted` at its review gate when blocking missing evidence, a material conflict,
stale data or an uncertain policy outcome is open (unless `AURIS_REVIEW_INTERRUPTS=false`). The
LangGraph thread is `run:<run id>` and survives a restart.

Every workflow step is checkpointed under the run's thread ID. A resumed run does not repeat
finished steps. If the workers finished, it continues at aggregation. Draft exports accept
`completed` and `interrupted` runs. A released package requires a completed run and a
current maker submission, authorised approval and release for the same content.

**Extracted field (`validation_status`)**

| Status | Set when |
|---|---|
| `valid` | Candidate: read and passed its checks. Canonical: every top-tier reading agrees and nothing flags it. |
| `needs_review` | Readings disagree; a cross-check failed; OCR confidence is below 0.90; the value was read by the vision model; the value is a draft policy threshold. Must not feed a calculation or a policy decision until a reviewer confirms it. |
| `placeholder` | The only source prints a blank (`[●]`, `NA`). Blank is not zero; `Nil` is a real zero. |
| `superseded` | The reading comes from an older version of a document type that a newer one replaces. |
| `unvalidated`, `invalid` | Reserved validation states. |

An analyst confirms or corrects a reading in a new canonical row with `supersedes_id`. The original remains available alongside the review event and its rationale.

**Exception states.** An open item can become `resolved` or `waived` through a recorded decision. Blocking exceptions must be resolved. See [the queue](../review-orchestration.md#exception-queue-and-decisions) for the permitted actions.

Exception kinds include `missing_field`, `source_conflict`, `low_confidence`, `stale_data`,
`unsupported_value`, `redacted_value`, `chronology`, `policy_uncertain`, `extraction_error`,
`validation_failure`, `placeholder`, `document_validity`, `basis_mismatch`, `model_reading`.

## API routes

Use the [session API](../workbench-access.md#sessions-and-exercises) before accessing
workbench data. The server checks the session cookie on reads and writes. Send
`X-Auris-Request: 1` on writes. An absent session returns 401, a role or actor mismatch
returns 403, and concurrent exercise edits return 409. The private API exposes liveness
without sign-in.

All under `/api`. Interactive documentation is served at `/docs`.

`GET /runs` includes a nullable `review_stage` for the dashboard. It is a navigation hint.
Read `decision_version` from `GET /runs/{id}/signoff`. Send it as `expected_version` with
`actor` and `rationale` when submitting, approving, rejecting or releasing. A missing or
outdated version returns 409. Fetch the new state and have the user review it again.

| Method and path | Purpose |
|---|---|
| `GET /session/events`, `GET /session/version` | Authenticated SSE and fallback revision check. Reconnect to get the latest revision. See [live review](../workbench-access.md#live-review). |
| `GET /health`, `GET /stats` | Liveness (database, storage, OCR engine) and counts |
| `POST /documents` | Upload (multipart: `file`, optional `doc_type`, `version_label`, `document_date`, `owner`, `confidentiality`, `is_synthetic`). 201; 409 duplicate SHA-256; 413 too large (default 200 MB); 415 unsupported or mismatched format |
| `GET /documents` | List (filters: `doc_type`, `status`) |
| `GET /documents/{id}` | Document with pages and table of contents |
| `POST /documents/{id}/extract` | Re-read the document (202; 409 while extracting) |
| `GET /documents/{id}/file` | The original file |
| `GET /documents/{id}/pages/{n}` | One page: text and evidence |
| `GET /documents/{id}/pages/{n}/image?dpi=` | Page image (PNG, 36–220 dpi) |
| `GET /evidence/{id}`, `GET /evidence/{id}/crop` | An evidence record and its image crop |
| `POST /runs`, `GET /runs`, `GET /runs/{id}` | Start a run over `{"document_ids": [...]}` (202), list, read |
| `POST /runs/{id}/resume` | Continue a failed or interrupted run from its checkpoint (202; 409 if running or nothing to resume). Optional body `{"actor", "note"}` records a `resume` event |
| `GET /runs/{id}/checkpoint` | Thread ID, latest checkpoint, next step, pending interrupt, checkpoint count, durability |
| `GET /runs/{id}/review/queue` | Exception queue with severity, status and the gate each item triggers |
| `GET /runs/{id}/review/evidence?q=…` | Search source text in the run's documents for up to 25 matching regions |
| `GET /runs/{id}/review/exceptions/{eid}` | Evidence comparison: current fact, its history, readings, evidence, events, policy evaluation |
| `POST /runs/{id}/review/facts` | Confirm or correct a fact (actor and rationale required; 201; 409 if the fact was already replaced; 422 bad value) |
| `POST /runs/{id}/review/exceptions/{eid}/waive`, `…/comment` | Waive (non-blocking only; defers a policy item) or comment |
| `POST /runs/{id}/review/policies/{rule}` | Record a reviewer's pass / fail / conditional |
| `GET /runs/{id}/review/facts/{fid}/history`, `…/review/events`, `…/review/propagations` | Correction chain; decisions; change propagations |
| `GET /runs/{id}/policy-tests`, `…/report-sections`, `…/lineage?node=` | Current policy outcomes (`include_stale`); section revisions; source → section lineage |
| `GET /runs/{id}/signoff`; `POST …/signoff/submit`, `…/approve`, `…/reject`; `POST …/release` | Maker-checker status and actions; release (409 until an authorised approval covers the current content; 403 for an unauthorised checker) |
| `GET /runs/{id}/narrative`, `GET …/narrative/evidence`, `POST …/narrative`, `POST …/narrative/{section}/accept`, `…/reject` | Fetch current AI analysis and evidence. Generate with `actor` (201, or 409 if unavailable). Accept or reject with `actor`, `rationale` and `section_id` equal to the reviewed row's UUID. A stale or replaced revision returns 409. Empty drafts can only be rejected. |
| `GET /runs/{id}/exports/release.zip` | The released audit package with `release.json` (409 until released) |
| `POST /runs/{id}/calculations` | Refresh the 19 metrics. Accepts optional `current_period` and `prior_period` query parameters. |
| `GET /runs/{id}/what-if?price=105` | Preview market cap and P/E without persisting a scenario |
| `GET /runs/{id}/compare` | Compare with the original readings or another run identified by `base` |
| `GET /runs/{id}/metrics` | Read stored results, including prior revisions and their freshness status |
| `GET /runs/{id}/fields` | Facts (filters: `role` = canonical or candidate, `key`, `group`, `status`, `document_id`, `limit`) |
| `GET /runs/{id}/exceptions`, `GET /runs/{id}/coverage` | Exceptions; mandatory-field coverage |
| `GET /fields/{id}` | One fact with the readings that agree and disagree |
| `GET /catalog/fields`, `GET /catalog/schema` | The field catalogue; the worker-contract JSON Schemas |
| `GET /runs/{id}/exports/ipo-working.xlsx` | Draft IPO Working workbook |
| `GET /runs/{id}/exports/ic-note.docx`, `…/ic-note.pdf` | Draft IC Note in Word or PDF |
| `GET /runs/{id}/exports/exceptions-compliance.xlsx` | Filterable exceptions, calculations, policy checks and review history |
| `GET /runs/{id}/exports/audit.zip` | Three draft reports, machine-readable lineage and review events, and a manifest with SHA-256 checksums |

### Draft report contract

Every download needs a completed run or one waiting at its review gate (`interrupted`).
Unknown runs return 404 and unfinished or failed runs return 409. A completed run can still have open exceptions. Even when a review
event records approval, these endpoints only generate drafts. Any synthetic input marks the
whole package synthetic.

Reports consume stored records. They never run calculations or evaluate a rule. The workbook
keeps blocked and stale results visible without displaying an old value as usable. Each recorded
policy evaluation retains its version and clause. A missing R01–R07 evaluation reads
**NOT EVALUATED**. Separate rows preserve multiple versions.

The Financials sheet includes independent formula checks for eligible computed results, including exposure headroom, growth and valuation. Generated formulas refer only to numeric Facts
cells with matching units, values and evidence IDs. Unsupported or ambiguous inputs produce
no comparison. The recorded Decimal result remains authoritative. Recalculate a separate copy
to preserve the checksums of the original files.

The `auris.audit/1` ZIP contains six files.

| File | Contents |
|---|---|
| `manifest.json` | Run ID, timestamps, draft and synthetic flags, document IDs and hashes, recorded versions, review event IDs and an `outputs` map keyed by file name |
| `lineage.json` | Candidate and canonical field records with document, page, evidence and supersession references, exceptions, metrics and policy tests |
| `review-events.json` | Recorded events in timestamp order with actor, action, target, reason and before/after values. Empty when no review has occurred |
| `ipo-working.xlsx`, `ic-note.docx`, `exceptions-compliance.xlsx` | Reports generated together from the same loaded records |

Verify each member listed in `outputs` against its `size_bytes` and hex `sha256` after
decompression. Independently downloaded drafts can have different timestamps. The manifest
does not hash itself or authenticate who created the package. Treat the archive as sensitive.
It includes extracted values and human review notes, while original documents, page images,
storage paths and credentials are outside the package.

## Extraction worker contract (`auris.worker-output/1`)

One worker per document, chosen by document type: `rhp`, `offer_ads` (price-band ad), `market`
(NSE / market snapshot), `anchor`, `rating`, `policy`, `exposure` (CME deck). Workers run in
parallel, write nothing to the database, and return a `WorkerOutput`
([schema](schemas/worker_output.schema.json)):

- `candidates`: typed readings ([schema](schemas/candidate.schema.json)). Each has the field key
  (validated against the catalogue), the value as printed and its unit, the period, basis,
  entity, the evidence (document, page, box, text, method, confidence), and a validation status.
- `notes`: what the worker looked for and did not capture, and why.
- `fallback`: each request routed to the Vision-LLM fallback and its outcome.
- `status` (`extracted`, `skipped`, `error`), `error`, `duration_ms`.

The `aggregate` step validates every output against the contract, then runs document checks
(synthetic and real mixed, guessed types, chronology, superseded versions), value checks (sums,
shares × price = amount, statement identities), redaction, freshness and basis checks, and
reconciliation. It then stores candidates, canonical facts and exceptions.

**Source hierarchy.** Each field lists its authority tiers in the catalogue (e.g. RHP > price-band
ad / NSE sheet). When the readings agree (judged at the precision the documents printed), the
fact is `valid` and cites every source that backs it. When they disagree, the most authoritative
reading is shown, the fact is `needs_review`, and a `source_conflict` exception lists every
competing value. The machine never settles a disagreement silently.

**Normalisation.** Money is stored in INR crore with exact `Decimal` (rupees, thousands, lakh,
million and crore are converted; the printed value and unit are kept). Flow figures carry a
period (`FY2026`, or a stub such as `3M_to_2026-06-30`); balances carry an *as at* date. Periods
of different lengths are never mixed. Financial statements keep their basis (consolidated or
standalone, restated), and statements on different bases raise `basis_mismatch`. Share counts
are separate fields per denominator (pre-offer, post-offer, offer), and printed percentages are
cross-checked against them, so a figure on a different basis (fully diluted, SCRR) is flagged
rather than mixed in.

### Template mapping

Layouts use the coded mapping of the supplied IPO Working and IC Note samples
(`TEMPLATE_VERSION = templates-1.0.0`). Labels, sheet names, headings and table columns live in
`backend/app/exports/templates.py`; no sample values are copied. The IPO Working workbook opens
on **IPO Summary** (labels in column A, value in B, unit or period in C, a plain-language note in
D, the source in E) and **IPO working** (application scenarios), followed by the five supporting
sheets. Spreadsheet formulas reproduce the sample's derived cells (P/E, category shares and
amounts, application and allotment, limits, cost of funds, scenario returns) and refer only to
numeric source cells or yellow reviewer-input cells; empty inputs give an empty result. The IC
Note keeps the sample's heading order and tables; every value cell carries a grey
`Source: <file>, page(s) N–M` line or reads *Not available in source: analyst to complete*.
The Recommendation, Proposed by, Checked by and Approved by blocks are always left blank for
people. Sections AURIS adds (Financial Analysis, Valuation, Anchor Assessment, Key Risks, Open
Exceptions, the cited facts register, system calculations and sources) are listed in
`templates.ADDITIONS` with the reason for each. `python -m app.devtools.template_check
--sample-xlsx … --sample-docx … [--xlsx … --docx …]` compares the samples, the mapping and
generated files, label by label, and prints JSON only (no cell values). See
[template-verification.md](../template-verification.md).

### AI-generated analysis (`narrative_sections`)

Five IC Note sections (Business Overview, Financial Analysis, Valuation, Anchor Assessment, Key
Risks) can carry model-written commentary, labelled *AI-generated analysis — subject to analyst
review*. Gates, in order:

1. `AURIS_NARRATIVE_PROVIDER`: `none` (default; nothing is generated), `replay` (a recorded
   `auris.narrative-replay/1` file; local) or `anthropic` (external; needs
   `AURIS_NARRATIVE_MODEL`, which has no default).
2. An external provider needs `AURIS_NARRATIVE_APPROVED=true`.
3. The evidence pack holds only verified (`valid`) active facts and fresh system calculations.
   For an external provider, facts from real documents above
   `AURIS_NARRATIVE_MAX_CONFIDENTIALITY` (default `public`) are left out, and so is any
   calculation that uses one. Bank policy, exposure, holding and market data are never sent.

Every paragraph is checked by code before it is stored as shown: it must cite pack IDs (`F…`
for facts, `C…` for calculations), every number in it must appear in a cited item, it must be
at most 1,500 characters, and it must not contain recommendation or valuation-judgement
language (recommend, subscribe, buy/sell, approve the investment, fair value, attractive …).
Refused paragraphs are kept with their reasons, visible to reviewers, and never reach the note.
A generation supersedes earlier rows (revision + 1, status `draft`). An analyst accepts or
rejects each section with a rationale; the decision is a `ReviewEvent` (`approve`/`reject`,
`target_type = "narrative_section"`). Any later correction to a cited fact, or a recalculation
that changes a cited result, marks the section `stale`: it drops out of the note and cannot be
accepted. Unreviewed drafts are a sign-off blocker, and the current sections are part of the
sign-off content hash. The model never writes the recommendation or any approval.

## Vision-LLM fallback

A worker may route a field to the fallback when OCR confidence is below
`AURIS_VISION_FALLBACK_MIN_CONFIDENCE` (0.90), when the extractor noted it skipped the field, or
when a mandatory field that this document is the top source for was not found. Gates, checked for every document, in order:

1. `AURIS_VISION_FALLBACK` names a provider: `none` (default: nothing is sent), `replay` (a
   recorded file; local), or `anthropic` (external; it also needs the approved model's ID in
   `AURIS_VISION_FALLBACK_MODEL`, which has no default).
2. An external provider needs `AURIS_VISION_FALLBACK_APPROVED=true`.
3. A real (non-synthetic) document must be at or below
   `AURIS_VISION_FALLBACK_MAX_CONFIDENTIALITY` (default `public`), so confidential or licensed
   documents are not sent unless that is changed on purpose.
4. At most `AURIS_VISION_FALLBACK_MAX_PAGES` pages per document (4).

Every reading is then checked against the page before it is kept: the quoted text must be found
on the page (or, for an image-only page, the reading is marked as unverifiable against text), the
number must appear in the quote, and the unit and period must fit the field. Readings that pass
are stored with method `vision_llm`, status `needs_review`, and a `model_reading` exception. A
blocked or failed request is recorded in the worker output (`fallback` with outcome
`not_run: …`). The model's answer format is [vision_response.schema.json](schemas/vision_response.schema.json).

## Fixture formats

| Fixture | Format | Where |
|---|---|---|
| Synthetic documents | PDFs / PPTX generated by `app.devtools.synthetic` and `app.devtools.packet`, byte-for-byte reproducible, every page marked SYNTHETIC | `fixtures/synthetic/documents/`, `fixtures/synthetic/packet/documents/` |
| Answer key (gold set) | [gold_key.schema.json](schemas/gold_key.schema.json): `label`, `facts[]` of `field`, `value` (canonical unit), `period`, `entity`, `page`, `mandatory`, `document`. Kept apart from extraction inputs: extraction never reads it. | `fixtures/synthetic/packet/labels/gold_packet.json` (committed); real keys in git-ignored `data/gold/` |
| Ingestion labels | `format_version: 1`: per-document page counts, scanned and redacted pages, and `fields[]` with page numbers | `fixtures/synthetic/labels/gold_fields.json` |
| Vision replay | [vision_replay.schema.json](schemas/vision_replay.schema.json): `format: "auris.vision-replay/1"`, `readings[]` keyed by `document_sha256` and `page`, so a recording answers only for the exact document it was read from | wherever `AURIS_VISION_FALLBACK_REPLAY_PATH` points |

The [synthetic rehearsal](../mvp-readiness.md) calls the scoring code with the public key and reports correct, incorrect and missing facts as well as page matches. The standalone `app.extraction.evaluate` command expects direct read access to the fields endpoint and does not sign in to a staff session. Use the rehearsal for a reproducible local check.

Regenerate the schemas from `backend/` with `python -m app.devtools.schemas`. [Schema tests](../../backend/tests/test_schemas.py) compare generated and committed versions.
