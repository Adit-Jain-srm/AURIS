# IPO appraisal demo questions

Start with a concrete check. Ask the audience to compare the recorded ₹150 anchor price
with the cited allocation letter. Select its ₹105 reading, explain the correction, then
open Calculations. The blocked total becomes ₹3.15 crore for 300,000 shares. In the audit
ZIP, open `review-events.json` to show who made the correction and why.

## Why are you using a fictional issuer?

The public walkthrough uses seven synthetic documents so anyone can inspect the sources
without exposing confidential deal files. The price discrepancy was deliberately introduced
for the exercise. It demonstrates correction and recalculation, and tells us nothing about
how often extraction fails on new deals.

## Is this a prerecorded result?

The two cases start from prepared runs. Your changes go through the review API.
The workbook, note and audit downloaded from the workbench use your session’s current
state. Landing-page downloads are fixed examples. Upload and extraction require the private
analyst workspace.

## Does the reviewer receive the submission I just made?

The two guest roles are separate, so a judge can try either one first. To demonstrate a
real handoff, use two staff accounts on the private backend. Have the analyst submit,
then show the reviewer’s dashboard updating in a second browser profile. Reject with a
reason, revise and resubmit. The previous decision stays in the history. Guest sessions
can never release a package.

## Has this worked with real documents?

The [evaluation scorecard](evaluation-scorecard.md#extraction) records a manual check of
114 key facts on one nine-document development packet. The extractors were tuned on that
packet. That result does not establish accuracy on a new issuer. A credible next check is
to freeze the rules and score a previously unseen packet against independently reviewed
answers. Do not display private source files during a public demo.

## Can the software approve an investment or claim time savings?

Policy definitions still require owner confirmation. A person records each decision and
its reason. Reviewer approval covers a specific appraisal version. It does not authorise
an investment. The productivity target still needs a timed comparison with manual review.
