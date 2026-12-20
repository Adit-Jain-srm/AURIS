# Policy registry

The registry describes policy definitions and whether they are eligible to be evaluated. It does
not evaluate an investment, write `PolicyTest` rows, or provide an approval interface.

## JSON structure

- A bundle has `schema_version` (`auris.policy-registry/1`), an optional `policy_document`
  (`document_id`, `version`, lowercase `sha256`), and a nonempty `rules` array. Approved
  definitions require the document record.
- A rule has `rule_id`, `rule_version`, name, description, an allowlisted `evaluator`,
  status (`draft`, `approved`, `retired`), and optional `unresolved` notes. An approved rule
  needs empty unresolved notes, matching typed `settings`, `scope`, `requirement`, `clause`,
  and `approval`. `clause` carries its reference and one or more evidence locators/IDs.
- The settings discriminator must match the evaluator. Comparisons use typed operator names
  (`gt`, `gte`, `lt`, `lte`, as supported by the setting); no expressions, imports or callbacks
  come from JSON. Numeric financial thresholds are quoted fixed-point Decimal strings,
  not JSON floats or integers. Counts are integers and rating grades are text. Where relevant,
  specify the unit and precision basis: `as_reported`, `unrounded`, or `round_half_up`
  with `decimal_places`. References to domain definitions are identifiers, not executable code.
- `scope` explicitly selects a segment and lifecycle stage (or `any`) and a date interval
  `[effective_from, effective_until)`, using ISO calendar dates; omitted end is open-ended.
  `requirement` is `mandatory` or `optional`, distinct from whether a rule applies to a run.

## Versions, trust and eligibility

Version the JSON schema, policy document and each stable rule ID independently. Changing rule
semantics requires a new rule version; keep approved historical bundles unchanged. Bundle
SHA-256 hashes canonical JSON (sorted object keys, compact separators, ASCII escapes; array
order is retained). This makes layout and object-key order immaterial and binds the entire
bundle, including every rule and claimed approval. The document SHA-256 identifies the source
policy, not the registry. A loaded set rejects duplicate rule IDs within a bundle, duplicate
`(rule_id, rule_version)` pairs across bundles, and overlapping approved scopes per rule ID.
Keep the historical versions available when validating a new bundle; without them, a loader
cannot detect reuse of a version that has been removed from its input.

The JSON approval claim records approver ID, approval reference and an offset-aware timestamp.
It is not trust. The caller must supply an independently trusted attestation matching the
policy document identity/version/hash, exact bundle hash, rule ID/version and approval claim.
There is no production trust provider or approval workflow in the registry. Tests inject
attestations for synthetic rules only. No attestation is loaded from the draft bundle.

Selection uses an explicit as-of date and known scope. A rule needs trusted approval dated no
later than the as-of date (UTC calendar date), a matching scope and an active effective interval.
Draft, retired or untrusted definitions cannot be eligible. A missing selector can make a
selection incomplete, or ambiguous if multiple versions might apply. A known scope mismatch
is not applicable, and an expired or future interval is out of effective date. None of these
states is a PASS or FAIL. When evaluation is added, unresolved/unapproved definitions need
manual review; a reviewer decision must not mutate the original machine result.

## Shipped drafts and future limits

See [the R01–R07 draft bundle](../../backend/policy_registry/drafts.json) and
[open policy definitions](policy-rules.md). None has authority to specify an operative
threshold, operator or scope. Extracted policy clauses are supporting evidence only.

Future issuer, annual, industry, group or aggregate limits can use `exposure_limit` settings
with a new stable rule ID, a versioned exposure definition, a scoped money or percentage
threshold, and an explicitly identified base for a percentage limit. This does not define the
exposure numerator, cap, annual window or approved data sources; those require policy input.
The [appraisal workflow](../../backend/app/review/policy.py) records the seven open rules as manual review. The [typed evaluator](../../backend/app/policy/evaluation.py) handles separately supplied definitions. Neither the draft bundle nor a human determination changes the rule registry.
