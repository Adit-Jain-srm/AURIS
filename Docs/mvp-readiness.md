# UC2 MVP audit · 17 December 2026

**Rehearse the synthetic draft. Hold the release tag and submission.**
The main remaining risk is the path from a material conflict to a reviewed, recomputed and
approved output. The current demo stops at evidence, calculations and draft downloads.

## What landed

The [shared issue](https://github.com/Adit-Jain-srm/AURIS/issues/1) requires implementation,
tests and merge before a checkbox closes. This snapshot separates merged code from work
available only on another branch. There was one open issue and no open PRs after #8 merged.

| Work | Evidence at audit time | Remaining action |
|---|---|---|
| Foundation, extraction and recovery | [#6](https://github.com/Adit-Jain-srm/AURIS/pull/6) and [#7](https://github.com/Adit-Jain-srm/AURIS/pull/7) are merged. `SR` at `c18ab74` is included in main. Typed workers, canonical facts, evidence crops and persistent checkpoints exist despite unchecked items. | Verify the real field key manually. A checkpoint by itself does not prove that a reviewer can correct and resume. |
| Financial API | [#8](https://github.com/Adit-Jain-srm/AURIS/pull/8) merged as `1974290`. [Main CI passed](https://github.com/Adit-Jain-srm/AURIS/actions/runs/50071797609). The 13 results include blocked rows. | Add explicit period and basis selection for multi-year statements and confirm eligible share counts. |
| Policy and exposure | [Policy branch](https://github.com/Adit-Jain-srm/AURIS/tree/7bb946d) has registry, evaluation and snapshot code separate from main. Issue #1 asks for YAML while that branch includes JSON drafts. | Integrate and version approved clauses, settle the format, persist results with the rule inputs and handle uncertainty. Confirm issuer, group, annual and CME scope before calculating utilisation and headroom. |
| Reporting and rehearsal | Local `mvp/anchor-demo-verification` includes the reporting and calculations UI branches plus two anchor metrics, workbook comparisons, four draft downloads and an offline evidence review. | Review and merge separately. Confirm template mapping and the required narrative sections against approved samples. |
| Reviewer and approval path | The data model supports review events. This run has zero events. Draft labelling does not enforce access control. | Persist a reasoned correction, revalidate facts, resume after restart, invalidate dependent metrics, policy results and prior approval. Require a separate authorised approver. |

## Rehearse the demo

Follow the [setup commands](../README.md#synthetic-uc2-rehearsal). Open the generated
`index.html` after unzipping the bundle. Opening the HTML alone without its siblings breaks
the downloads. No server is needed to view it.

1. Filter to scanned pages and open an OCR crop. Search for `issuer.name` to compare native
   text. Filter to supporting sources to inspect why three answers use another document.
   Seven policy readings match the answer key and still need review. The market snapshot has
   no recorded retrieval time. Verify its price and lot data before relying on the figures.
2. Expand **Largest anchor investor**. Gamma Life Insurance received 150,000 of 300,000
   shares, or 50.00%. Total anchor allocation was 300,000 × ₹105 = ₹3.15 crore. Inspect the
   source crops, then the independent checks under **Financials** in the recalculated copy.
   This describes the allocation letter. The bank's R06 group limit is a separate check.
3. Show the two informational exceptions (placeholder and redaction), eight blocked metrics
   and seven unevaluated rules. Open the draft IC Note and show the human-owned decision.
   Finish with the original audit ZIP, including input hashes, lineage and the empty event log.

The command checks the seven files against their generators before uploading to a temporary
local API. Vision fallback is disabled. The five manifest entries are checked by size and SHA-256.
The separate LibreOffice container runs offline and writes to a different directory. The check
requires formula cells, populated caches, a zero delta rounded to ten places and equality to the
known result at the reported precision. The optional recalculated workbook and HTML are
rehearsal aids outside the original audit manifest. The demo contains no Tonbo performance data.

## What the measurements establish

The organiser's *UC2 – IPO Note and Investment Working Automation* sets out the tasks on pp. 1–2,
expected outputs on p. 3 and evaluation criteria on p. 4. The
[tracker](https://github.com/Adit-Jain-srm/AURIS/issues/1) mirrors the criteria.
The [seven synthetic fixtures](../fixtures/synthetic/packet) were designed alongside the
extractors. Their [answer key](../fixtures/synthetic/packet/labels/gold_packet.json) covers
only part of the 195 canonical facts. These measurements do not establish real-world accuracy.

| Criterion | Target | Measured on the synthetic packet | Evidence still needed |
|---|---|---|---|
| Extraction · 20% | ≥95% mandatory | 78/78 labelled answers matched, including 28/28 marked mandatory | Independently checked, held-out mandatory fields and failure counts |
| Numerical · 20% | 100% formula driven | 7/15 computed. All seven matched known answers and independent LibreOffice recalculation. Six require period selection and two lack holding inputs. | Exercise the blocked formulas on eligible inputs. Reconcile exposure and additional workbook formulas. |
| Traceability · 15% | 100% material facts | 75/78 direct file and page matches. The NSE parameters supply both band endpoints and lot size. The cited price-band ad supports all three. Verified 74 PDF crops and 4 slide excerpts. | Check every material fact and narrative assertion on unseen inputs. A matching page number alone is insufficient. |
| Policy · 15% | All applicable rules | 0/7 evaluated. Reports show NOT EVALUATED. | Demonstrate R01–R07 with clause, operator, actual, threshold, evidence, explanation, boundary and uncertainty cases. |
| Completeness · 10% | ≥90% of standard IC sections | Draft DOCX and five-sheet XLSX produced. Coverage unscored. | Verify the approved template, count eligible sections and separately identify missing content. |
| Productivity · 10% | ≥60% first-draft time saved | Unmeasured | Time the same appraisal manually and with AURIS, including verification and correction. |
| Usability and audit · 10% | Correct, approve, regenerate and inspect history | Four downloads, evidence links and output hashes available. No approval attempted. | Record a material correction, restart, recalculation, policy recheck and independent sign-off. Verify unauthorised actions are denied. |

## Verification record

The local rehearsal used `f3c7882`, which includes the merged financial engine. The
following checks apply to that code. Hosted CI above covers the earlier main commit.

- Backend checks passed with Ruff, mypy, Alembic upgrade and schema comparison. All
  600 pytest cases passed locally with PostgreSQL 17 and the SeaweedFS S3 endpoint enabled.
- Frontend lint, type checking, 39 tests and the production build passed.
- A fresh local clone and Python 3.12 environment passed the [documented rehearsal](../README.md#synthetic-uc2-rehearsal)
  with LibreOffice. All 93 files in the rehearsal ZIP matched their extracted bytes.
  The original audit manifest verified separately. The seven computed figures linked to
  twelve distinct source inputs.
- Offline Chromium checks at 390 and 1240 pixels covered evidence filters, crop loading,
  figure input links, missing retrieval time warnings, local downloads and page width.
  This offline snapshot remains read-only. The [interactive workbench](workbench-access.md)
  provides independent analyst and reviewer cases.

## Release order

1. **Policy and workflow first.** Resolve [open rule definitions](contracts/policy-rules.md)
   with the policy owner. Keep uncertain inputs pending. Test the first conflicting fact
   through correction, restart and downstream regeneration before extending the UI.
2. **Complete the calculation and report checks.** Use explicit period choices, reviewed
   holdings and approved exposure inputs. Verify the sample templates and exercise missing,
   conflicting and stale cases. Repeat the rehearsal from the candidate commit on a clean install.
3. **Collect release evidence.** Save the measured scorecard, final sample outputs, pitch deck,
   recording and backup. Confirm judge access, data permissions, team details, accepted formats,
   current portal deadline and preview. Save the receipt only after an authorised submission.

Issue #1 lists internal IST targets of 17 December at 20:00 for the MVP and 20 December at noon
for submission. The [public event page](https://assessment.hackerearth.com/community/challenges/hiring/aureka-find-the-insight-find-your-future/)
does not establish the prototype submission deadline. Verify it in the organiser's portal.
