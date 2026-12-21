# Orchestration and human review

The analyst checks evidence and submits the draft. A different authorised person reviews that exact version. [Staff roles](workbench-access.md#staff-accounts) govern who can submit, approve, reject or release. Guest scenarios are independent copies.

[Workflow graph](../backend/app/workflow/graph.py) · [Review services](../backend/app/review) · [API](../backend/app/api/review.py)

## Workflow and checkpoints

```mermaid
flowchart TD
    Ingest["Ingest each document"] --> Extract["Run readers in parallel"]
    Extract --> Merge["Aggregate and record manifest"]
    Merge --> Calc["Calculate metrics and evaluate policy"]
    Calc --> Gate{"Open blockers?"}
    Gate -->|Yes| Hold["Checkpoint and wait for analyst"]
    Hold -->|Resume| Verify["Reverify and refresh affected records"]
    Verify --> Gate
    Gate -->|No| Final["Complete run and allow submission"]
```

- **One LangGraph thread per run**: `thread_id = run:<run id>`. Every step is checkpointed:
  in PostgreSQL when the database is PostgreSQL, otherwise in a SQLite checkpoint file next to
  the SQLite database (`<db>-checkpoints.sqlite`, or `AURIS_CHECKPOINT_PATH`). A run interrupted
  for review therefore survives a server restart and resumes on the same thread.
- **`review_gate`** reads the database and lists what is unresolved. **`await_review`**
  interrupts (`langgraph.types.interrupt`) with that list; the run becomes `interrupted` and the
  list is stored in `run.manifest.review_gate`.
- **Resuming** (`POST /api/runs/{id}/resume`) answers the interrupt. The graph always goes
  through **`reverify`** next: every reviewer-supplied fact is re-verified against its evidence
  (a failure raises a blocking `validation_failure` exception), metrics are recomputed, policy
  rules re-evaluated and report sections refreshed. Then the gate checks again: the run either
  completes or is interrupted again with what remains. Finished steps (ingestion, extraction
  workers) never run again.
- `GET /api/runs/{id}/checkpoint` shows the thread, next step, pending interrupt and how many
  checkpoints exist, and whether the checkpointer is durable.

### What interrupts a run

| Gate | Raised by an **open** exception of kind | Severity |
|---|---|---|
| `missing_evidence` | `missing_field`, `placeholder`, `redacted_value`, `extraction_error` | blocking |
| `material_conflict` | `source_conflict`, `validation_failure`, `basis_mismatch` | blocking or critical |
| `stale_data` | `stale_data`; also any metric invalidated and not recomputed | critical or worse |
| `uncertain_policy` | `policy_uncertain` (one per rule whose current outcome is manual review) | critical |
| `blocking_exception` | any other blocking exception | blocking |

Everything else (conditional or informational) can wait for sign-off and does not interrupt.
`AURIS_REVIEW_INTERRUPTS=false` runs straight through; the same items then block sign-off.

## Exception queue and decisions

`GET /api/runs/{id}/review/queue` lists every exception with its severity, status and the gate it
triggers, the current fact it concerns and its decisions so far: open items that interrupt the
run first. `GET /api/runs/{id}/review/exceptions/{exception_id}` is the **evidence comparison**:
the current fact, every canonical row for the key (superseded ones included), every reading
(agreeing and competing), the source regions with their image crops, the policy evaluation for
a policy item, and the audit trail.

If several periods or entities match, select the fact to correct. A candidate must match
that fact's field, period, entity and accounting basis. When a missing fact has no suggested
citation, search the run's documents with `GET …/review/evidence?q=…` and choose a source
that prints the value. A correction cannot close an unrelated exception.

Every decision needs an `actor` and a `rationale` (at least three characters).
The server takes the actor from the authenticated session. It rejects a different actor
in the request. Send the session cookie and `X-Auris-Request: 1` on writes.
See [workbench access](workbench-access.md) for roles, sign-in and guest isolation.

| Decision | Route | Effect |
|---|---|---|
| Confirm a fact | `POST …/review/facts` `{"action": "confirm", "field_id"}` | New canonical row with the same value, superseding the old one |
| Correct a fact | `POST …/review/facts` `{"action": "correct", "field_id", "value" \| "candidate_id", "evidence_id"?}` | New canonical row with the reviewer's value (method `manual`) or an adopted reading |
| Supply a missing fact | `POST …/review/facts` `{"action": "correct", "field_key", "value", "evidence_id", "period"?}` | New canonical row, no predecessor |
| Waive | `POST …/review/exceptions/{id}/waive` | Closes a non-blocking exception. Blocking ones must be fixed. On a `policy_uncertain` item it **defers** the rule: it stays manual review (pending) and visible |
| Comment | `POST …/review/exceptions/{id}/comment` | Event only |
| Policy determination | `POST …/review/policies/{R01…R07}` `{"outcome": "pass" \| "fail" \| "conditional"}` | A reviewer `policy_tests` row next to (never over) the engine's |

**Original values are preserved.** A stored fact is never edited. Each decision adds a new row
whose `supersedes_id` names the row it replaces, and an append-only `review_events` row holding
the actor, the time, the rationale, and the before and after values (with the re-verification
result). `GET …/fields` lists current facts; `?include_superseded=true` lists the whole chain;
`GET …/review/facts/{id}/history` returns one chain, oldest first, with its events.

**Re-verification.** A reviewer-supplied fact must be catalogued, in the catalogue unit, with an
exact Decimal, a period where the field needs one, and cite evidence from one of the run's
documents that prints the value. If any check fails the fact stays `needs_review` and the
exception stays open. Corrections are re-verified again when the workflow resumes.

A run with reviewer decisions can no longer have its extraction re-run in place
(`ReviewedRunError`): that would discard the review. Start a new run instead.

## Lineage

`GET /api/runs/{id}/lineage` returns the graph

```
source (evidence) ─▶ field ─▶ formula ─▶ metric ─▶ policy test ─▶ report section
```

with field → policy and field/metric → section edges as well. `?node=metric:<id>` (or
`field:…`, `policy:…`, `section:<name>`) narrows it to everything upstream and downstream of
one node. The static dependency maps (which fields each metric, rule and section can read) are
in `app/review/lineage.py`, so a change to a field that is missing today still reaches what
depends on it.

## Change propagation

Every fact decision runs `propagate_change`:

1. **Invalidate**: the dependent metrics' current revisions and the dependent report sections
   are marked stale.
2. **Recompute** metrics. A metric whose inputs did not really change comes back with the same
   snapshot; one that did gets a new revision (older ones stay, stale).
3. **Re-evaluate** the dependent policy rules. A rule whose inputs changed gets a new evaluation;
   the old one *and any reviewer determination on it* become stale, so a person must decide again.
4. **Refresh** report sections, bumping the revision of each one whose content changed.
5. **Invalidate sign-off**: any active maker, checker or release sign-off on the run.

Each propagation is stored once in `change_propagations` (append-only) with what was affected
and what actually changed. `GET /api/runs/{id}/review/propagations`, `GET …/report-sections`.

## Maker-checker sign-off and release

```mermaid
sequenceDiagram
    participant A as Analyst
    participant S as Appraisal API
    participant R as Reviewer
    A->>S: Submit current version and rationale
    R->>S: Read evidence, policy outcomes and version
    alt Rejected
        R->>S: Reject with a reason
        S-->>A: Return for revision and resubmission
    else Approved
        R->>S: Approve unchanged submission
        R->>S: Request release
        S-->>R: Verify chain and serve release ZIP
    end
```

- A sign-off covers a **content hash** of the active facts, fresh metrics, current policy
  outcomes, exception statuses and report-section revisions. Any change invalidates it.
- **Submit** (`POST …/signoff/submit`) requires a completed workflow, no blocking or stale
  items, verified reviewer facts and a current evaluation for each rule from R01 to R07.
- **Approve / reject** (`POST …/signoff/approve`, `…/reject`) need an actor listed in
  `AURIS_AUTHORIZED_APPROVERS` who is not the maker, and approval needs the content unchanged
  since submission. With no approvers configured nothing can be approved. Rejection revokes
  the submission, its approval and access to any released package. Submit again to restart.
- **Release** (`POST …/release`) is refused (409) until an authorised approval covers the current
  content. `GET …/exports/release.zip` then returns the audit package with `release.json`
  (maker, checker, releaser, content hash) and `"released": true` in its manifest.
  Each download checks the current approver list and the full sign-off chain against
  the same database snapshot used to build the files.
- **Pending and failed policy outcomes stay visible**: `GET …/signoff`, the approval and release
  records and `release.json` list every rule's outcome, with `pending_policies` (manual review,
  including deferred rules) and `failed_policies`. Release does not turn them into passes.

Drafts (XLSX, DOCX, PDF and audit ZIP) are available for completed runs and for runs waiting at
the review gate; they say DRAFT. The files use the coded template mapping
([template-verification.md](template-verification.md)).

- **AI-generated analysis is reviewed like a fact**: each section is accepted or rejected with a
  rationale (a `ReviewEvent` on `narrative_section`), drafts block submission, the current
  sections are part of the sign-off content hash, and a correction to any cited fact marks the
  section stale (`narrative_stale` in the propagation effects), removing it from the note.

## Limits

- **Staff accounts** use individually configured password verifiers. The server restricts
  approval, rejection and release to configured reviewers. There is no SSO or MFA.
  Guest decisions are confined to synthetic cases and cannot release a package.
- **Policy rules are not confirmed** (see [policy-rules.md](contracts/policy-rules.md)): the
  engine records every rule as manual review with its inputs, threshold and an indicative
  comparison; only a person records pass, fail or conditional.
- Report sections are tracked by what they show (an inputs hash and revision); the files
  themselves are generated on demand from stored records.
