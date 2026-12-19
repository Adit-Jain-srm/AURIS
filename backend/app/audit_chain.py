"""A tamper-evident chain over a run's review events.

Each event stores the hash of the one before it (`prev_hash`) and its own `event_hash`, a SHA-256
over its content and that previous hash. Editing, deleting, inserting or reordering an event made
straight in the database breaks the chain from that point on, and anyone holding an exported
audit package can check it offline.

What it proves, and what it does not:

- It proves the recorded events were not changed or spliced in the middle after the fact.
- It cannot prove that the *last* events were not cut off, unless the head hash was kept
  elsewhere. The audit package records the head, and a released package should be kept: a copy
  made earlier is the anchor that shows a later truncation.
- It does not stop a person with database access from rewriting every hash from the start. It
  makes that a deliberate, detectable act when any earlier head has been kept.

This module has no database imports so that the models can use it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

GENESIS = "0" * 64

# The content that is hashed. Every field is also in the exported review-events.json, so an
# exported package can be re-checked without the database.
FIELDS = (
    "id",
    "run_id",
    "exception_id",
    "actor",
    "action",
    "target_type",
    "target_id",
    "before",
    "after",
    "rationale",
    "created_at",
)


def iso_utc(value: datetime) -> str:
    """The timestamp exactly as the API and the audit package print it."""
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat().replace("+00:00", "Z")


def digest(content: Mapping[str, Any], prev_hash: str) -> str:
    body = {name: content[name] for name in FIELDS}
    body["prev_hash"] = prev_hash
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def content_of(event: Any) -> dict[str, Any]:
    """The hashed content of a stored event, in the form the API prints it."""
    action = event.action
    return {
        "id": str(event.id),
        "run_id": None if event.run_id is None else str(event.run_id),
        "exception_id": None if event.exception_id is None else str(event.exception_id),
        "actor": event.actor,
        "action": getattr(action, "value", action),
        "target_type": event.target_type,
        "target_id": event.target_id,
        "before": event.before,
        "after": event.after,
        "rationale": event.rationale,
        "created_at": iso_utc(event.created_at),
    }


@dataclass
class ChainReport:
    valid: bool
    total: int
    chained: int
    unchained: int
    head: str | None
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "total": self.total,
            "chained": self.chained,
            "unchained": self.unchained,
            "head": self.head,
            "problems": self.problems,
        }


def verify_records(records: Sequence[Mapping[str, Any]]) -> ChainReport:
    """Walk the chain from its start and recompute every hash.

    `records` are events as exported (the hashed fields plus `prev_hash` and `event_hash`).
    Events with no hash are older than the chain and are counted, not checked.
    """
    chained = [r for r in records if r.get("event_hash")]
    unchained = len(records) - len(chained)
    problems: list[str] = []
    if not chained:
        return ChainReport(True, len(records), 0, unchained, None, problems)

    children: dict[str, list[Mapping[str, Any]]] = {}
    for record in chained:
        children.setdefault(str(record.get("prev_hash")), []).append(record)

    visited = 0
    head: str | None = None
    previous = GENESIS
    while True:
        following = children.get(previous, [])
        if not following:
            break
        if len(following) > 1:
            problems.append(
                f"the chain forks after event {visited}: "
                f"{len(following)} events claim the same predecessor"
            )
            break
        record = following[0]
        expected = digest(record, previous)
        if record.get("event_hash") != expected:
            problems.append(f"event {visited + 1} was changed: its hash does not match its content")
            break
        visited += 1
        head = str(record["event_hash"])
        previous = head
    if not problems and visited == 0:
        problems.append("the chain has no first event")
    if not problems and visited != len(chained):
        problems.append(
            f"{len(chained) - visited} event(s) are not linked into the chain "
            "(removed, reordered or inserted)"
        )
    return ChainReport(not problems, len(records), len(chained), unchained, head, problems)


def verify_run(session: Any, run_id: Any) -> ChainReport:
    """Check a run's chain in the database, using the same form as the exported events."""
    from sqlalchemy import select

    from app.models import ReviewEvent
    from app.schemas import ReviewEventRead

    events = session.scalars(select(ReviewEvent).where(ReviewEvent.run_id == run_id)).all()
    records = [ReviewEventRead.model_validate(e).model_dump(mode="json") for e in events]
    return verify_records(records)
