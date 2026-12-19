"""How well the facts of a run are cited, and whether each cited region really prints the value.

    python -m app.devtools.citation_coverage [--run <run id>]      # reads AURIS_DATABASE_URL

For every canonical fact of the run it checks, with the same re-verification the review screen
uses, that the evidence exists, belongs to a document of the run, has a page and a region, and
that the cited region prints the value. The last check is strict. It cannot read a bracketed
negative, a dash for nil, or a number written as a word, so a miss is sorted by its likely
reason; "needs a look" is the only group that may be a wrong citation. The report holds counts
and field keys, never values.
"""

from __future__ import annotations

import argparse
import re
import sys
import uuid
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Evidence, ExtractedField, FieldRole, Run
from app.review.facts import verify_fact

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen",
]  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
_WORDS = {**{word: n for n, word in enumerate(_ONES)}, **_TENS}

BRACKET = "negative number (in brackets or with a minus)"
NIL = "nil shown as a dash or in words"
WORDS = "number written as a word"
NEEDS_LOOK = "needs a look"


def classify_missing(
    value_decimal: Decimal | None, printed: str | None, value_text: str | None, region: str
) -> str:
    """Why a strict 'the region prints this value' check can miss a correct citation."""
    text = region.replace(",", "")
    low = text.lower()
    if value_decimal is not None and printed is not None:
        number = Decimal(printed)
        digits = format(abs(number).normalize(), "f")
        if number < 0 and re.search(r"[\(\-–−]\s*" + re.escape(digits) + r"\b", text):
            return BRACKET
        if number < 0:
            plain = format(abs(number), "f").rstrip("0").rstrip(".")
            if re.search(r"\(\s*" + re.escape(plain) + r"0*\s*\)", text):
                return BRACKET
        if number == 0 and (
            re.search(r"(?:^|\s)[-–—](?:\s|$)", text)
            or re.search(r"\b(nil|not applicable|will not receive|no fresh)\b", low)
        ):
            return NIL
        if number == number.to_integral_value():
            word = next((w for w, n in _WORDS.items() if n == int(number)), None)
            if word and re.search(rf"\b{word}\b", low):
                return WORDS
    return NEEDS_LOOK


def measure(db: Session, run: Run) -> dict[str, Any]:
    run_documents = {str(d) for d in run.document_ids or []}
    rows = [
        r
        for r in db.scalars(select(ExtractedField).where(ExtractedField.run_id == run.id))
        if r.role == FieldRole.CANONICAL
    ]
    cited = in_run = located = checked = printed_ok = 0
    uncited: Counter[str] = Counter()
    reasons: defaultdict[str, list[str]] = defaultdict(list)
    for row in rows:
        evidence = db.get(Evidence, row.evidence_id) if row.evidence_id else None
        if evidence is None:
            uncited[row.field_key] += 1
            continue
        cited += 1
        in_run += str(evidence.document_id) in run_documents
        located += bool(evidence.page_number and evidence.bbox)
        checks = {c["check"]: c["ok"] for c in verify_fact(db, run, row).checks}
        if "value_in_evidence" not in checks:
            continue
        checked += 1
        if checks["value_in_evidence"]:
            printed_ok += 1
        else:
            why = classify_missing(
                row.value_decimal, row.original_value_exact, row.value_text, evidence.text or ""
            )
            reasons[why].append(row.field_key)
    return {
        "facts": len(rows),
        "cited": cited,
        "evidence_in_run_document": in_run,
        "evidence_has_page_and_region": located,
        "value_checks": checked,
        "value_printed_in_region": printed_ok,
        "misses_by_reason": {why: sorted(keys) for why, keys in reasons.items()},
        "uncited_fields": dict(uncited),
    }


def format_report(report: dict[str, Any]) -> str:
    n = report["facts"]
    misses = report["misses_by_reason"]
    lines = [
        f"canonical facts: {n}",
        f"  cited (evidence exists):          {report['cited']}/{n}",
        f"  evidence in a document of the run: "
        f"{report['evidence_in_run_document']}/{report['cited']}",
        "  evidence has page and region:      "
        f"{report['evidence_has_page_and_region']}/{report['cited']}",
        f"  cited region prints the value:     {report['value_printed_in_region']}/"
        f"{report['value_checks']} (strict check)",
    ]
    for why, keys in sorted(misses.items()):
        lines.append(f"    miss, {why}: {len(keys)}")
    if report["uncited_fields"]:
        lines.append(f"  UNCITED: {report['uncited_fields']}")
    looks = misses.get(NEEDS_LOOK, [])
    if looks:
        lines.append(f"  needs a look (field keys): {', '.join(looks)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="run id (default: the most recent run)")
    args = parser.parse_args(argv)
    with Session(create_engine(get_settings().database_url)) as db:
        run = (
            db.get(Run, uuid.UUID(args.run))
            if args.run
            else db.scalars(select(Run).order_by(Run.created_at.desc())).first()
        )
        if run is None:
            sys.exit("no run found")
        print(format_report(measure(db, run)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
