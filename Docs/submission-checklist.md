# Submission checklist

Deadline: **20 Dec 2026, 12:00 IST**. Tick each box in order; stop at the first one that fails.

## 1. Privacy (the organiser's rules)
- [ ] No real Tonbo file, page image or screenshot is committed (`git ls-files | grep -i -E "pdf|pptx|xlsx"` shows only synthetic samples).
- [ ] The public site shows only the synthetic "Example Optics" case.
- [ ] No real Tonbo data was sent to an online AI service.
- [ ] The video of real data goes only to the organiser, never public.
- [ ] No passwords in git, chat or tickets (`AURIS-LOCAL-LOGIN.txt` stays outside the repo).

## 2. Ship the code
- [ ] Open the pull request: https://github.com/Adit-Jain-srm/AURIS/compare/main...feature/frontend-polish?expand=1
- [ ] CI is green, then merge.
- [ ] Wait 1–2 minutes for Vercel, then open https://auris-red.vercel.app in a private window.
- [ ] Start the guest demo and open the run page: it loads in a few seconds, not "Loading run…" for long.
- [ ] Download the IC Note from the demo run and open it.

## 3. Real-packet run (for the video)
- [ ] Rebuild the Docker image so Strengths and Strategies are included, then start a fresh database if you want to show upload.
- [ ] Upload the nine documents, start a run, wait for it to finish (about 3 minutes).
- [ ] IC Note shows 6 competitive strengths and 4 business strategies with page numbers.

## 4. Stopwatch test (Productivity, 10%)
- [ ] Time the reviewer's work on the run; fill in `STOPWATCH-WORKSHEET.md`.
- [ ] Time a manual baseline for the same task.
- [ ] Tell Claude the two numbers so the scorecard can be updated.

## 5. Demo video (show all seven)
- [ ] Ingest the documents
- [ ] IPO working and IC Note draft
- [ ] One table validation
- [ ] One valuation calculation
- [ ] One policy-limit check
- [ ] One source conflict
- [ ] One reviewer override (maker, then checker)
- [ ] Say it out loud: facts, calculations and judgement are kept separate. AI extracts, code calculates, humans approve.

## 6. Final
- [ ] README and `Docs/evaluation-scorecard.md` match what you showed.
- [ ] Tag the release: `git tag v0.1.0 && git push origin v0.1.0`
- [ ] Fill the submission form: live URL, repository link, video link.
- [ ] Open the submitted links once from a different device or private window.

## Minimum if time is short
Privacy check, merge, video, submit.
