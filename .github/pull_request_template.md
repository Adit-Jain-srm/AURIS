## What and why

<!-- What this changes, and which backlog item in issue #1 it closes. -->

## How it was checked

<!-- Commands run and their results (tests, lint, a run on the synthetic packet, screenshots). -->

## Checklist

- [ ] CI is green (backend lint, types, tests, PostgreSQL, S3; frontend lint, types, tests, build; Docker build).
- [ ] No confidential or licensed documents, extracted values from them, or credentials are in this change (`data/`, `private/`, `fixtures/real/`, `.env` stay out).
- [ ] Results on synthetic documents are labelled SYNTHETIC and are not presented as Tonbo results.
- [ ] No document is sent to an external model unless the vision fallback gates allow it (approved, and within the confidentiality limit).
- [ ] No arithmetic is done by a model; calculations go through the one Decimal engine.
- [ ] Targets and accuracy figures are reported only where measured, with their denominators.
- [ ] Model changes have an Alembic migration (`alembic check` passes); contract changes regenerate `Docs/contracts/schemas` and `FIELD_CATALOGUE.md`.
- [ ] Reviewed by someone other than the author.
