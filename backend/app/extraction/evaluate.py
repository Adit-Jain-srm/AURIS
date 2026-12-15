"""Score extracted facts against a hand-checked answer key.

    python -m app.extraction.evaluate --gold ../data/gold/tonbo_dev.json --run <run-id>

The answer key is a separate file that extraction never reads, so it cannot leak into the
results. For each key fact the report says CORRECT, INCORRECT (a different value was
extracted) or MISSING (nothing was extracted), and whether the fact cites the page the key
expects. Totals are reported as correct/total with the denominators, never as a bare
percentage.

Answer key format (JSON):
    {"label": "...", "facts": [{"field": "fin.pat", "value": "50.88", "period": "FY2026",
                               "entity": null, "page": 94, "mandatory": true}, ...]}
Numeric values are in the catalogue's canonical unit (money in INR crore).
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.extraction.reconcile import _norm_text


@dataclass
class Result:
    field: str
    period: str | None
    entity: str | None
    expected: str
    actual: str | None
    outcome: str  # correct | incorrect | missing
    page_expected: int | None
    page_actual: int | None
    mandatory: bool

    @property
    def page_ok(self) -> bool | None:
        if self.page_expected is None or self.actual is None:
            return None
        return self.page_expected == self.page_actual


@dataclass
class Report:
    label: str
    results: list[Result] = field(default_factory=list)

    def counts(self, *, mandatory_only: bool = False) -> dict[str, int]:
        rows = [r for r in self.results if r.mandatory or not mandatory_only]
        return {
            "total": len(rows),
            "correct": sum(r.outcome == "correct" for r in rows),
            "incorrect": sum(r.outcome == "incorrect" for r in rows),
            "missing": sum(r.outcome == "missing" for r in rows),
        }

    def traceability(self) -> dict[str, int]:
        cited = [r for r in self.results if r.outcome != "missing"]
        checkable = [r for r in cited if r.page_ok is not None]
        return {
            "facts_found": len(cited),
            "with_expected_page": len(checkable),
            "cited_on_expected_page": sum(bool(r.page_ok) for r in checkable),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "all_facts": self.counts(),
            "mandatory_facts": self.counts(mandatory_only=True),
            "traceability": self.traceability(),
            "results": [r.__dict__ | {"page_ok": r.page_ok} for r in self.results],
        }


def _key(field_name: str, period: str | None, entity: str | None) -> tuple[str, str, str]:
    return (field_name, period or "", _norm_text(entity) if entity else "")


def _same(expected: str, row: dict[str, Any]) -> bool:
    if row.get("value_decimal") is not None:
        try:
            return Decimal(str(row["value_decimal"])).normalize() == Decimal(expected).normalize()
        except InvalidOperation:
            return False
    if row.get("value_date"):
        return str(row["value_date"]) == expected
    text = row.get("value_text")
    return text is not None and _norm_text(str(text)) == _norm_text(expected)


def _shown(row: dict[str, Any]) -> str:
    for name in ("value_decimal", "value_date", "value_text"):
        if row.get(name) is not None:
            return str(row[name])
    return ""


def score(gold: dict[str, Any], canonical_fields: list[dict[str, Any]]) -> Report:
    """Compare every key fact with the canonical facts a run produced."""
    index: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in canonical_fields:
        index[_key(row["field_key"], row.get("period"), row.get("entity"))].append(row)
    report = Report(gold.get("label", "answer key"))
    for item in gold["facts"]:
        rows = index.get(_key(item["field"], item.get("period"), item.get("entity")), [])
        expected = str(item["value"])
        match = next((r for r in rows if _same(expected, r)), None)
        chosen = match or (rows[0] if rows else None)
        outcome = "correct" if match else ("incorrect" if rows else "missing")
        report.results.append(
            Result(
                item["field"], item.get("period"), item.get("entity"), expected,
                _shown(chosen) if chosen else None, outcome, item.get("page"),
                chosen.get("page_number") if chosen else None, bool(item.get("mandatory", False)),
            )
        )  # fmt: skip
    return report


def format_report(report: Report) -> str:
    c, m, t = report.counts(), report.counts(mandatory_only=True), report.traceability()
    lines = [f"Extraction accuracy against: {report.label}", ""]
    lines.append(
        f"  all key facts      : {c['correct']}/{c['total']} correct, "
        f"{c['incorrect']} incorrect, {c['missing']} missing"
    )
    lines.append(
        f"  mandatory key facts: {m['correct']}/{m['total']} correct, "
        f"{m['incorrect']} incorrect, {m['missing']} missing"
    )
    lines.append(
        f"  cited on the expected page: {t['cited_on_expected_page']}/{t['with_expected_page']} "
        f"(of {t['facts_found']} facts found)"
    )
    bad = [r for r in report.results if r.outcome != "correct" or r.page_ok is False]
    if bad:
        lines += ["", "Needs attention:"]
        for r in bad:
            where = f" [{r.period}]" if r.period else ""
            who = f" ({r.entity})" if r.entity else ""
            note = (
                r.outcome.upper()
                if r.outcome != "correct"
                else f"right value, cited p.{r.page_actual} not p.{r.page_expected}"
            )
            lines.append(
                f"  {note:10} {r.field}{where}{who}: expected {r.expected}, got {r.actual}"
            )
    return "\n".join(lines)


def _fetch(api: str, path: str) -> Any:
    with urllib.request.urlopen(f"{api}{path}") as response:
        return json.load(response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--gold", required=True, type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--out", type=Path, help="write the full report as JSON")
    args = parser.parse_args(argv)
    gold = json.loads(args.gold.read_text())
    fields = _fetch(args.api, f"/api/runs/{args.run}/fields?role=canonical&limit=10000")
    report = score(gold, fields)
    print(format_report(report))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report.to_dict(), indent=2, default=str))
    counts = report.counts(mandatory_only=True)
    return 0 if counts["correct"] == counts["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
