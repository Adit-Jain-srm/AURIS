# Evaluation scorecard

The local evaluation used nine authorised documents from one issuer, including a 554-page prospectus. The readers were tuned on these 604 pages. The figures below describe that development case and the separate [synthetic rehearsal](mvp-readiness.md). Accuracy on an unseen issuer remains unmeasured.

## Summary against the organiser’s criteria

| Criterion | Weight | Target | Evidence |
| --- | ---: | --- | --- |
| Extraction | 20% | At least 95% of mandatory fields | 54/54 required catalogue fields found. All 57 mandatory answer-key values matched. |
| Numerical accuracy | 20% | Formula-driven calculations | 17/19 metrics computed on the development case. All 16 synthetic workbook checks matched Python. |
| Traceability | 15% | Every material fact cited | 590/590 canonical facts linked to an input document, page and region. 562 passed a strict text check. |
| Policy | 15% | Evaluate all applicable rules | 7/7 evaluated. All seven required a human determination. |
| Output completeness | 10% | At least 90% of eligible IC sections populated | 18/18 had cited content, 12 had no gaps, 183/233 individual values filled. |
| Productivity | 10% | At least 60% less time | 2.69 minutes of processing. The [70% saving estimate](time-measurement.md) uses a sampled manual baseline. |
| Usability and audit | 10% | Correct, approve, regenerate and inspect history | [Interactive guest exercises](demo-questions.md) show both roles. [Private staff review](workbench-access.md) supports a shared case. |

## Extraction

On 18 December 2026 one reviewer checked all 114 key values against 109 page crops and five slide readings. The key covers a subset of the 590 canonical facts. The same material informed the extraction rules, so this is a development check.

- 87 matched on inspection. Of the 26 initially questioned, 23 involved millions converted to crore, two involved rupees converted to crore and one involved a parenthesised loss. All agreed after checking the printed signs and units.
- The remaining item was a nil fresh issue. The source confirmed that the issuer received no proceeds.
- **114/114** matched the expected value and page. **57** mandatory values represent **51** distinct required fields, three of which were checked across three years. The separate **54/54** measure asks whether each required catalogue field was present.

The synthetic packet has its own 78 labelled answers. Those fixtures were written alongside the readers and test reproducibility.

## Numerical accuracy

The [19 formulas](financial-calculation-engine/formula-catalogue.md) use exact decimal inputs. Every stored result includes formula identity, revision and input lineage. Missing or incompatible inputs produce a blocked result.

On the development packet, free float lacked a final eligible share count. Proposed bank holding lacked the existing position and proposed allotment. The other 17 metrics computed.

On the synthetic packet, 16 metrics computed. On 19 December the independent LibreOffice check reproduced all 16 formula results at the reported precision. The [CI workflow](../.github/workflows/ci.yml) repeats that check. It uses synthetic inputs only.

## Traceability

The [citation checker](../backend/app/devtools/citation_coverage.py) examined every canonical fact on 19 December.

| Check | Result |
| --- | ---: |
| Evidence exists and belongs to a document in the run | 590/590 |
| Page and region present | 590/590 |
| PDF page image retrieved | 585/585 |
| Remaining references to slide text | 5 |
| Strict match between printed region and stored value | 562/590 |

The 28 strict mismatches involved 15 parenthesised negatives, nine nil values expressed in words or as dashes, three numbers written as words and one exchange name written in full. Patterns accounted for 16 of these cases. A reviewer inspected the other 12. No wrong citation was identified in that follow-up. The team has not independently reviewed all 590 by hand.

## Policy compliance

Every rule from R01 to R07 has a recorded outcome. The current workflow assigns manual review while [operators, denominators and scope](contracts/policy-rules.md) await owner confirmation. The engine issued zero automatic passes. An analyst’s determination stays separate from the machine result and becomes stale when its inputs change.

## Output completeness and review

The local rerun on 20 December reproduced 590 canonical facts and 54/54 required fields. The workflow stopped at seven blocking or critical items, with 20 facts flagged for closer inspection.

The [section checker](../backend/app/devtools/ic_completeness.py) excludes the recommendation and three sign-off sections reserved for people. All 18 remaining sections had cited content. Six still had gaps. The note included six competitive strengths and four strategies from the prospectus headings. The 183 filled values represent 78.5% of 233 slots. See [template verification](template-verification.md) for the separate layout comparison.

## Reproduce

Follow the [synthetic runbook](mvp-readiness.md) for a public reproduction. An authorised evaluator with a private run in the configured database can run the following from `backend/`.

```bash
python -m app.devtools.citation_coverage --run "$RUN_ID"
```

Use the [CI history](https://github.com/Adit-Jain-srm/AURIS/actions/workflows/ci.yml) for current test results. Keep the original documents, key and private reports outside the public repository.
