# Synthetic test fixtures

> **SYNTHETIC. NOT TONBO DATA. FOR SOFTWARE TESTING ONLY.**

These files are made up by `backend/app/devtools/synthetic.py` so the software can be
developed and tested without the confidential Tonbo packet. Every page carries a
"SYNTHETIC" banner. Never present anything derived from them as a Tonbo result.

| File | What it exercises |
|---|---|
| `documents/synthetic_rhp.pdf` | 8-page fake prospectus: bookmarks (table of contents), printed page labels (i, ii, 1-6), text pages with a financial table, and one **image-only scanned page** (page 8) |
| `documents/synthetic_price_band_ad.pdf` | A scanned newspaper-style advertisement (image only) with a **black redaction box** over part of the address line |
| `labels/gold_fields.json` | The correct answers for the fields in those files (19 values with page numbers), for measuring extraction accuracy later |

The gold labels are kept apart from the PDFs on purpose: extraction code must never read
them, or accuracy numbers would be meaningless.

Regenerate (output is byte-for-byte identical each time):

```bash
cd backend && .venv/bin/python -m app.devtools.synthetic ../fixtures/synthetic
```

The real packet goes in `data/` or `fixtures/real/`. Both are git-ignored, so confidential
documents cannot be committed by accident.
