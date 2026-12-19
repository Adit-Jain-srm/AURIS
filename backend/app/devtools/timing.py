"""Time to a first draft, from the app's own records, against a manual baseline.

    python -m app.devtools.timing --run <run id> [--api http://localhost:8000] \\
        [--review-minutes 42] [--manual-minutes 480 --baseline-kind measured \\
         --baseline-source "analyst, timed with a stopwatch, same packet and templates"]

The assisted time has four parts. Three come from timestamps the app already keeps:

1. intake        first document registered  ->  run started
2. processing    run started                ->  run paused for review (or finished)
3. review        a person's active time: the gaps between review actions, each gap capped so a
                 coffee break is not counted as work (default cap 10 minutes). A stopwatch figure
                 given with --review-minutes replaces this estimate, and is the better number.
4. drafts        the time the server takes to produce each download, timed here.

The manual baseline cannot be guessed: it is a number a person timed (or estimated, and the report
says which). Nothing here invents either side. With no baseline the report shows the assisted
time only and does not compute a saving.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

EXPORTS = (
    "ipo-working.xlsx",
    "ic-note.docx",
    "ic-note.pdf",
    "exceptions-compliance.xlsx",
    "audit.zip",
)
TARGET_SAVING = 60.0  # the organiser's target: at least 60% of first-draft time saved


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60, 2)


def active_review_minutes(
    events: Sequence[datetime], *, start: datetime | None, idle_cap: timedelta
) -> float:
    """A person's active time: each gap before an action counts, up to `idle_cap`.

    The first gap runs from `start` (when the run paused for review) to the first action, so the
    time spent reading before the first decision is included, but a reviewer who comes back the
    next morning is counted for the cap, not for the night.
    """
    stamps = sorted(events)
    if not stamps:
        return 0.0
    previous = start if start is not None and start <= stamps[0] else stamps[0]
    total = timedelta()
    for stamp in stamps:
        total += min(max(stamp - previous, timedelta()), idle_cap)
        previous = stamp
    return minutes(total)


def build_report(
    *,
    documents: Sequence[dict[str, Any]],
    run: dict[str, Any],
    events: Sequence[dict[str, Any]],
    export_seconds: dict[str, float],
    idle_cap_minutes: float = 10.0,
    stopwatch_review_minutes: float | None = None,
    manual_minutes: float | None = None,
    baseline_kind: str = "estimated",
    baseline_source: str = "",
) -> dict[str, Any]:
    registered = [t for d in documents if (t := parse_time(d.get("ingested_at")))]
    run_started = parse_time(run.get("created_at"))
    run_done = parse_time(run.get("finished_at")) or parse_time(run.get("updated_at"))
    stamps = [t for e in events if (t := parse_time(e.get("created_at")))]

    intake = minutes(run_started - min(registered)) if registered and run_started else None
    processing = minutes(run_done - run_started) if run_started and run_done else None
    estimated_review = active_review_minutes(
        stamps, start=run_done, idle_cap=timedelta(minutes=idle_cap_minutes)
    )
    review = stopwatch_review_minutes if stopwatch_review_minutes is not None else estimated_review
    drafts = round(sum(export_seconds.values()) / 60, 2)

    parts = {
        "intake": intake,
        "processing": processing,
        "review": review,
        "drafts": drafts,
    }
    assisted = round(sum(v for v in parts.values() if v is not None), 2)
    missing = [name for name, value in parts.items() if value is None]

    saving: float | None = None
    if manual_minutes is not None and manual_minutes > 0:
        saving = round((1 - assisted / manual_minutes) * 100, 1)

    return {
        "run": run.get("id"),
        "documents": len(documents),
        "review_events": len(stamps),
        "minutes": {**parts, "assisted_total": assisted},
        "review_basis": (
            "stopwatch (given)"
            if stopwatch_review_minutes is not None
            else f"estimated from event timestamps, idle gaps capped at {idle_cap_minutes:g} min"
        ),
        "review_estimate_from_events": estimated_review,
        "export_seconds": {k: round(v, 2) for k, v in export_seconds.items()},
        "not_measured": missing,
        "baseline": {
            "manual_minutes": manual_minutes,
            "kind": baseline_kind if manual_minutes is not None else None,
            "source": baseline_source if manual_minutes is not None else None,
        },
        "saving_percent": saving,
        "target_percent": TARGET_SAVING,
        "meets_target": None if saving is None else saving >= TARGET_SAVING,
    }


def format_markdown(report: dict[str, Any]) -> str:
    m = report["minutes"]

    def cell(value: float | None) -> str:
        return "not measured" if value is None else f"{value:g} min"

    lines = [
        f"Run `{report['run']}`: {report['documents']} documents, "
        f"{report['review_events']} review actions.",
        "",
        "| Part | Time |",
        "|---|---:|",
        f"| Intake (first document to run start) | {cell(m['intake'])} |",
        f"| Processing (run start to review gate) | {cell(m['processing'])} |",
        f"| Review (a person; {report['review_basis']}) | {cell(m['review'])} |",
        f"| Drafts (all five downloads) | {cell(m['drafts'])} |",
        f"| **Assisted total** | **{m['assisted_total']:g} min** |",
    ]
    if report["not_measured"]:
        lines += ["", f"Not measured: {', '.join(report['not_measured'])}. The total omits them."]
    base = report["baseline"]
    if report["saving_percent"] is None:
        lines += ["", "No manual baseline was given, so no saving is computed."]
    else:
        verdict = "meets" if report["meets_target"] else "does not meet"
        lines += [
            "",
            f"Manual baseline: {base['manual_minutes']:g} min "
            f"({base['kind']}; {base['source'] or 'source not stated'}).",
            f"**Time saved: {report['saving_percent']:g}%**, which {verdict} the "
            f"{report['target_percent']:g}% target.",
        ]
        if base["kind"] != "measured":
            lines.append(
                "The baseline is an estimate, so this is an estimate too, not a measured result."
            )
    return "\n".join(lines)


# ----------------------------------------------------------------------------------- command line


def _get(api: str, path: str) -> Any:
    with urllib.request.urlopen(f"{api}{path}") as response:
        return json.load(response)


def _time_export(api: str, run_id: str, name: str) -> float:
    started = time.perf_counter()
    with urllib.request.urlopen(f"{api}/api/runs/{run_id}/exports/{name}") as response:
        response.read()
    return time.perf_counter() - started


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--run", required=True)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--idle-minutes", type=float, default=10.0, help="cap on one idle gap")
    parser.add_argument("--review-minutes", type=float, help="stopwatch time of the human review")
    parser.add_argument("--manual-minutes", type=float, help="timed or estimated manual baseline")
    parser.add_argument("--baseline-kind", choices=("measured", "estimated"), default="estimated")
    parser.add_argument("--baseline-source", default="")
    parser.add_argument("--out", help="write the report as JSON")
    args = parser.parse_args(argv)

    run = _get(args.api, f"/api/runs/{args.run}")
    documents = [d for d in _get(args.api, "/api/documents") if d["id"] in set(run["document_ids"])]
    events = _get(args.api, f"/api/runs/{args.run}/review/events")
    exports = {name: _time_export(args.api, args.run, name) for name in EXPORTS}
    report = build_report(
        documents=documents,
        run=run,
        events=events,
        export_seconds=exports,
        idle_cap_minutes=args.idle_minutes,
        stopwatch_review_minutes=args.review_minutes,
        manual_minutes=args.manual_minutes,
        baseline_kind=args.baseline_kind,
        baseline_source=args.baseline_source,
    )
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    print(format_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
