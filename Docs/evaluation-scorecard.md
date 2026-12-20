# AURIS evaluation scorecard

Measured on 18 Dec 2026; the real packet was re-run on 20 Dec 2026 with the redesigned workbench.
Every number carries its denominator. Targets are the organiser's
acceptance indicators, not results: a row says **Measured**, **Partly measured** or
**Not measured**, and what stands in the way. No confidential value appears in this file.

## Summary against the organiser's criteria

| Criterion | Weight | Target | Result | Status |
|---|---:|---|---|---|
| Extraction | 20% | ≥ 95% of mandatory fields | **57 / 57** mandatory key facts and **114 / 114** key facts match, hand-verified; **54 / 54** mandatory fields found | Measured on a development set (see limits) |
| Numerical accuracy | 20% | 100% formula-driven | All metrics are exact-Decimal formulas; **254** known-answer and boundary tests; **17 / 19** compute on the real packet, 2 refuse (missing input); **16 / 16** spreadsheet check formulas recalculated in LibreOffice match the engine exactly (difference 0), and CI repeats this on every change | Measured |
| Traceability | 15% | 100% of material facts cited | **590 / 590** canonical facts of the real run are cited to a document of the run, with a page and region; page images retrieve for **585 / 585** PDF facts (the other 5 are slide text); the cited region prints the value for **562 / 590** on a strict check, and the 28 misses are all explained, none a wrong citation (below); **114 / 114** key facts cite the expected page | Measured |
| Policy compliance | 15% | all applicable rules evaluated | **7 / 7** rules are evaluated; **0** are passed, by design: definitions are unconfirmed, so every outcome is Manual Review | Measured; real outcomes wait on the policy owner |
| Output completeness | 10% | ≥ 90% of IC Note sections | Of the sample's 22 sections, 4 are left to people by design (recommendation and the three sign-offs). All other **18** carry cited content (**100%**), **12** have no gaps, and **78%** of their individual values are filled (183 of 233). Competitive strengths (6) and business strategies (4) are the RHP's own bold headings under "Our Strengths" and "Our Strategies", read from the PDF with their page and position, no AI involved | Measured on the real packet, 20 Dec, with a run that was discarded afterwards; target met |
| Productivity | 10% | ≥ 60% time saved | Machine side measured on the real packet: **2.69 min** from first upload to the five drafts. Human review time and the manual baseline are not yet measured (see `Docs/time-measurement.md`) | **Partly measured**; no saving is claimed |
| Usability and audit | 10% | correct, approve, regenerate, inspect history | Correction, re-verification, recalculation, resume, maker-checker sign-off and audit package all work end to end. The run page guides each role in three steps (resolve flagged items, check policy rules, submit or approve), shows each cited value inside a window of its source page, and marks every exception open or resolved | Individual sign-in and reviewer permissions tested locally; re-run on the real packet on 20 Dec |

## Extraction

- **Packet:** 9 documents, 604 pages (the RHP is 554). Native text first, OCR on scanned pages,
  vision-LLM fallback off.
- **Answer key:** 114 facts, 57 of them mandatory. The key was first drafted with AI help.
- **Hand verification (18 Dec):** the project reviewer checked all **114 / 114** facts against the
  source pages, using the cropped source image (109 facts) or the slide text (5 facts).
  - 87 were marked correct on sight.
  - 26 were first marked wrong and re-entered with the printed value. In every case the printed
    value differs from the stored one only by the unit: 23 are printed in INR million (stored in
    INR crore, exactly one tenth), 2 in rupees (exactly one ten-millionth), and 1 is a loss
    printed in brackets. The stored values equal the page after conversion. **0 extraction
    errors were found.**
  - 1 was unsure (nil fresh issue). The page states the company receives no proceeds, so zero is
    right.
- **Result:** 114 / 114 correct, 57 / 57 mandatory, 114 / 114 cited on the expected page.
- **Lesson recorded:** the review sheet showed stored crore values beside pages printed in
  millions. It should show the printed value and unit as well.
- **Synthetic packet:** 78 / 78, true by construction. It tests the tooling, not accuracy.

## Numerical accuracy

- One authoritative engine, Python `Decimal` (19 metrics); no model arithmetic. Results carry formula,
  version and input lineage; missing, zero-denominator, non-comparable or mixed-basis inputs
  refuse to compute.
- **254** known-answer, boundary and refusal tests across growth, margins, ROE, leverage,
  valuation, share capital, anchor, exposure headroom, units and persistence.
