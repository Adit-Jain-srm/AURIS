# Measuring time saved on the first draft

The organiser's target is **at least 60% less time** to a first draft. This page says how we
measure it so the number is fair, what is already measured, and what only a person can supply.

## What "first draft" means here

The same deliverables, to the same standard, on the same packet:

- the IPO Working workbook and the IC Note for the Tonbo packet, using the approved sample layouts;
- every value filled from the documents and cited to a page, or marked not available;
- calculations done, exceptions dealt with, policy rows filled or marked for review;
- stop when a second person would accept it as a first draft. Not when the software finishes.

## Assisted time: four parts

`python -m app.devtools.timing --run <run id>` reads the app's own timestamps and times the
downloads:

| Part | Where it comes from |
|---|---|
| Intake | first document registered to run start |
| Processing | run start to the review gate |
| Review | a person's active time: gaps between review actions, each capped at 10 minutes. **A stopwatch figure is better** and replaces the estimate (`--review-minutes`) |
| Drafts | time the server takes for each of the five downloads |

The review part must include the verification and correction a person really does: reading the
exceptions, checking cited pages, entering decisions with reasons, and approving. If the
reviewer re-checks cited pages by hand, that time counts.

### Measured on 18 Dec 2026, real Tonbo packet (9 documents, 604 pages, local, SQLite)

| Part | Time |
|---|---:|
| Intake | 2.42 min |
| Processing | 0.24 min |
| Drafts (all five downloads, about 1.6 s) | 0.03 min |
| **Machine total** | **2.69 min** |
| Review (a person) | **not yet measured** |

Intake is dominated by reading the 554-page RHP and OCR of the scanned ads. The uploads ran one
after another because SQLite allows one writer; PostgreSQL (the Docker setup) does not need that.

## Manual baseline: only a person can supply it

Nobody should guess it. Two acceptable ways, and the report says which was used:

1. **Measured (preferred).** An analyst does the same first draft by hand, on the same packet
   and templates, with a stopwatch. Record the start, every pause and the stop. Do not leave out
   reading time, looking things up, or fixing mistakes.
2. **Estimated.** If a full manual run is not practical, time a representative sample by hand
   (for example 20 fields including 3 calculations, each cited to a page), scale it to the full
   field count, and say so. The report then labels the saving an estimate.

## Fairness rules

- Same packet, same templates, same standard of citation for both sides.
- Both include checking. The assisted side includes human review and approval; the manual side
  includes the analyst's own double-check.
- Count waiting time that a person has to sit through; do not count time they are free to do
  other work.
- Report both numbers and how each was obtained, and the percentage with its sign: a slower
  result is reported as negative, not hidden.
- One packet and one reviewer is one data point. Say so.

## Recording a session

1. Start the stopwatch when the reviewer opens the run; stop it at approval.
2. Run the report with the figures:

```
python -m app.devtools.timing --run <run id> \
    --review-minutes <stopwatch minutes> \
    --manual-minutes <baseline minutes> --baseline-kind measured \
    --baseline-source "analyst, stopwatch, same packet and templates" \
    --out time-report.json
```

3. Paste the printed table and the percentage into the scorecard's productivity row, with the
   date, who timed it, and whether the baseline was measured or estimated.

## Honest limits

The event-based review estimate undercounts reading that happens between actions and overcounts
short breaks inside the 10-minute cap; use the stopwatch figure for the claim. A saving
computed from an estimated baseline is not a measured result and must not be presented as one.
