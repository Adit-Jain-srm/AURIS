<h1 align="center">AUris · IPO appraisal workbench</h1>
<p align="center"><strong>AI extracts. Code calculates. Humans approve.</strong><br>AUreka Hackathon · PS 02 · IPO Working and Investment Committee Note</p>
<p align="center">
  <a href="https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml"><img alt="Build and test status on main" src="https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="Docs/development.md"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-285680"></a>
  <a href="Docs/architecture.md"><img alt="FastAPI and LangGraph" src="https://img.shields.io/badge/FastAPI-LangGraph-08796B"></a>
  <a href="frontend/package.json"><img alt="React and TypeScript" src="https://img.shields.io/badge/React-TypeScript-1469AC"></a>
  <a href="https://auris-red.vercel.app/dashboard"><img alt="Try the synthetic demo" src="https://img.shields.io/badge/Demo-synthetic-BA4300"></a>
</p>

<p align="center">
  <a href="https://auris-red.vercel.app/pitch"><img src="frontend/public/media/auris-poster.webp" width="860" alt="Watch the pitch. Can you spot the typo in the Example Optics worksheet?"></a>
</p>

<p align="center">
  <a href="https://auris-red.vercel.app/dashboard"><strong>Open workbench</strong></a> ·
  <a href="https://auris-red.vercel.app/pitch">Watch pitch</a> ·
  <a href="https://auris-red.vercel.app/media/auris-ipo.mp4">MP4</a> ·
  <a href="frontend/public/media/auris-transcript.txt">Transcript</a> ·
  <a href="frontend/public/media/auris-ipo.en.srt">Subtitles</a> ·
  <a href="Docs/AURIS-pitch-deck.pptx">Pitch deck (PPTX)</a> ·
  <a href="Docs/AUris_Pitch_Deck.pdf">Concept deck (PDF)</a>
</p>

## About

An analyst enters **₹150** per share. The allocation letter says **₹105**. Across 300,000 shares, that transposition would overstate the anchor allocation by **₹1.35 crore**.

AUris flags the disagreement, shows the cited page and holds the calculation until an analyst resolves it. The corrected **₹3.15 crore** flows into the IPO workbook and the draft Investment Committee (IC) note. A second person can check the source, the arithmetic and the reason for the change before approving that version. The bank retains the investment decision.

## Try the two roles

[Open the workbench](https://auris-red.vercel.app/dashboard) without registration. Both exercises use **synthetic Example Optics** documents.

1. **Enter as analyst.** Open the anchor price conflict, compare the letter with the entered price and adopt ₹105 with a reason. Inspect the recalculation, record your R01 decision and submit the draft.
2. **Enter as reviewer.** Save your audit ZIP first. Use **End session & switch role** to open a separate prepared submission. Check the evidence and conditions. Approve or reject with a reason, then inspect the decision history.
3. **Check the record.** In the analyst ZIP, find the change in `review-events.json` and follow its inputs in `lineage.json`.

Each guest gets an isolated two-hour session. Switching roles starts a different case. For a shared handoff, uploads or release, use [two staff accounts](Docs/workbench-access.md#staff-accounts) on a private installation. A [read-only snapshot](https://auris-red.vercel.app/dashboard?snapshot=1) is also available.

**Sample downloads** · [IPO working paper](frontend/public/examples/ipo-working.xlsx) · [IC note](frontend/public/examples/ic-note.docx) · [Exceptions and compliance](frontend/public/examples/exceptions-compliance.xlsx) · [Audit ZIP](frontend/public/examples/audit.zip)

These files are fixed examples. The workbench generates fresh reports, including a PDF of the note, from the current case. The [video file](frontend/public/media/auris-ipo.mp4) is also included in the repository.

## Results and limits

| Check | Recorded result | Scope |
| --- | --- | --- |
| Coverage | 54 of 54 required fields found | One development packet, 9 files and 604 pages |
| Extraction | 114 of 114 checked values matched, including 57 mandatory values | A person checked the answer key against the same packet used to tune the readers |
| Traceability | 590 of 590 facts linked to a page and region | 562 passed the strict printed-value check. The [scorecard](Docs/evaluation-scorecard.md#traceability) explains the other 28 |
| Calculation | 17 of 19 metrics computed | Free float and proposed bank holding lacked supporting inputs |
| Spreadsheet verification | 16 of 16 formulas matched Python after LibreOffice recalculation | Separate synthetic packet, repeated in [CI](.github/workflows/ci.yml) |
| Review | 7 of 7 policy rules evaluated | All required manual review pending confirmation of the policy definitions |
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

## Quick start with Docker

From the repository root, run Docker Compose with the default local settings.

```sh
git clone https://github.com/Adit-Jain-srm/AURIS.git
cd AURIS
docker compose up --build
```

Open the [local workbench](http://localhost:8080/dashboard) or [API reference](http://localhost:8000/docs). Guest cases work without staff passwords. For a fresh extraction, [configure an analyst](Docs/workbench-access.md#staff-accounts), upload the [seven synthetic files](fixtures/synthetic/packet/documents), mark them synthetic, confirm the types and start a run. Use `docker compose down` to stop the services and preserve the data.

## Synthetic UC2 rehearsal

From `backend/` with an active Python 3.12 environment, build a self-contained evidence report.

```sh
python -m pip install -e ".[dev,ocr-lite]"
python -m app.devtools.mvp
```

Open the printed `index.html` or extract the entire ZIP from `backend/var/demo/`. To verify the workbook independently, run the [LibreOffice check](Docs/mvp-readiness.md#verify-the-spreadsheet). This rehearsal uses a temporary SQLite database and does not approve or release a case.

## Local development

The [developer guide](Docs/development.md) covers Python and Node setup, PostgreSQL, S3, OCR, optional model providers, tests and rebuilding the public snapshot. The [documentation index](Docs/README.md) lists the demo script, design decisions, submission checks and supporting evidence.

Keep organiser files, licensed sources, answer keys and credentials out of public Git. Follow the [private packet guide](usecase%202_IPO%20Working%20Note6811419/README.md) for authorised inputs.

**Topics** · IPO appraisal · document intelligence · OCR · financial modelling · human review · audit trails
