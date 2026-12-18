# Template verification

AURIS's IPO Working (XLSX) and IC Note (DOCX) were mapped to the approved sample templates
supplied for the use case (an IPO Working workbook and an Investment Approval Note for a real
issuer). The samples are confidential and stay out of git (`/private/`); this repository holds
labels only, never their values.

## What was compared

| Area | Sample | AURIS (`templates-1.0.0`) |
|---|---|---|
| Sheet names | `IPO Summary`, `IPO working` | Same two sheets first, then Summary, Facts, Financials, Policy & Limits, Exceptions & Sources |
| IPO Summary layout | Labels in A, values in B | Same; C unit or period, D a plain note, E the source citation (additions) |
| Summary labels | Issue details, price band, lot, EPS and P/E, category table, application, policy table, limits | All present with the sample's wording and order, including its spelling ("Lisiting Date") |
| Derived cells | Spreadsheet formulas | Formulas for P/E, category % and amount, extra shares, full book size, application and allotment, available limit, cost of funds and the scenario table (subscription times 50–200) |
| Reviewer inputs | Typed values | Yellow cells left blank (bank proposal, limits, margin, TREPS/FD rates, listing premium); nothing filled from a source |
| IC Note header | `INVESTMENT APPROVAL NOTE` | Same, with a page number footer |
| IC Note sections | 22 headings | All 22 in the sample's order; AURIS adds Financial Analysis, Valuation, Anchor Assessment, Key Risks, Open Exceptions, a cited facts register, system calculations and sources |
| Tables | Memo, executive summary, limits, policy guidelines, regulatory limits, signatures, directors, key financials, peers | Same columns and row labels |
| Evidence citations | None in the sample | Every value cell carries `Source: <file>, page(s) N–M`, or *Not available in source: analyst to complete* |
| Recommendation | Written and signed by people | Left blank, with "AURIS does not generate a recommendation"; Proposed by / Checked by / Approved by blank |
| AI commentary | None | Labelled *AI-generated analysis — subject to analyst review*, with a status line and sources; only checked, cited, unexpired text |

## How to re-run

```
cd backend
python -m app.devtools.template_check \
  --sample-xlsx "../private/uc2/04 Expected Output/<sample>.xlsx" \
  --sample-docx "../private/uc2/04 Expected Output/<sample>.docx" \
  --xlsx <generated ipo-working.xlsx> --docx <generated ic-note.docx>
```

It prints JSON with lists of missing sheets, labels and headings (labels only, no cell values)
and exits 1 on any miss. The packet end-to-end test runs the same check on generated output.

## Result (2026-12-18)

The original sample comparison reported all 146 mapped labels. The current checker also tests
each workbook sheet separately and checks row order. CI uses the synthetic output to verify
the mapping and deliberately moves, removes and reorders labels to test for regressions.
The confidential samples are unavailable in CI. Rerun the command above with the originals
to verify them under the stricter checks. All figures in an export come from its own run.

## Still for people to confirm

- That the additions (columns C–E, the extra sections and annexure) are acceptable to the
  committee.
- The sample's free-text sections (promoter background, competitive strengths, strategies) are
  left as *analyst to complete*: AURIS does not extract them.