- Hand-checked on the synthetic packet: revenue growth, PAT growth, PAT margin, ROE, debt to
  equity and the four exposure headroom metrics.
- Every computed metric has an independent spreadsheet formula (16 / 16 on the synthetic packet).
- **LibreOffice recalculation (19 Dec):** `python -m app.devtools.mvp --recalculate` has LibreOffice
  recalculate the generated workbook. All **16 / 16** check rows are live formulas whose recalculated
  value equals the engine's exact Decimal result (difference 0). CI runs the same check on every
  change. It uses the synthetic packet; the real workbook was not recalculated.
- Real packet: **17 / 19** metrics compute. Free float and bank holding refuse because no source
  document states their inputs: the RHP's post-offer shareholding table is [●] until the offer is
  final, and the bank's holding and proposed allotment are the analyst's inputs.

## Traceability

Measured on the real packet on 19 Dec with `python -m app.devtools.citation_coverage`, which
re-checks every canonical fact with the same verification the review screen uses.

| Check | Result |
|---|---:|
| Canonical facts cited (evidence exists) | **590 / 590** |
| Evidence belongs to a document of the run | 590 / 590 |
| Evidence has a page and a region | 590 / 590 |
| Page image retrieves (PDF-sourced facts) | **585 / 585** |
| Cited region prints the value (strict check) | **562 / 590** |

The strict check cannot read some correct citations. Its 28 misses, by reason:

| Why the check missed | Count | Example of what is printed |
|---|---:|---|
| Negative number in brackets (the 3-month loss, cash flow) | 15 | a figure in brackets |
| Nil shown as a dash or in words | 9 | a dash, "Nil" |
| Number written as a word | 3 | "six", "eighteen" |
| Needs a look | 1 | an exchange shown by its full name; read by hand, correct |

So **0** of the 590 citations is wrong on this review. The 12 misses the tool could not
classify by pattern were opened and read by hand. The other 16 were classified by pattern.

- 114 / 114 key facts also cite the page the answer key expects, and the reviewer checked a
  source crop for 109 of them (the other 5 are slide text) with no mismatch.
- Every report cell carries a source or says it is not available.
- Not measured: citation coverage on a second company, and a separate human review of all 590.

## Policy compliance

- 7 / 7 rules (R01 to R07) are represented, versioned and evaluated; unresolved rules never pass.
- 0 rules are passed or failed on real data: the exact operators, denominators and scope are
  still to be confirmed from the approved policy. This is the largest open item.

## Re-run on the real packet, 20 Dec 2026

The nine permitted documents (604 pages) were selected again in the local workbench and a new
run started. It reproduced the earlier result: **590** canonical facts, **54 / 54** mandatory
fields, and the workflow **paused for review** on **7** blocking or critical items (with 20
facts flagged for a closer look) instead of producing figures from disputed inputs. The issuer
name on the run page, *Tonbo Imaging India Limited*, is itself an extracted fact; nobody typed it.

## Tests and logs

- Backend: 976 tests collected. CI (Python 3.12, PostgreSQL, S3) is green on `main`. On Python
  3.14 locally one calculation test fails (non-finite value), as it does on `main`; it passes
  on 3.12.
- Frontend: 73 tests, lint, typecheck and build pass.
- One CI run failed once on `main` in the packet extraction test and passed on re-run without
  any code change; it is recorded as a flaky test to harden.

## Limits of this scorecard

1. **Development set, not held-out.** The extractors were tuned on these same documents, so
   100% here is not a forecast for unseen documents. No second company's documents exist.
2. **One reviewer** verified the answer key.
3. **No time-saved result.** The machine side is measured (2.69 min); a like-for-like manual versus assisted timing, with the reviewer's stopwatch time, has not been run.
4. **Policy outcomes are placeholders** until the policy owner confirms the definitions.
5. **Access** uses individual password accounts and a configured approver list. Guest decisions are isolated from staff work.
6. IC Note completeness is counted per section and per value by
   `backend/app/devtools/ic_completeness.py`; an independent security audit remains outstanding.

## Reproduce

```
cd backend
python -m app.devtools.mvp                      # synthetic packet, all outputs
python -m app.extraction.evaluate --gold <key.json> --run <run id>   # key stays git-ignored
python -m app.devtools.citation_coverage --run <run id>               # cited, located, value printed
pytest                                           # backend tests
```

The real documents and the answer key are confidential and stay out of git (`/data/`,
`/private/`). Only counts appear here.
