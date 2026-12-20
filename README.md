<h1 align="center">AUris · IPO appraisal workbench</h1>
<p align="center">Trace a figure from an IPO filing to the working paper, committee note and reviewer’s decision.<br>AUreka Hackathon · PS 02</p>
<p align="center">
  <a href="https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml"><img alt="Build and test status on main" src="https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="Docs/development.md"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-285680"></a>
  <a href="Docs/architecture.md"><img alt="FastAPI and LangGraph" src="https://img.shields.io/badge/FastAPI-LangGraph-08796B"></a>
  <a href="frontend/package.json"><img alt="React and TypeScript" src="https://img.shields.io/badge/React-TypeScript-1469AC"></a>
</p>

<p align="center">
  <a href="https://auris-red.vercel.app/dashboard"><strong>Try the live demo</strong></a> ·
  <a href="https://auris-red.vercel.app/pitch">Watch the pitch (5:12)</a> ·
  <a href="Docs/AURIS-pitch-deck.pptx">Pitch deck (PPTX)</a> ·
  <a href="#run-locally">Run locally</a>
</p>

<p align="center">
  <a href="https://auris-red.vercel.app/pitch"><img src="Docs/auris-walkthrough.jpg" width="830" alt="Play the AUris walkthrough (5 minutes 12 seconds). Can you spot the price error?"></a>
</p>

<p align="center">
  <a href="https://auris-red.vercel.app/media/auris-ipo.mp4">Direct MP4</a> ·
  <a href="frontend/public/media/auris-transcript.txt">Transcript</a> ·
  <a href="frontend/public/media/auris-ipo.en.srt">English subtitles</a>
</p>

## About

An analyst enters **₹150** per share. The allocation letter says **₹105**. Across 300,000 shares, that transposition would overstate the anchor allocation by **₹1.35 crore**.

AUris flags the disagreement, shows the cited page and holds the calculation until an analyst resolves it. The corrected **₹3.15 crore** flows into the IPO workbook and the draft Investment Committee (IC) note. A second person can check the source, the arithmetic and the reason for the change before approving that version. The bank retains the investment decision.

## Try the two roles

