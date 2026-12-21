# Walk through the IPO appraisal

[Open the workbench](https://auris-red.vercel.app/dashboard) · [Watch the pitch](https://auris-red.vercel.app/pitch) · [Open the slide deck](AURIS-pitch-deck.pptx)

## Analyst exercise

1. Choose **Enter as analyst**. In **Review & sign-off**, open the anchor allocation price conflict. Compare ₹150 with the [allocation letter](../fixtures/synthetic/packet/documents/anchor_allocation.pdf). Select **Correct**, choose the ₹105 reading on page 1 and save your reason.
2. Open **Compare**. The blocked total becomes ₹3.15 crore for 300,000 shares. Under **Calculations**, move the trial price to ₹102. The P/E changes to 20.40×. Refresh to see the price return to ₹105.
3. Return to **Review & sign-off**. Check the rating evidence and record a decision on R01. Once **Submit as maker** becomes available, enter the sign-off rationale and submit.
4. Open **Reports**. Save the IPO Working spreadsheet, IC note (DOCX or PDF), exceptions and compliance workbook and audit ZIP. In `review-events.json`, inspect who changed the price and why.

## Reviewer exercise

1. Save any downloads before selecting **End session & switch role**. Choose **Enter as reviewer**. This opens a prepared submission from another sample analyst.
2. Inspect the note, price correction and policy conditions. Give a reason, then choose **Approve as checker** or **Reject**. Refresh and find your decision in the history.
3. To try the other outcome, start a fresh exercise. A guest cannot release a package.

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
an investment. The [timing estimate](time-measurement.md) scales a sample of manual work. A full paired timing study is still needed.
