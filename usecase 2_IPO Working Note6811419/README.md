# UC2 input packet

This is the local intake directory for the AUreka IPO Working and IC Note exercise. Section 6 of the organiser’s `05_Read_Me.docx` restricts use to the authorised exercise and evaluation. The public repository contains this guide and a [complete synthetic case](../fixtures/synthetic/README.md) that can be run without the supplied files.

| Supplied folder | Purpose | Public equivalent |
| --- | --- | --- |
| `01_Governance` | Scope, data definitions and handling instructions | [Contracts](../Docs/contracts/README.md) and [evaluation criteria](../Docs/evaluation-scorecard.md) |
| `02_Public_Input_Data` | Offer documents, allocation letter, dated market material and rating rationale | [Example Optics documents](../fixtures/synthetic/packet/documents) |
| `03_Redacted_Internal_Data` | Policy clauses and exposure information | [Synthetic policy](../fixtures/synthetic/packet/documents/investment_policy.pdf) and [exposure slides](../fixtures/synthetic/packet/documents/cme_exposure.pptx) |
| `04 Expected Output` | Reference workbook and committee note | [Sample reports](../frontend/public/examples) and [mapping checks](../Docs/template-verification.md) |

## Authorised local run

1. Keep the organiser’s directory tree under this folder or in private storage. Git ignores all children here except this guide. Check file classifications and permitted use before processing.
2. Start a [private installation](../Docs/development.md) with analyst and reviewer accounts. Leave external providers off. Use the approved snapshots and record their dates.
3. Register the source documents as a separate case, confirm document types and review the citations. Keep reference outputs separate from extraction inputs.
4. Compare the generated files with the references using the [template checker](../Docs/template-verification.md#how-to-re-run). Keep originals, screenshots, private results and answer keys within the authorised environment.
