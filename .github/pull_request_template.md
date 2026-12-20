## What and why

<!-- Describe the user-visible result and link the issue if applicable. -->

## How it was checked

<!-- List the checks run, their results and any remaining limits. Use synthetic examples for screenshots. -->

## Checklist

- [ ] CI is green (backend lint, types, tests, PostgreSQL, S3, frontend checks, LibreOffice recalculation and Docker builds).
- [ ] No confidential or licensed documents, extracted values from them, or credentials are in this change (`data/`, `private/`, `fixtures/real/`, `.env` stay out).
- [ ] Results on synthetic documents are labelled SYNTHETIC and are not presented as Tonbo results.
- [ ] External vision and narrative providers stay disabled unless explicitly approved for the source classification.
- [ ] Financial calculations use the Decimal engine.
- [ ] Targets and accuracy figures are reported only where measured, with their denominators.
- [ ] Model changes have an Alembic migration (`alembic check` passes). Contract changes regenerate `Docs/contracts/schemas` and `FIELD_CATALOGUE.md`.
- [ ] Reviewed by someone other than the author.
