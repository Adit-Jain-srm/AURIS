# Policy rules R01–R07 (definitions and what is still unresolved)

**Status: evaluated conservatively.** No rule here has been confirmed against the approved
Investment Policy, and **an unresolved rule must never pass**: until a definition below is
confirmed by an authorised person, the rule's outcome can only be *Manual Review*. The workflow
(`backend/app/review/policy.py`) therefore records every rule as `manual_review`, with its inputs,
threshold, the open definitions and an *indicative* comparison, and opens a critical
`policy_uncertain` exception that interrupts the run. A reviewer records pass, fail or
conditional (or defers the rule, which stays pending); a change to the rule's inputs makes that
determination stale. See [review-orchestration.md](../review-orchestration.md).

When built, every rule returns **Pass / Fail / Conditional / Manual Review** with the actual
value, the policy clause, the threshold, the supporting evidence IDs and an explanation (the
`policy_tests` table already has these columns). Thresholds are read from the policy document
by the `policy` worker as `policy.*` facts. Those facts are always `needs_review`, so they are
candidates for the rule, not the rule itself.

| Rule | Criterion (sprint plan) | Inputs: policy side | Inputs: issue side | Unresolved (flagged) |
|---|---|---|---|---|
| R01 | Credit rating of at least BBB− with a stable outlook | `policy.mainboard.rating_min`, `policy.mainboard.rating_outlook` | `rating.long_term`, `rating.outlook`, `rating.agency`, `rating.date` | How ratings from different agencies map onto one scale (e.g. `CARE A+`, `[ICRA]A`). Whether a rating with a *Positive* or *Developing* outlook satisfies "stable". How old a rating may be. |
| R02 | Post-issue market capitalisation of ₹2,000 crore | `policy.mainboard.post_issue_mcap_min` | post-issue shares (`capital.post_offer_shares`) × issue price (`issue.price_band_low` / `issue.price_band_high`) (a Sprint 1 metric) | **Operator: `>` or `>=`** (confirm from the approved policy). Which price: the upper band, the lower band, or the final issue price. |
| R03 | Profitability for the preceding three years | `policy.mainboard.profit_years`, `policy.mainboard.profit_years_tech` | restated profit (`fin.pat` and the other `fin.*` flow facts, by FY) | **Definition of profit:** PAT or PBT, consolidated or standalone, restated, and whether a stub period counts. Whether the issuer falls under the separate *tech-led* rule (`profit_years_tech`). |
| R04 | Post-issue free float of at least 10% | `policy.mainboard.free_float_min_pct` | share ledger (Sprint 1): post-issue public holding ÷ post-issue shares | **Definition of free float:** which holders count as public, whether anchor and lock-in shares are excluded, and the denominator (fully diluted or not). |
| R05 | Bank holding below 1% | `policy.mainboard.bank_holding_max_pct` | the bank's proposed allotment and existing holding, ÷ post-issue shares | **Denominator and scope:** post-issue shares or the offer size, whether group entities' holdings are added, and whether the test is on application or on allotment. |
| R06 | ₹50 crore industry / group allotment concentration | `policy.mainboard.concentration_max` | `exposure.*` facts (CME deck) and the proposed allotment | **Scope and entity mapping:** which industry classification, which group (no approved issuer-to-group mapping exists), and whether existing exposure is included. |
| R07 | 5% stop-loss from the acquisition price | `policy.stop_loss.pct`, `policy.stop_loss.basis` | the acquisition (allotment) price, then the market price | **Stage of application** per the approved policy. Before acquisition there is no acquisition price: the rule is *not applicable* then, and a price must **never be invented**. |

## Other open definitions that affect the rules

- **Mainboard or SME.** The policy has separate SME thresholds (`policy.sme.*`). Which set
  applies to the issue must be confirmed, not inferred.
- **Limits as a share of net worth** (`policy.mainboard.limit_total_pct_networth`,
  `limit_single_pct_networth`, `exposure.limit_*_pct_networth`): net worth is not extracted
  (no source in the pack states it; see the known gaps in the top-level README). Without it,
  these limits cannot be computed and stay *Manual Review*.
- **Regulatory caps** (`policy.regulatory.*`): their base, paid-up capital and reserves, is
  not a catalogued field yet.
- **Rule versions.** Each evaluation must pin the rule version and the policy document hash it
  came from (`policy_tests.rule_version`).

Every definition above needs a decision by an authorised person against the approved Investment
Policy. Record it in this file, with the clause reference, before the rule is built.
