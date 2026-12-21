# Template verification

The [report mapping](../backend/app/exports/templates.py) stores labels and layout rules from the reference IPO Working workbook and IC note. Source files remain private. The [checker](../backend/app/devtools/template_check.py) compares labels and order. It does not validate financial values or visual styling.

## Result on 20 December 2026

A fresh [synthetic run](mvp-readiness.md) passed both output-to-code checks. The separate comparison between the code and the supplied workbook flagged differences. The full checker returned exit code 1.

| Comparison | Result |
| --- | --- |
| Generated workbook against code | All expected sheets and labels present in the expected order |
| Generated note against code | Header, headings, order and table labels matched |
| Reference note against code | Header, headings, order and table labels matched |
| Reference workbook against code | Sheet names matched. Six summary labels were unmatched. Five summary and eight working-sheet labels were flagged for ordering. |

The earlier check counted 146 mapped labels across the samples. The current check compares each sheet separately and checks order. Reconcile the unmatched labels and ordering with the template owner before claiming an exact workbook match. The public CI suite checks synthetic outputs against the code and cannot access the private reference files.

## What was compared

| Area | Sample | AURIS (`templates-1.0.0`) |
|---|---|---|
| Sheet names | `IPO Summary`, `IPO working` | Same two sheets first, then Summary, Facts, Financials, Policy & Limits, Exceptions & Sources |
| IPO Summary layout | Labels in A, values in B | Same; C unit or period, D a plain note, E the source citation (additions) |
| Summary labels | Issue details, price band, lot, EPS and P/E, category table, application, policy table, limits | Mapped in code, with the reference differences recorded above |
| Derived cells | Spreadsheet formulas | Formulas for P/E, category % and amount, extra shares, full book size, application and allotment, available limit, cost of funds and the scenario table (subscription times 50–200) |
| Reviewer inputs | Typed values | Yellow cells left blank (bank proposal, limits, margin, TREPS/FD rates, listing premium); nothing filled from a source |
| IC Note header | `INVESTMENT APPROVAL NOTE` | Same, with a page number footer |
| IC Note sections | 22 headings | All 22 in the sample's order; AURIS adds Financial Analysis, Valuation, Anchor Assessment, Key Risks, Open Exceptions, a cited facts register, system calculations and sources |
| Tables | Memo, executive summary, limits, policy guidelines, regulatory limits, signatures, directors, key financials, peers | Same columns and row labels |
| Evidence citations | None in the sample | Every value cell carries `Source: <file>, page(s) N–M`, or *Not available in source: analyst to complete* |
| Recommendation | Written and signed by people | Left blank, with "AURIS does not generate a recommendation"; Proposed by / Checked by / Approved by blank |
| AI commentary | None | Labelled *AI-generated analysis — subject to analyst review*, with a status line and sources; only checked, cited, unexpired text |

## How to re-run

Run the [rehearsal](mvp-readiness.md) first. From `backend/`, set `SAMPLE_XLSX` and `SAMPLE_DOCX` to the private reference paths and `REPORT_DIR` to the printed directory containing the generated workbook and note.

```bash
python -m app.devtools.template_check \
  --sample-xlsx "$SAMPLE_XLSX" --sample-docx "$SAMPLE_DOCX" \
  --xlsx "$REPORT_DIR/ipo-working.xlsx" --docx "$REPORT_DIR/ic-note.docx"
```

## Human review

Confirm whether the extra citation columns, sections and annexure are appropriate for the committee. The readers can extract strengths and strategies from the prospectus headings. An analyst still checks context and completes missing sections. Recommendation and signatures remain human responsibilities.
