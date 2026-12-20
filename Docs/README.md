# AUris documentation

[Project overview](../README.md) · [Live workbench](https://auris-red.vercel.app/dashboard) · [Pitch and chapters](https://auris-red.vercel.app/pitch) · [MP4](../frontend/public/media/auris-ipo.mp4) · [Transcript](../frontend/public/media/auris-transcript.txt) · [English subtitles](../frontend/public/media/auris-ipo.en.srt)

## Evaluate the product

| Task | Where to start |
| --- | --- |
| Present the problem and results | [13-slide pitch deck](AURIS-pitch-deck.pptx) · [Original concept deck](AUris_Pitch_Deck.pdf) |
| Trace a price discrepancy and try both roles | [Demo questions](demo-questions.md) · [Guest and staff access](workbench-access.md) |
| Inspect the output | [Synthetic downloads](../frontend/public/examples) · [Template verification](template-verification.md) |
| Reproduce the numbers | [Local rehearsal](mvp-readiness.md) · [Scorecard](evaluation-scorecard.md) · [Timing method](time-measurement.md) |
| Check the demonstration against the source files | [Evaluation guide](submission-checklist.md) · [Private packet handling](../usecase%202_IPO%20Working%20Note6811419/README.md) |

## Inspect the implementation

- [Technical architecture](architecture.md) covers runtime boundaries, data flow, recovery and storage. [Development](development.md) covers installation, verification and deployment.
- [Contracts](contracts/README.md) connect the [field catalogue](../backend/app/extraction/FIELD_CATALOGUE.md), [records and API](contracts/data-contracts.md), [JSON schemas](contracts/schemas) and [synthetic fixtures](../fixtures/synthetic/README.md).
- [Calculation engine](financial-calculation-engine/overview.md) links to the [19 formulas](financial-calculation-engine/formula-catalogue.md), [API](financial-calculation-engine/api.md), [input rules](financial-calculation-engine/validation-and-business-rules.md), [revision history](financial-calculation-engine/persistence-and-audit.md) and [tests](financial-calculation-engine/testing-and-limitations.md).
- [Policy definitions](contracts/policy-rules.md) and the [registry](contracts/policy-registry.md) explain why open definitions require a person. [Review and sign-off](review-orchestration.md) follows a change through the reports and decision history.
- [Landing page and pitch](../frontend/src/landing/motion.md) describes the interactive example, accessibility and media refresh.

## Earlier project material

The [solution brief](AU_Bank_IPO_Solution_Brief.docx), [product roadmap](AU%20BANK%20HACKATHON%20_%20PRODUCT%20ROADMAP.docx0c0f9f4.pdf) and [user manual](User%20manual2c81aab.pdf) are reference documents. Use the [current workbench guide](workbench-access.md) for sign-in and the [scorecard](evaluation-scorecard.md) for measured results.