[Open the workbench](https://auris-red.vercel.app/dashboard) without setup or registration. Choose either role for a private, two-hour copy of a completed synthetic Example Optics appraisal.

| Choose | Try | Check |
| --- | --- | --- |
| **Enter as analyst** | Correct the anchor price to ₹105 using the letter. Record a decision for the R01 rating check and select **Submit as maker**. | **Compare** shows the blocked allocation becoming ₹3.15 crore. The audit ZIP records the change in `review-events.json`. |
| **Enter as reviewer** | Open the prepared submission, inspect the evidence and enter a reason. Select **Approve as checker** or **Reject**. | Refresh the case and check the decision history. |

Save your downloads before **End session & switch role**. The reviewer exercise starts a separate case. For a shared handoff, uploads or release, use [two staff accounts](Docs/workbench-access.md#staff-accounts) on a private installation. [Step-by-step walkthrough](Docs/demo-questions.md) · [Read-only snapshot](https://auris-red.vercel.app/dashboard?snapshot=1)

**Sample downloads** · [IPO working paper](frontend/public/examples/ipo-working.xlsx) · [IC note](frontend/public/examples/ic-note.docx) · [Exceptions and compliance](frontend/public/examples/exceptions-compliance.xlsx) · [Audit ZIP](frontend/public/examples/audit.zip)

These are fixed examples. Open **Reports** in the workbench for all five downloads from your current case, including the IC note as both DOCX and PDF.

## Results and limits

| Check | Recorded result | Scope |
| --- | --- | --- |
| Coverage | 54 of 54 required fields found | One development packet, 9 files and 604 pages |
| Extraction | 114 of 114 checked values matched, including 57 mandatory values | A person checked the answer key against the same packet used to tune the readers |
| Traceability | 590 of 590 facts linked to a page and region | 562 passed the strict printed-value check. The [scorecard](Docs/evaluation-scorecard.md#traceability) explains the other 28 |
| Calculation | 17 of 19 metrics computed | Free float and proposed bank holding lacked supporting inputs |
| Spreadsheet verification | 16 of 16 formulas matched Python after LibreOffice recalculation | Separate synthetic packet, repeated in [CI](.github/workflows/ci.yml) |
| Review | 7 of 7 policy rules evaluated | Each rule shows the evidence and requires a human decision on how the policy applies |
| Draft generation | 2.69 minutes from intake to five downloads | Local processing only. [Review time and estimated savings](Docs/time-measurement.md) are separate |

The readers were tuned on this issuer. Accuracy on an unseen issuer remains unmeasured. The [evaluation scorecard](Docs/evaluation-scorecard.md) also covers section completeness and missing values. [Template verification](Docs/template-verification.md) records the remaining workbook layout differences.

## Technical architecture and implementation summary

```mermaid
flowchart TD
    A["Offer documents"] --> D["Read and cite each fact"]
    B["Allocation letter"] --> D
    C["Policy and exposure"] --> D
    D --> E["Reconcile and calculate"]
    E --> F["Check policy and flag gaps"]
    F --> G["Analyst review"]
    G -->|Correct and recheck| E
    G --> H["Submit for independent review"]
    G -.-> I["Draft workbook and note"]
    H -->|Reject| G
    H -->|Approve| J["Authorised release"]
    J --> K["Audit package"]
    classDef review fill:#fff2dc,stroke:#be5a15,color:#673706
    classDef data fill:#e7f5ff,stroke:#287bb5,color:#0a3457
    class G,H review
    class A,B,C,D,E,F,I,J,K data
```

- **Read and reconcile.** FastAPI registers each file by SHA-256. LangGraph runs document workers in parallel. PyMuPDF, local OCR and slide readers retain the original text, page, region and extraction method. The [catalogue](backend/app/extraction/FIELD_CATALOGUE.md) defines 167 fields.
- **Calculate and check.** Python `Decimal` formulas record their inputs, versions and blocking reasons. The [policy checks](Docs/contracts/policy-rules.md) keep machine results separate from human determinations.
- **Review and export.** React and TypeScript show source comparisons, exceptions, price scenarios and history. A correction creates a new fact and invalidates affected approvals. The API checks the current version before release.

[Architecture and storage](Docs/architecture.md) · [API contracts](Docs/contracts/data-contracts.md#api-routes) · [Formula catalogue](Docs/financial-calculation-engine/formula-catalogue.md) · [Review workflow](Docs/review-orchestration.md)

## Run locally

Use Python 3.12 and Node.js 22.22.2+ (22.x) or 24.15+ (24.x). SQLite works out of the box without a database server or API keys. **Skip the `.env` file** for this setup. The example configuration selects PostgreSQL.

```sh
git clone https://github.com/Adit-Jain-srm/AURIS.git
cd AURIS
```

**Terminal 1 · API**

Start at the repository root. On Windows use the [PowerShell commands](Docs/development.md#run-the-api).

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,ocr-lite]"
alembic upgrade head
uvicorn app.main:app --reload
```

Open the [API reference](http://localhost:8000/docs). Leave the server running.

**Terminal 2 · Web app**

Open a second terminal at the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Visit [localhost:5173](http://localhost:5173), choose **Open workbench**, then [try either role](#try-the-two-roles). The [direct workbench link](http://localhost:5173/dashboard) skips the landing page. If port 8000 is busy, [switch both terminals to 8011](Docs/development.md#if-port-8000-is-busy).

### Check the seven source files

From `backend/` with the virtual environment active, run one command. It uses the [synthetic packet](fixtures/synthetic/packet/documents) and its own temporary SQLite database. Neither server needs to be running.

```sh
python -m app.devtools.mvp
```

Open the printed `index.html` under `backend/var/demo/`. Check the workbook, DOCX note, exceptions workbook, audit ZIP and [78 labelled values](Docs/mvp-readiness.md#rehearsal-results). The run took about 26 seconds on one local machine after installation. First use can take longer if OCR weights need downloading.

### Quick start with Docker

As an alternative to both terminals, run this from the repository root with Docker running.

```sh
docker compose up --build
```

Open [localhost:8080](http://localhost:8080) and select **Open workbench**. Compose starts PostgreSQL, the API and the web app. Use `docker compose down` to stop them and preserve the data.

## Explore the project

- [Evaluation guide](Docs/submission-checklist.md) · [Documentation index](Docs/README.md) · [Developer guide](Docs/development.md) · [LibreOffice formula check](Docs/mvp-readiness.md#verify-the-spreadsheet)
- [Video in the repository](frontend/public/media/auris-ipo.mp4) · [Original concept deck (PDF)](Docs/AUris_Pitch_Deck.pdf)

The public appraisal files are synthetic. Keep organiser files, licensed sources, private answer keys and credentials outside Git. Follow the [private packet guide](usecase%202_IPO%20Working%20Note6811419/README.md) for authorised inputs.

**Topics** · IPO appraisal · document intelligence · OCR · financial modelling · human review · audit trails
