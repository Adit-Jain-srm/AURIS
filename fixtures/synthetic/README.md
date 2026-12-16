# Synthetic test fixtures

> **SYNTHETIC. NOT TONBO DATA. FOR SOFTWARE TESTING ONLY.**

These files are made up by `backend/app/devtools/synthetic.py` so the software can be
developed and tested without the confidential Tonbo packet. Every page carries a
"SYNTHETIC" banner. Never present anything derived from them as a Tonbo result.

| File | What it exercises |
|---|---|
| `documents/synthetic_rhp.pdf` | 8-page fake prospectus: bookmarks (table of contents), printed page labels (i, ii, 1-6), text pages with a financial table, and one **image-only scanned page** (page 8) |
| `documents/synthetic_price_band_ad.pdf` | A scanned newspaper-style advertisement (image only) with a **black redaction box** over part of the address line |
| `labels/gold_fields.json` | The correct answers for the ingestion fields in those two files (19 values with page numbers) |

The gold labels are kept apart from the PDFs on purpose: extraction code must never read
them, or accuracy numbers would be meaningless.

Regenerate (output is byte-for-byte identical each time):

```bash
cd backend && .venv/bin/python -m app.devtools.synthetic ../fixtures/synthetic
```

## The full synthetic packet (`packet/`)

One made-up issuer, *Example Optics Limited*, with **every document type the extractors read**,
all telling one consistent story (prices, share counts, financial statements that add up).
Made by `backend/app/devtools/packet.py`; `tests/test_packet_e2e.py` checks that the committed
files are exactly what the generator makes.

| File | Type | What it exercises |
|---|---|---|
| `packet/documents/rhp.pdf` | RHP | 10 pages with bookmarks: cover, offer terms, capital structure, shareholding, restated summary statements (P&L, balance sheet, cash flow, consolidated basis printed), basis for offer price |
| `packet/documents/price_band_ad.pdf` | price-band ad | **scanned** newspaper strip (image only, needs OCR) with a **redaction box** |
| `packet/documents/nse_parameters.pdf` | market snapshot | NSE issue parameters (native text) |
| `packet/documents/anchor_allocation.pdf` | anchor letter | allocation table with three anchor investors |
| `packet/documents/rating_rationale.pdf` | rating rationale | agency, long-term rating / outlook, date, rated facilities |
| `packet/documents/investment_policy.pdf` | investment policy | **scanned** policy rules (read by OCR; policy facts stay *needs review* until an authorised person validates them) |
| `packet/documents/cme_exposure.pptx` | exposure deck | PowerPoint slides with capital-market exposure and limits |
| `packet/labels/gold_packet.json` | answer key | **78 facts (28 mandatory)** in canonical units, each with its document and page |

Running the whole packet through the app (`pytest tests/test_packet_e2e.py`, needs the
`ocr-lite` extra) extracts all 78 facts with every one cited on the expected page, and a second
test changes one source to check that a conflict and a superseded RHP version are raised, not
silently resolved. **The packet was written to match the extractors' layouts**, so this shows the
whole path works end to end. It is not an accuracy measure on documents the extractors have never
seen.

Regenerate:

```bash
cd backend && .venv/bin/python -m app.devtools.packet ../fixtures/synthetic/packet
```

The real packet goes in `data/` or `fixtures/real/`. Both are git-ignored, so confidential
documents cannot be committed by accident.
