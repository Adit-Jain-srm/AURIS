# AURIS

Evidence-first IPO appraisal workbench for AUreka UC2 (Tonbo Imaging India Limited).

> **AI extracts. Code calculates. Humans approve.**

AURIS turns IPO offer documents into traceable, calculation-backed, policy-checked working
papers. Every fact keeps its source file, page and on-page location. Nothing here makes an
investment decision. The sprint plan lives in
[issue #1](https://github.com/Adit-Jain-srm/AURIS/issues/1); background is in [`Docs/`](Docs).

## Status: extraction, deterministic calculations, verification and draft exports

**Working and tested**

- Upload documents → SHA-256 fingerprint → registry (type, version, date, owner, confidentiality, ingestion time). Duplicate files are rejected. Types are *suggested* from filename and text, never treated as verified.
- Native PDF text with original page numbers and printed page labels; table-of-contents → chapter slicing (printed contents page when the PDF has no bookmarks).
- Scanned-page detection, OpenCV clean-up, OCR with PaddleOCR models, redaction-box detection. PowerPoint (.pptx) decks are read as slides.
- Evidence records: stable ID, document hash, page, bounding box, text, method, confidence, and an image crop of the source region.
- Evidence viewer, document registry, dashboard, run list and a run page with facts, exceptions and coverage in the web app.
- A LangGraph workflow (one branch per document, then extraction) with PostgreSQL checkpoints and a run manifest.
- The run API returns 19 financial metrics with exact result snapshots, including diluted P/E, free float, the bank’s proposed post-issue holding, total anchor allocation, largest investor share and the four exposure headroom figures (internal and regulatory, in % and ₹ crore). See [Financial Calculation Engine documentation](Docs/financial-calculation-engine/overview.md).
- **Field extraction** (see below): 162 catalogued fields read from the RHP, price-band ads, NSE sheet, anchor letter, rating rationale, investment policy and exposure deck, each tied to its source page and box, with disagreements and gaps raised as exceptions.
- **Extraction workers fan out** in a LangGraph workflow (one per document, by type), return a typed, JSON-Schema-checked contract, and are aggregated once: candidates and canonical facts are stored apart, with PostgreSQL checkpoints, resume, and a run manifest.
- **Verification**: source hierarchy and conflict detection, document checks (synthetic and real mixed, guessed types, superseded versions, chronology), redaction, stale snapshots, accounting basis and share denominators.
- **Human review** ([details](Docs/review-orchestration.md)): the workflow is checkpointed per run (`run:<id>`, PostgreSQL or a SQLite checkpoint file) and **interrupts** on blocking missing evidence, material conflicts, stale data and uncertain policy outcomes. An analyst queue compares evidence and records corrections with a mandatory rationale as new rows plus append-only audit events (the original is never edited). Corrections are re-verified, the change propagates through lineage (source → field → formula → metric → policy test → report section) to recompute what depends on it and invalidate stale sign-off, and the same workflow resumes, also after a restart. Maker-checker sign-off: release is blocked until an authorised checker approves, and pending or failed policy outcomes stay visible.
- **Vision-LLM fallback** for hard tables and low-confidence readings, **off by default** and gated (see below). Its readings are always *needs review*.
- **Draft exports** include the IPO Working, IC Note, exceptions and compliance workbook, and an audit ZIP with source references, recorded review events and output checksums.
- Evidence viewer, document registry, dashboard, run list, a run page with facts, exceptions and coverage, and a Reports page with five downloads (IPO Working `.xlsx`, IC Note `.docx` and `.pdf`, exceptions and compliance `.xlsx`, audit pack `.zip`) plus a release bundle.
- Object storage on local disk or any S3-compatible store (tested against SeaweedFS in CI and Docker Compose).
- Database schema (via migrations) for the full data model, including an append-only audit table.
- Contracts: scope, records, API routes, evidence IDs, state transitions, fixture formats and the policy rules' open definitions, in [`Docs/contracts/`](Docs/contracts).

The workflow calculates metrics before review. Open **Calculations** to inspect blocked results.
If multiple periods, entities or accounting bases fit a metric, the engine leaves it blocked
until a selection is available. Use **Review** to compare evidence, correct facts and record
human policy determinations. Resume the run to recheck corrections before sign-off.
See the [open policy definitions](Docs/contracts/policy-rules.md) and
[field catalogue](backend/app/extraction/FIELD_CATALOGUE.md).

**Real documents are never in the repo.** Tests run on clearly labelled **synthetic** fixtures. The real Tonbo packet was loaded only into a local, git-ignored copy of the app.

## Public demo

Watch the [five-minute pitch](https://auris-red.vercel.app/pitch) with chapter links, a transcript and supporting material.
Open the [landing page](https://auris-red.vercel.app) or the
[workbench](https://auris-red.vercel.app/dashboard). The workbench supports two independent
exercises on synthetic Example Optics documents. Each guest gets a private two-hour copy.
For a shared handoff, open the same staff appraisal in two profiles. [Live updates](Docs/workbench-access.md#live-review)
refresh the dashboard, decisions and audit history after a change. See the
[demo questions](Docs/demo-questions.md) for what this exercise demonstrates.

- **Analyst** — compare the allocation letter with the entered price. Adopt the cited ₹105
  reading, explain the correction and decide rule R01. Inspect the updated calculations and
  drafts, then submit with a reason.
- **Reviewer** — inspect a separate submission from Meera Shah, a sample analyst. Read
  the draft and its conditions. Approve or reject with a reason and check Decision history.

Each role follows the same three-step guide on the run page: resolve the flagged items
(compare readings and open the cited page, shown with the value highlighted), check the
bank's policy rules, then submit or approve with a reason. Use the role menu to reset or switch. Save the audit ZIP before leaving. Neither exercise
permits uploads or release. The [read-only snapshot](https://auris-red.vercel.app/dashboard?snapshot=1)
also works without interactive storage. The landing page always links to fixed example files.
Workbench downloads reflect the current case.

The Vercel project `aj5/auris` uses the `frontend/` root and builds `main` for production.
The hosted API needs separate session storage. See [workbench access](Docs/workbench-access.md)
for configuration, synthetic case generation and a verification checklist.

To refresh the snapshot, install the rehearsal dependencies below, then run
`python -m app.devtools.mvp --web-demo` from `backend/`. Commit `frontend/demo.tar.gz`
and the four updated files in `frontend/public/examples/` together. Preview them from
`frontend/` with `npm run build:demo` followed by `npm run preview`.

## Synthetic UC2 rehearsal

From `backend/` with a Python 3.12+ virtual environment active and Docker running, run

```sh
python -m pip install -e ".[dev,ocr-lite]"
docker build -t auris-calc-check:local -f LibreOffice.Dockerfile app/devtools
python -m app.devtools.mvp --recalculate
```

Open the printed `index.html` locally or unpack the generated `AURIS-UC2-SYNTHETIC-*.zip`
before opening it. Expand a computed figure to see its inputs. Filter the scored facts to
inspect scanned crops or supporting sources. All reports stay in `backend/var/demo/`.
The command uses a disposable SQLite database and the seven committed synthetic files.
Omit the Docker build and `--recalculate` to skip the independent spreadsheet check.
See the [MVP audit and rehearsal guide](Docs/mvp-readiness.md) for measured coverage and
remaining release blockers.

## Quick start (Docker)

Needs Docker. From a fresh clone:

```bash
docker compose up --build
```

Then open <http://localhost:8080> (API docs: <http://localhost:8000/docs>). Ports are bound to
this computer only. Guest exercises are available by default. For uploads and shared review,
[configure individual staff accounts](Docs/workbench-access.md#staff-accounts) and sign in as an analyst.
Upload the seven files in `fixtures/synthetic/packet/documents/` (a complete
synthetic packet) with the *synthetic* box ticked, select them, start a run, and download the
draft exports from the run page or *Reports*. Optional settings: copy `.env.example` to `.env`.

To keep files in an S3-compatible store instead of a disk volume:

```bash
AURIS_STORAGE_BACKEND=s3 docker compose --profile s3 up --build
```

```bash
docker compose down        # stop (data is kept)
docker compose down -v     # stop and delete all data
```

## Local development

Needs Python 3.12 or newer (tested on 3.12 and 3.14) and Node 24 (what CI and Docker use). PostgreSQL is optional: without it, the backend uses SQLite.

```bash
# backend  (http://localhost:8000)
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ocr-lite]"
alembic upgrade head            # creates ./var/auris.db (SQLite)
uvicorn app.main:app --reload

# frontend  (http://localhost:5173, proxies /api to the backend)
cd frontend
npm ci
npm run dev
```

If port 8000 is taken (for example by another project's container), run the backend on another
port and point the frontend at it:
`uvicorn app.main:app --reload --port 8011` and `AURIS_BACKEND_URL=http://localhost:8011 npm run dev`.

A fresh clone was set up this way on 19 Dec in about 2 minutes (install 30 s, `npm ci` 3 s);
`alembic upgrade head`, every CI check and the synthetic rehearsal passed.

To use PostgreSQL instead, run `docker compose up -d postgres` and set
`AURIS_DATABASE_URL=postgresql+psycopg://auris:auris-local-dev@localhost:5432/auris`
(see `.env.example`).

### Checks (the same ones CI runs)

```bash
cd backend
ruff check . && ruff format --check . && mypy && pytest
AURIS_TEST_POSTGRES_URL=postgresql+psycopg://auris:auris-local-dev@localhost:5432/auris \
  pytest tests/test_postgres.py        # needs the Docker postgres, migrated
AURIS_TEST_S3_ENDPOINT=http://127.0.0.1:8333 AURIS_TEST_S3_ACCESS_KEY=auris \
  AURIS_TEST_S3_SECRET_KEY=auris-local-dev-secret \
  pytest tests/test_s3.py              # needs: docker compose --profile s3 up -d s3
alembic check                          # models and migrations agree

cd frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Changing a model in `backend/app/models.py` needs a migration:
`alembic revision --autogenerate -m "what changed"`, then review the generated file. Changing the
catalogue or a contract model needs `python -m app.extraction.catalog_doc > app/extraction/FIELD_CATALOGUE.md`
and `python -m app.devtools.schemas` (tests fail while either is stale).

## How it fits together

```
frontend (React + TS)  ──/api──▶  backend (FastAPI)
                                    ├─ ingestion/   fingerprint, classify, PyMuPDF, OpenCV, OCR, evidence
                                    ├─ extraction/  workers, contract, verification, reconciliation, vision fallback, catalogue
                                    ├─ workflow/    LangGraph graph (fan-out per document) + PostgreSQL checkpointer
                                    ├─ exports/     draft workbooks, IC Note and audit ZIP
                                    ├─ models.py    canonical records (documents, evidence, runs, fields, …)
                                    └─ storage.py   originals, page images, evidence crops
                                  PostgreSQL (data + checkpoints)    local disk or S3-compatible store (SeaweedFS in Compose)
```

- **Evidence IDs are stable.** `ev_…` is a hash of document SHA-256 + page + box + method + text, so re-extracting the same file gives the same IDs, and a different OCR result gets a different ID instead of silently changing an old one.
- **Page numbers are physical PDF pages** (what a viewer's page box shows). The printed label (i, ii, 1, 2 …) is stored separately.
- **Scanned pages are never guessed.** If no OCR engine is installed, the page is marked "OCR not available: needs review" and has no text.
- **Money is `Decimal`**, never float. Newly extracted calculation values are retained as exact Decimal strings; `NUMERIC(38,10)` is a compatibility projection and is not treated as exact when precision exceeds its capacity.
- **Audit events are append-only**: updating or deleting a `review_events` row raises an error.

Review routes (queue, evidence comparison, corrections, policy determinations, lineage, sign-off and release) are under `/api/runs/{id}/review`, `/lineage`, `/signoff` and `/release`; see [review-orchestration.md](Docs/review-orchestration.md). Main API routes include calculation submission (POST /api/runs/{id}/calculations), metrics retrieval (GET /api/runs/{id}/metrics), run resume (POST /api/runs/{id}/resume), and draft exports (GET /api/runs/{id}/exports/ipo-working.xlsx, /api/runs/{id}/exports/ic-note.docx, /api/runs/{id}/exports/exceptions-compliance.xlsx and /api/runs/{id}/exports/audit.zip), alongside document, evidence, fact, exception, coverage and catalogue routes. See the API contracts and live docs.

## Extraction layer (`backend/app/extraction/`)

*AI extracts. Code calculates. Humans approve.* The extractors are rule-based and run locally. **No page is sent to an outside AI service** unless the Vision-LLM fallback is switched on *and* approved (it is off by default; see below).

```
document ──▶ extractor (one per document type) ──▶ CANDIDATES   one per reading, with page, box, confidence
                                                       │
                                  validate (code)  ◀───┤   sums, shares × price = amount, statement identities
                                                       ▼
                                  reconcile (code) ──▶ CANONICAL facts + EXCEPTIONS
```

- **Candidates vs canonical.** Every reading is kept. A canonical fact names the candidate it was taken from, and the other readings stay visible (agreeing or disagreeing) in the run page.
- **Source hierarchy.** RHP > NSE sheet / price-band ad > anchor letter > policy > snapshots, per field (see the catalogue). Equal-tier disagreements are never settled by the machine: the fact becomes `needs_review` and an exception is raised.
- **Units and periods.** Money is normalized to INR crore; exact normalized and printed Decimal text is retained for new facts. Flow figures carry a period (FY or stub), balances an *as at* date; different period lengths are never mixed.
- **Blank is not zero.** `[●]` and `NA` are recorded as placeholders. `Nil` is a real zero. An unreadable OCR cell is noted, never guessed.
- **Exceptions.** Missing mandatory fields, conflicts, failed checks, blanks, low OCR confidence (< 0.90), out-of-sequence dates and stale snapshots, ranked blocking → critical → conditional → informational.
- **Policy rules are always drafts.** They are `needs_review` until an authorised person validates them.

Run it by creating a run (UI, or `POST /api/runs`), then read `GET /api/runs/{id}/fields | exceptions | coverage`, `GET /api/fields/{id}` (the readings behind one fact) and `GET /api/catalog/fields`. Re-running a run replaces its results, never duplicates them. Evidence records carry an `origin` (`ingestion` = what the page says, `extraction` = a region cut out to cite a value); extraction reads only ingestion records as scan text, so repeated runs never feed on their own output. A database created before migration 0003 should re-ingest its scanned documents.

**Measuring accuracy.** `python -m app.extraction.evaluate --gold <key.json> --run <run id>` scores a run against a hand-checked answer key and reports correct / incorrect / missing and whether each fact cites the expected page. The Tonbo key lives in the git-ignored `data/gold/`. It was drafted with AI help and then checked by hand against the source pages (114 facts, 0 extraction errors), and was built on the same documents the extractors were tuned on: it is a *development* measure, not a held-out test. Score a document the extractors have never seen before trusting any percentage. The synthetic packet's key (`fixtures/synthetic/packet/labels/`, 78 facts, true by construction) is scored in `tests/test_packet_e2e.py`. That shows the path works end to end, not accuracy on real documents, because the packet was written to match the extractors.

Free float and bank holding require [explicitly labelled share counts](Docs/financial-calculation-engine/formula-catalogue.md#holding-inputs). The bundled synthetic packet lacks these counts, so the two metrics stay blocked on that packet.

**Known gaps.** Not extracted: the business description, management beyond the board table (designation and DIN), a full post-offer shareholding breakdown, GMP and subscription snapshots (the market file holds links only), and net worth (no source states it). OCR drops the ₹ sign, so amounts rely on the printed unit. Slides are read as text; slide images are not rendered, so the vision fallback cannot read a slide. The extractor-type guess and its patterns were tuned on eight real files; a different company's RHP may need new patterns.

## Vision-LLM fallback (`backend/app/extraction/fallback.py`)

For a hard table or a reading the rules could not make (OCR confidence below 0.90, a field the extractor skipped, or a mandatory field missing from its top source), a worker can ask a vision model to read the page image. Gates, all checked per document:

- `AURIS_VISION_FALLBACK=none` (default) sends nothing. `replay` answers from a recorded file (local; used by tests and demos). `anthropic` calls the Claude API: install the `vision` extra, name the approved model in `AURIS_VISION_FALLBACK_MODEL` (there is no default, so it will not start until someone does), and supply `ANTHROPIC_API_KEY` through your secret store, never in a committed file.
- An external provider also needs `AURIS_VISION_FALLBACK_APPROVED=true`, and a real document must be at or below `AURIS_VISION_FALLBACK_MAX_CONFIDENTIALITY` (default `public`). Confidential or licensed documents are therefore not sent unless someone changes that on purpose, as the operating rules require.
- Every answer is checked against the page: the quoted text must be on it, the number in the quote, and the unit and period must fit the field. What passes is stored as method `vision_llm`, **needs review**, with a `model_reading` exception; what fails is recorded with the reason. The model only reads; it never calculates.

The Anthropic provider is tested with a fake client only. It has not been run against the live API from this repository.

## Draft exports (`backend/app/exports/`)

Choose a completed run on *Reports* or open its run page. Download the IPO Working (XLSX),
IC Note (DOCX), exceptions and compliance workbook (XLSX), or all three together in the
[audit package](Docs/contracts/data-contracts.md#draft-report-contract). The ZIP includes
source hashes, field lineage, recorded reviewer changes and a checksum for each bundled file.
Handle it at the confidentiality level of its inputs.

All reports are **DRAFT** and carry **SYNTHETIC** when any input was synthetic.
Stored calculations and policy outcomes appear when available (the current outcome first;
superseded ones are marked STALE). Missing checks read **NOT EVALUATED**. Drafts are also
available while a run waits for review. After maker-checker release, `release.zip` adds
`release.json` with who submitted, approved and released it. Recommendation and sign-off fields stay blank for human review.
The IPO Working and IC Note follow the approved sample templates (sheet names, labels, heading
order, tables and the sample's spreadsheet formulas); see
[template verification](Docs/template-verification.md) and the
[mapping contract](Docs/contracts/data-contracts.md#template-mapping).

## AI-generated analysis (`backend/app/narrative/`)

On the *Review* tab an analyst can generate commentary for five IC Note sections from the run's
verified facts and system calculations. Each paragraph cites its sources, and code rejects any
paragraph with an uncited number or recommendation language before anyone sees it. Shown text
appears in the IC Note labelled **AI-generated analysis — subject to analyst review**, as DRAFT
until an analyst accepts it with a rationale. A correction to a cited fact withdraws it. The
recommendation and all approvals stay with people.

It is off by default (`AURIS_NARRATIVE_PROVIDER=none`). `replay` answers from a recorded file
(local). `anthropic` calls the Claude API and needs the `vision` extra, the approved model ID in
`AURIS_NARRATIVE_MODEL`, `AURIS_NARRATIVE_APPROVED=true`, and credentials: `ant auth login` on
a developer machine, or `ANTHROPIC_API_KEY` from your secret store elsewhere. Only facts from
synthetic documents or documents at or below `AURIS_NARRATIVE_MAX_CONFIDENTIALITY` (default
`public`) are sent. The Anthropic provider is tested with a fake client only.

## OCR

`AURIS_OCR_ENGINE=auto` uses PaddleOCR if installed, else **RapidOCR**, which runs the same PP-OCR model family on ONNX Runtime (small, installs everywhere, used by default and in Docker). The full PaddleOCR + PaddlePaddle stack is available as the `ocr` extra (`pip install -e ".[ocr]"`; Linux wheels exist for Python ≤ 3.12 but **this path is not tested yet**). It is not installable on every platform: PaddlePaddle has no wheel for the Python 3.14 used on one dev machine.

## Object storage

Files are kept on local disk by default (a Docker volume in Compose). With `AURIS_STORAGE_BACKEND=s3` and `AURIS_S3_*` (see `.env.example`) they go to an S3-compatible store instead; that path is tested against SeaweedFS only. Compose ships one, SeaweedFS (Apache-2.0; MinIO's image could not be pulled when this was set up), behind the `s3` profile, bound to this computer only. `tests/test_s3.py` checks the round trip, wrong-key refusal, and an upload whose page images and evidence crops are served from S3. The CI workflow runs it against SeaweedFS. Use a real secret, not the development default, anywhere but your own machine.

## Known limitations

- Only PDFs and PowerPoint decks are read. XLSX, DOCX, CSV and images are registered and fingerprinted but not extracted.
- Staff access uses individual passwords and a server-side approver list. Account provisioning and revocation are manual. Use HTTPS and private networking for a shared staff deployment.
- A run with reviewer decisions cannot have its extraction re-run in place; start a new run.
- Document classification is keyword-based and only a suggestion; field extraction trusts the type the user confirmed.
- Redaction detection finds solid dark boxes only.
- Extraction runs inside the API process (fine for the demo, not for large batches).

## Confidential material

Do **not** commit the real RHP, anchor letter, investment policy, rating rationale, exposure data
or any credentials. `/data/`, `/private/`, `fixtures/real/` and `.env` files are git-ignored for this.
