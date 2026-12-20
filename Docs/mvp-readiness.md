# Reproduce the synthetic appraisal

Use this rehearsal to inspect extraction and calculation locally. For a live correction and an independent decision, use the [interactive exercises](demo-questions.md). The offline rehearsal deliberately runs through the review gate with no human decisions.

## Generate the report

After [installing the backend](development.md#run-the-api), run one command from `backend/` with the virtual environment active. The API and web app can stay stopped.

```sh
python -m app.devtools.mvp
```

The [rehearsal](../backend/app/devtools/mvp.py) checks the seven synthetic inputs against their generators, creates a temporary SQLite database, runs local OCR and exports drafts. It writes `var/demo/<run-id>/index.html` and a sibling `AURIS-UC2-SYNTHETIC-<run-id>.zip`. Extract the full ZIP before opening its index so citations and downloads work.

The HTML report links to `ipo-working.xlsx`, `ic-note.docx`, `exceptions-compliance.xlsx` and `audit.zip`. To download the note as a PDF, open **Reports** in the [interactive workbench](https://auris-red.vercel.app/dashboard).

## Inspect the evidence

1. Filter the scored answers by scanned pages. Open a crop, then inspect `issuer.name` to compare a native-text citation. Inspect the supporting sources for the band endpoints and lot size.
2. Follow the anchor allocation to the letter. With 300,000 shares at ₹105, the total is ₹3.15 crore. The largest investor received 150,000 shares, or 50%. Investor concentration and the bank’s group exposure limit are separate checks.
3. Open the workbook’s **Financials** sheet. Check a blocked metric and its missing input. Review the policy rows and the human-owned recommendation in the note.
4. Unpack `audit.zip`. Match the seven document hashes and five output checksums in `manifest.json` to the files. The rehearsal has no approval and an empty `review-events.json`.

## Rehearsal results

The synthetic run on 20 December 2026 produced the following results. The [answer key](../fixtures/synthetic/packet/labels/gold_packet.json) covers a subset of the facts and was developed with the readers.

| Check | Result |
| --- | --- |
| Source documents and canonical facts | 7 documents, 195 canonical facts |
| Labelled answers | 78/78 matched, including 28/28 required values |
| Evidence | 75 selected sources and 3 supporting sources, with 74 PDF crops and 4 slide excerpts |
| Calculations | 16 computed. EBITDA margin, free float and proposed bank holding were blocked by missing inputs |
| Policy | 7 evaluations required manual review. A placeholder and a redaction were also flagged |
| Outputs | 3 draft reports, lineage and event log checked against the manifest |

The fictional packet tests a known path. See the [development-packet evaluation](evaluation-scorecard.md) for results from a different set of documents.

## Verify the spreadsheet

Run from `backend/` with Docker running.

```sh
docker build -t auris-calc-check:local -f LibreOffice.Dockerfile .
python -m app.devtools.mvp --recalculate
```

LibreOffice recalculates a separate copy of the XLSX in an offline container. The check requires live formulas and cached results matching the engine at the reported precision. The original workbook stays intact for checksum verification. The [spreadsheet CI job](../.github/workflows/ci.yml) runs this check on every pull request and push to main.

## What still needs validation

Test on an unseen issuer with an independently prepared key. Confirm the [policy definitions](contracts/policy-rules.md) and [workbook layout](template-verification.md) with their owners. Repeat the [timing study](time-measurement.md) with more reviewers and a complete manual baseline before generalising the result.
