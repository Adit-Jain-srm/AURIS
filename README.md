# AURIS

Evidence-first IPO appraisal workbench for AUreka UC2 (Tonbo Imaging India Limited).

> **AI extracts. Code calculates. Humans approve.**

AURIS turns IPO offer documents into traceable, calculation-backed, policy-checked working
papers. Every fact keeps its source file, page and on-page location. Nothing here makes an
investment decision. The sprint plan lives in
[issue #1](https://github.com/Adit-Jain-srm/AURIS/issues/1); background is in [`Docs/`](Docs).

## Status: extraction layer + deterministic calculation core

**Working and tested**

- Upload documents → SHA-256 fingerprint → registry (type, version, date, owner, confidentiality, ingestion time). Duplicate files are rejected. Types are *suggested* from filename and text, never treated as verified.
- Native PDF text with original page numbers and printed page labels; table-of-contents → chapter slicing (printed contents page when the PDF has no bookmarks).
- Scanned-page detection, OpenCV clean-up, OCR with PaddleOCR models, redaction-box detection. PowerPoint (.pptx) decks are read as slides.
- Evidence records: stable ID, document hash, page, bounding box, text, method, confidence, and an image crop of the source region.
- **Field extraction** (see below): 146 catalogued fields read from the RHP, price-band ads, NSE sheet, anchor letter, rating rationale, investment policy and exposure deck, each tied to its source page and box, with disagreements and gaps raised as exceptions.
- Evidence viewer, document registry, dashboard, run list and a run page with facts, exceptions and coverage in the web app.
- A LangGraph workflow (one branch per document, then extraction) with PostgreSQL checkpoints and a run manifest.
- Nine existing deterministic financial calculations plus diluted-EPS P/E metrics, exact result snapshots, and a run-scoped calculation API. See [Financial Calculation Engine documentation](Docs/financial-calculation-engine/overview.md).
- Database schema (via migrations) for the full data model, including an append-only audit table.

**Not built yet**: policy rules, approval flow, XLSX / IC Note / audit exports. The *Reports* page shows these as planned, not available. See [`FIELD_CATALOGUE.md`](backend/app/extraction/FIELD_CATALOGUE.md) for extracted fact definitions.

**Real documents are never in the repo.** Tests run on clearly labelled **synthetic** fixtures. The real Tonbo packet was loaded only into a local, git-ignored copy of the app.

## Quick start (Docker)

Needs Docker. From a fresh clone:

```bash
docker compose up --build
```

Then open <http://localhost:8080> (API docs: <http://localhost:8000/docs>). Ports are bound to
this computer only. Upload the two files in `fixtures/synthetic/documents/`, tick the *synthetic*
box, and open them. Optional settings: copy `.env.example` to `.env`.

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

To use PostgreSQL instead, run `docker compose up -d postgres` and set
`AURIS_DATABASE_URL=postgresql+psycopg://auris:auris-local-dev@localhost:5432/auris`
(see `.env.example`).

### Checks (the same ones CI runs)

```bash
cd backend
ruff check . && ruff format --check . && mypy && pytest
AURIS_TEST_POSTGRES_URL=postgresql+psycopg://auris:auris-local-dev@localhost:5432/auris \
  pytest tests/test_postgres.py        # needs the Docker postgres, migrated
alembic check                          # models and migrations agree

cd frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Changing a model in `backend/app/models.py` needs a migration:
`alembic revision --autogenerate -m "what changed"`, then review the generated file.

## How it fits together

```
frontend (React + TS)  ──/api──▶  backend (FastAPI)
                                    ├─ ingestion/   fingerprint, classify, PyMuPDF, OpenCV, OCR, evidence
                                    ├─ extraction/  extractors, validation, reconciliation, field catalogue
                                    ├─ workflow/    LangGraph graph + PostgreSQL checkpointer
                                    ├─ models.py    canonical records (documents, evidence, runs, fields, …)
                                    └─ storage.py   originals, page images, evidence crops
                                  PostgreSQL (data + checkpoints)    local disk or S3-compatible store
```

- **Evidence IDs are stable.** `ev_…` is a hash of document SHA-256 + page + box + method + text, so re-extracting the same file gives the same IDs, and a different OCR result gets a different ID instead of silently changing an old one.
- **Page numbers are physical PDF pages** (what a viewer's page box shows). The printed label (i, ii, 1, 2 …) is stored separately.
- **Scanned pages are never guessed.** If no OCR engine is installed, the page is marked "OCR not available: needs review" and has no text.
- **Money is `Decimal`**, never float. Newly extracted calculation values are retained as exact Decimal strings; `NUMERIC(38,10)` is a compatibility projection and is not treated as exact when precision exceeds its capacity.
- **Audit events are append-only**: updating or deleting a `review_events` row raises an error.

Main API routes: `POST/GET /api/documents`, `GET /api/documents/{id}`, `…/pages/{n}`, `…/pages/{n}/image`, `GET /api/evidence/{id}`, `…/crop`, `POST/GET /api/runs`, `GET /api/runs/{id}/fields | exceptions | coverage`, `POST /api/runs/{id}/calculations`, `GET /api/runs/{id}/metrics`, `GET /api/fields/{id}`, `GET /api/catalog/fields`, `GET /api/health`, `GET /api/stats`. Full list at `/docs`.

## Extraction layer (`backend/app/extraction/`)

*AI extracts. Code calculates. Humans approve.* The extraction layer is rule-based and runs locally: **no document text is sent to any outside AI service.**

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

**Measuring accuracy.** `python -m app.extraction.evaluate --gold <key.json> --run <run id>` scores a run against a hand-checked answer key and reports correct / incorrect / missing and whether each fact cites the expected page. The Tonbo key lives in the git-ignored `data/gold/`. It is AI-assisted, awaiting human verification, and was built on the same documents the extractors were tuned on: it is a *development* measure, not a held-out test. Score a document the extractors have never seen before trusting any percentage.

**Known gaps.** Not extracted: contingent liabilities, business description, directors and management, risk-factor headings, objects of the offer, lock-in / free-float inputs, the full seller list (the cover lists some sellers; the rest are in the body), GMP and subscription snapshots (the market file holds links only), and net worth (no source states it). OCR drops the ₹ sign, so amounts rely on the printed unit. Slide images are not available. The extractor-type guess and its patterns were tuned on eight real files; a different company's RHP may need new patterns.

## OCR

`AURIS_OCR_ENGINE=auto` uses PaddleOCR if installed, else **RapidOCR**, which runs the same PP-OCR model family on ONNX Runtime (small, installs everywhere, used by default and in Docker). The full PaddleOCR + PaddlePaddle stack is available as the `ocr` extra (`pip install -e ".[ocr]"`; Linux wheels exist for Python ≤ 3.12 but **this path is not tested yet**). It is not installable on every platform: PaddlePaddle has no wheel for the Python 3.14 used on one dev machine.

## Object storage

Files are kept on disk (a Docker volume in Compose). The backend can also use any S3-compatible store (`AURIS_STORAGE_BACKEND=s3` + `AURIS_S3_*`, see `.env.example`), but that path is **untested**: MinIO's Docker image could not be pulled when this was set up, and no replacement has been chosen or verified yet.

## Known limitations

- Only PDFs and PowerPoint decks are read. XLSX, DOCX, CSV and images are registered and fingerprinted but not extracted.
- No login, roles or maker-checker yet: anyone who can reach the server can use it. Do not expose it to a network.
- Document classification is keyword-based and only a suggestion; field extraction trusts the type the user confirmed.
- Redaction detection finds solid dark boxes only.
- Extraction runs inside the API process (fine for the demo, not for large batches).

## Confidential material

Do **not** commit the real RHP, anchor letter, investment policy, rating rationale, exposure data
or any credentials. `/data/`, `/private/`, `fixtures/real/` and `.env` files are git-ignored for this.
