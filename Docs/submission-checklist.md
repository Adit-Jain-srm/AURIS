# Evaluate the IPO appraisal

[Live site](https://auris-red.vercel.app) · [Workbench](https://auris-red.vercel.app/dashboard) · [Video](https://auris-red.vercel.app/pitch) · [Source](https://github.com/Adit-Jain-srm/AURIS) · [Slides](AURIS-pitch-deck.pptx)

## Start with one figure

The [allocation letter](../fixtures/synthetic/packet/documents/anchor_allocation.pdf) lists 300,000 shares at ₹105. The analyst exercise begins with a conflicting ₹150 entry. Follow the [walkthrough](demo-questions.md) to see why AUris holds the calculation, then check the corrected ₹3.15 crore in the reports.

The live case uses seven fictional Example Optics documents. No registration or local setup is required. To inspect the case offline, use the [MP4](https://auris-red.vercel.app/media/auris-ipo.mp4), [transcript](../frontend/public/media/auris-transcript.txt) and [sample reports](../frontend/public/examples).

## Demonstration sequence

| Show | Evidence |
| --- | --- |
| Document intake and table validation | Use the [local rehearsal](mvp-readiness.md) to show the source packet, OCR crop and reconciliation of investor rows to the letter total. |
| Source conflict | In the analyst exercise compare ₹150 with ₹105, adopt the cited reading and enter the reason. |
| Calculation and policy | Inspect the ₹3.15 crore allocation. Try a different price in the scenario view. Check the rating evidence against [R01](contracts/policy-rules.md) and record a decision before submitting. |
| Review | Start the independent reviewer case. Inspect the submission, enter a reason, approve or reject, and check the history. Use two [staff accounts](workbench-access.md#staff-accounts) to demonstrate a shared handoff. |
| Reports | Open the workbook and IC note. Match the cited value and review event to the audit ZIP. Save each session’s files before switching. |

## Reproduce the checks

- The [local setup](development.md) runs without a hosted service. After installation, `python -m app.devtools.mvp` in `backend/` checks 78 labelled answers and writes the evidence report. [CI](https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml) also verifies the frontend, backend, spreadsheet recalculation and Docker builds.
- The [scorecard](evaluation-scorecard.md) covers a different, nine-document development packet. The [timing study](time-measurement.md) separates processing time from estimated analyst savings. The [template comparison](template-verification.md) records where the workbook differs from the reference.
- Approval applies to a specific version of the appraisal. The bank retains the investment decision. [Organiser material](../usecase%202_IPO%20Working%20Note6811419/README.md) stays outside the public demonstration.
