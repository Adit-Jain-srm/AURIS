# Development and deployment

[Project overview](../README.md) · [Architecture](architecture.md) · [Access and deployment](workbench-access.md) · [Synthetic rehearsal](mvp-readiness.md)

Use Python 3.12 and a recent Node.js 22 or 24 release. The [locked test dependencies](../frontend/package-lock.json) require at least 22.22.2 on 22.x or 24.15.0 on 24.x. [CI](../.github/workflows/ci.yml) uses Node.js 24. Start both terminals at the repository root.

For SQLite, leave both the repository root and `backend/` free of `.env` files in a fresh checkout. The [example configuration](../.env.example) selects PostgreSQL. The default API writes to `backend/var/auris.db` and local storage. The two guest exercises work without staff accounts, a database server or API keys.

## Run the API

On macOS or Linux, verify that `python3 --version` selects Python 3.12.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,ocr-lite]"
alembic upgrade head
uvicorn app.main:app --reload
```

On Windows, run this block in PowerShell.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,ocr-lite]"
alembic upgrade head
uvicorn app.main:app --reload
```

Open the [API reference](http://localhost:8000/docs) and check that [health](http://localhost:8000/api/health) reports `ok` for the database. Leave the API running.

For the synthetic exercises alone, `uvicorn app.web:evaluation_app --factory --host 127.0.0.1 --port 8000` ignores dotenv files and uses local session storage.

## Run the interface

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173) and choose **Open workbench**, or go directly to the [role picker](http://localhost:5173/dashboard). Choose **Enter as analyst** to correct an anchor price or **Enter as reviewer** to decide a separate submission. Each guest gets a two-hour copy. Follow the [walkthrough](demo-questions.md) to verify the correction and download the reports. For uploads or a shared handoff, use [staff accounts](workbench-access.md#staff-accounts).

### If port 8000 is busy

In the activated backend terminal, start `uvicorn app.main:app --reload --port 8011`. Check the [new API address](http://localhost:8011/docs). Restart Vite in `frontend/` with the matching address so it proxies `/api` to the right server.

```bash
AURIS_BACKEND_URL=http://localhost:8011 npm run dev
```

In PowerShell, set the variable in the same window that starts Vite.

```powershell
$env:AURIS_BACKEND_URL = "http://localhost:8011"
npm run dev
```

The web address stays [localhost:5173](http://localhost:5173). Check [the proxied health response](http://localhost:5173/api/health). A new shell restores the default port.

## Database and file storage

- For the full stack run `docker compose up --build` at the root. Open [localhost:8080](http://localhost:8080). Compose publishes the API on port 8000 and PostgreSQL on 5432. If port 8000 is occupied, set `BACKEND_PORT=8012` in the shell that starts Compose. The web container connects to the API internally. Stop with `docker compose down` to keep volumes.
- To use PostgreSQL with the local Python server, start `docker compose up -d postgres` at the root. Set `AURIS_DATABASE_URL` to the matching `postgresql+psycopg://` connection string from your local configuration and run `alembic upgrade head` from `backend/` before starting the API.
- For S3-compatible storage, set `AURIS_STORAGE_BACKEND=s3` and the `AURIS_S3_*` settings in the ignored root `.env`. Run `docker compose --profile s3 up --build`. CI tests uploads, page images and evidence crops against SeaweedFS. See [example configuration](../.env.example) and [Compose](../docker-compose.yml).
- Keep private settings out of client variables. Use distinct credentials and a private network for shared installations.

## Readers and optional models

[Ingestion](../backend/app/ingestion) reads PDFs and PowerPoint slide text. XLSX, DOCX, CSV and image uploads can be registered and fingerprinted without extracting their contents. A missing OCR engine leaves scans for manual review.

`AURIS_OCR_ENGINE=auto` prefers PaddleOCR when available and otherwise selects RapidOCR. The `ocr-lite` extra uses PP-OCR models on ONNX Runtime. First use may need to fetch model weights. The full `ocr` extra depends on platform-specific PaddlePaddle wheels. CI covers the lightweight path. Scans can lose currency symbols, so check units against the printed page. Slide images are not rendered for vision extraction.

The [vision reader](../backend/app/extraction/fallback.py) and [IC commentary](../backend/app/narrative) are optional and disabled by default.

| Setting | Vision reader | IC commentary |
| --- | --- | --- |
| Provider | `AURIS_VISION_FALLBACK` | `AURIS_NARRATIVE_PROVIDER` |
| Approved model | `AURIS_VISION_FALLBACK_MODEL` | `AURIS_NARRATIVE_MODEL` |
| Explicit permission | `AURIS_VISION_FALLBACK_APPROVED` | `AURIS_NARRATIVE_APPROVED` |
| Maximum classification | `AURIS_VISION_FALLBACK_MAX_CONFIDENTIALITY` | `AURIS_NARRATIVE_MAX_CONFIDENTIALITY` |

`none` disables a provider, `replay` reads recorded responses locally and `anthropic` requires the `vision` extra, an approved model, authorisation and service credentials supplied outside Git. Both classification limits default to `public`. The automated tests use a fake provider. Keep external providers disabled for the organiser’s packet.

- [Vision fallback](contracts/data-contracts.md#vision-llm-fallback) can propose readings for skipped fields, missing mandatory fields or low-confidence OCR. Quote, value, unit and period checks run before storage. Even accepted model readings require a human decision.
- [Narrative review](contracts/data-contracts.md#ai-generated-analysis-narrative_sections) covers five sections. The system rejects uncited numbers and recommendation language, labels the text for analyst review and withdraws stale paragraphs after relevant changes. Recommendation and sign-off stay with people.

## Checks

From `backend/` with the virtual environment active, run the following against a disposable test setup.

```bash
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest
alembic check
```

The [CI jobs](../.github/workflows/ci.yml) also migrate an empty PostgreSQL database, run `tests/test_postgres.py` with `AURIS_TEST_POSTGRES_URL`, exercise `tests/test_s3.py` with the `AURIS_TEST_S3_*` settings, [recalculate a workbook](mvp-readiness.md#verify-the-spreadsheet) and build both Docker images.

From `frontend/` after `npm ci`, run the frontend checks.

```bash
npm run lint
npm run typecheck
npm test
npm run build
```

When changing database models, generate and inspect an Alembic revision. For catalogue or schema changes, run these commands in `backend/` using UTF-8 output.

```bash
python -m app.extraction.catalog_doc > app/extraction/FIELD_CATALOGUE.md
python -m app.devtools.schemas
python -m pytest tests/test_evaluate.py tests/test_schemas.py
```

## Refresh the public examples

Run `python -m app.devtools.mvp --web-demo` in `backend/`. Commit `frontend/demo.tar.gz` with the four updated files in `frontend/public/examples/`. For changes to the exercise schema or packet, [rebuild the guest cases](workbench-access.md#sessions-and-exercises) separately.

From `frontend/` run `npm run build:demo` followed by `npm run preview` to check the static site and `/dashboard?snapshot=1`. Vite preview does not serve the Python session API. Verify the interactive flow with the local API or a configured [Vercel deployment](workbench-access.md#vercel). Vercel builds the `frontend/` root on pushes to `main`.
