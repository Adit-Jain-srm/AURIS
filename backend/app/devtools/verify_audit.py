"""Check a downloaded audit package without the database.

    python -m app.devtools.verify_audit AURIS_Audit_DRAFT_xxxx.zip

Recomputes the hash chain of the review events in the package and compares its head with the
head the package recorded when it was made. Exit status 0 means intact, 1 means it is not.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from app.audit_chain import verify_records


def check(path: Path) -> dict[str, Any]:
    with ZipFile(path) as archive:
        events = json.loads(archive.read("review-events.json"))
        manifest = json.loads(archive.read("manifest.json"))
    report = verify_records(events).as_dict()
    recorded = (manifest.get("audit_chain") or {}).get("head")
    if recorded is not None and recorded != report["head"]:
        report["valid"] = False
        report["problems"].append("the chain's head differs from the head this package recorded")
    report["recorded_head"] = recorded
    return report


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m app.devtools.verify_audit <audit.zip>", file=sys.stderr)
        return 2
    report = check(Path(args[0]))
    state = "INTACT" if report["valid"] else "BROKEN"
    print(
        f"{state}: {report['chained']} chained event(s), {report['unchained']} older unchained, "
        f"head {report['head'] or '-'}"
    )
    for problem in report["problems"]:
        print(f"  - {problem}")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
