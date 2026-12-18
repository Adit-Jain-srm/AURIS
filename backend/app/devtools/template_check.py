"""Check generated reports against the approved sample templates.

    python -m app.devtools.template_check \\
        --sample-xlsx "private/uc2/04 Expected Output/<sample>.xlsx" \\
        --sample-docx "private/uc2/04 Expected Output/<sample>.docx" \\
        --xlsx AURIS_IPO_Working_....xlsx --docx AURIS_IC_Note_....docx

Two checks, both on labels only (no values are compared or printed):

1. Spec against sample: every sheet name, row label, column header and heading recorded in
   app/exports/templates.py exists in the sample. This is what makes the mapping "verified".
2. Output against spec: every one of those labels appears in the generated files, in the
   sample's order for the IC Note headings.

The samples are confidential and stay in /private/. Exit status 1 when anything is missing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from openpyxl import load_workbook

from app.exports import templates as tpl


def norm(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().rstrip(":").strip().casefold()


def _matches(wanted: str, text: str) -> bool:
    """Allow known units and variable headings, never a generic prefix match."""
    if text == wanted:
        return True
    if wanted == "eps annualized for":
        return text.startswith(wanted + " ")
    if wanted == "approved by":
        return text.startswith(wanted + " _")
    if wanted == "market cap":
        return text.startswith(wanted + " (post issue market cap")
    if wanted == "free float of equity shares":
        return text == wanted + " (% of post issue)"
    return text in {
        wanted + " (" + unit + ")"
        for unit in ("in crs", "in rs crores", "upper band", "%", "% p.a.", "days")
    }


def workbook_texts(path: Path) -> dict[str, list[str]]:
    wb = load_workbook(path)
    return {
        norm(ws.title): [
            norm(c.value)
            for row in ws.iter_rows()
            for c in row
            if isinstance(c.value, str) and not c.value.startswith("=")
        ]
        for ws in wb.worksheets
    }


def document_texts(path: Path) -> tuple[list[str], set[str], str]:
    doc = DocxDocument(str(path))
    paragraphs = [norm(p.text) for p in doc.paragraphs if p.text.strip()]
    cells = {norm(c.text) for t in doc.tables for r in t.rows for c in r.cells}
    header = norm(doc.sections[0].header.paragraphs[0].text) if doc.sections else ""
    return paragraphs, cells, header


def _missing(labels: Iterable[str], texts: Iterable[str]) -> list[str]:
    pool = list(texts)
    return [label for label in labels if not any(_matches(norm(label), t) for t in pool)]


def _in_order(labels: Iterable[str], paragraphs: list[str]) -> list[str]:
    """Labels found out of order (each must come after the previous one found)."""
    position, late = -1, []
    for label in labels:
        wanted = norm(label)
        hits = [i for i, p in enumerate(paragraphs) if _matches(wanted, p)]
        after = [i for i in hits if i > position]
        if hits and not after:
            late.append(label)
        elif after:
            position = after[0]
    return late


def check(
    sample_xlsx: Path, sample_docx: Path, xlsx: Path | None, docx: Path | None
) -> dict[str, Any]:
    note_tables = (
        tpl.MEMO_ROWS + tpl.EXECUTIVE_ROWS + tpl.PROPOSAL_ROWS + tpl.REGULATORY_COLUMNS
        + tpl.SIGNATURE_COLUMNS + tpl.DIRECTOR_COLUMNS + tpl.PEER_COLUMNS
        + tpl.LIMIT_COLUMNS + tuple(label for label, _ in tpl.KEY_FINANCIALS)
    )  # fmt: skip
    summary_labels = (
        tpl.SUMMARY_LABELS + tpl.SUMMARY_CATEGORIES + tpl.CATEGORY_COLUMNS + tpl.LIMIT_COLUMNS
        + tpl.POLICY_COLUMNS
    )  # fmt: skip
    report: dict[str, Any] = {"template_version": tpl.TEMPLATE_VERSION}

    sheets = workbook_texts(sample_xlsx)
    s_summary = sheets.get(norm(tpl.SUMMARY_SHEET), [])
    s_working = sheets.get(norm(tpl.WORKING_SHEET), [])
    paragraphs, cells, header = document_texts(sample_docx)
    report["spec_vs_sample"] = {
        "sheets_missing": [
            s for s in (tpl.SUMMARY_SHEET, tpl.WORKING_SHEET) if norm(s) not in sheets
        ],
        "summary_labels_missing": _missing(summary_labels, s_summary),
        "working_labels_missing": _missing(tpl.WORKING_LABELS, s_working),
        "summary_out_of_order": _in_order(tpl.SUMMARY_LABELS, s_summary),
        "working_out_of_order": _in_order(tpl.WORKING_LABELS, s_working),
        "note_header_matches": header == norm(tpl.NOTE_HEADER),
        "note_headings_missing": _missing(tpl.NOTE_HEADINGS, paragraphs),
        "note_headings_out_of_order": _in_order(tpl.NOTE_HEADINGS, paragraphs),
        "note_table_labels_missing": _missing(note_tables, cells),
        "labels_checked": len(summary_labels) + len(tpl.WORKING_LABELS) + len(tpl.NOTE_HEADINGS)
        + len(note_tables),
    }  # fmt: skip

    if xlsx is not None:
        out = workbook_texts(xlsx)
        summary = out.get(norm(tpl.SUMMARY_SHEET), [])
        working = out.get(norm(tpl.WORKING_SHEET), [])
        report["workbook_vs_spec"] = {
            "sheets_missing": [s for s in tpl.SHEETS if norm(s) not in out],
            "sheets_out_of_order": _in_order(tpl.SHEETS, list(out)),
            "summary_labels_missing": _missing(summary_labels, summary),
            "working_labels_missing": _missing(tpl.WORKING_LABELS, working),
            "summary_out_of_order": _in_order(tpl.SUMMARY_LABELS, summary),
            "working_out_of_order": _in_order(tpl.WORKING_LABELS, working),
        }
    if docx is not None:
        o_paragraphs, o_cells, o_header = document_texts(docx)
        report["note_vs_spec"] = {
            "note_header_matches": o_header == norm(tpl.NOTE_HEADER),
            "headings_missing": _missing(tpl.NOTE_HEADINGS, o_paragraphs),
            "headings_out_of_order": _in_order(tpl.NOTE_HEADINGS, o_paragraphs),
            "table_labels_missing": _missing(note_tables, o_cells),
            "additions": sorted(tpl.ADDITIONS),
        }
    report["ok"] = not any(
        value
        for section in report.values()
        if isinstance(section, dict)
        for key, value in section.items()
        if key.endswith(("missing", "out_of_order")) and value
    ) and all(
        section.get("note_header_matches", True)
        for section in report.values()
        if isinstance(section, dict)
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample-xlsx", type=Path, required=True)
    parser.add_argument("--sample-docx", type=Path, required=True)
    parser.add_argument("--xlsx", type=Path, help="a generated IPO Working workbook")
    parser.add_argument("--docx", type=Path, help="a generated IC Note")
    args = parser.parse_args(argv)
    report = check(args.sample_xlsx, args.sample_docx, args.xlsx, args.docx)
    json.dump(report, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
