# Time to a reviewed first draft

The [pitch deck](AURIS-pitch-deck.pptx) estimates **about 70% less time** on one packet with one reviewer. The manual baseline comes from a sample. The end-to-end saving is an estimate, and the organiser’s 60% target still needs a full paired comparison.

## Where the estimate comes from

| Component | Minutes | Evidence |
| --- | ---: | --- |
| Intake | 2.42 | Local run on 18 December 2026, nine files and 604 pages, SQLite |
| Processing to the review gate | 0.24 | Recorded run timestamps |
| Five draft downloads | 0.03 | Server time, about 1.6 seconds |
| **Measured processing total** | **2.69** | Excludes human review |
| Human review | 30 | One first-time reviewer including sign-off, reported on slide 10 |
| **Assisted total** | **32.69** | Processing plus reported review time |
| **Estimated manual baseline** | **109.5** | Time for 20 items scaled to 73, excluding IC note writing |

`(109.5 − 32.69) ÷ 109.5 × 100 = 70.1%`. Scaling assumes the sampled items represent the rest of the work. The two workflows also differ in writing effort. Use the estimate to plan a repeat study.

## Repeat the comparison

1. Use the same packet, templates and citation requirements for both approaches. Include preparation of the workbook and note, checks, corrections, policy review and independent sign-off.
2. Time a complete manual first draft. If only a sample can be timed, record the sample size and scaling rule and label the result estimated.
3. For the assisted run, start the review stopwatch when the reviewer opens the case and stop at approval. Include reading, decisions and unavoidable waiting. Without a stopwatch value the [timing tool](../backend/app/devtools/timing.py) estimates active time from event gaps capped at ten minutes, which can miss reading time.
4. Run the command below in `backend/` against the private database. Use the actual run ID and times. Keep the resulting JSON private.

```bash
python -m app.devtools.timing --run "$RUN_ID" \
  --review-minutes "$REVIEW_MINUTES" --manual-minutes "$MANUAL_MINUTES" \
  --baseline-kind measured --baseline-source "Full manual draft, same packet and templates" \
  --out var/time-report.json
```

Use `--baseline-kind estimated` for an extrapolated baseline. Report the date, number of reviewers, method and signed result in the [scorecard](evaluation-scorecard.md). Include slower runs.
