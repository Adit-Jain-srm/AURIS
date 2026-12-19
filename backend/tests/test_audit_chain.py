"""The review-event hash chain: it links in order, and every kind of tampering breaks it."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit_chain import GENESIS, digest, iso_utc, verify_records, verify_run
from app.db import Base, make_engine
from app.devtools import verify_audit
from app.models import ReviewAction, ReviewEvent, Run, RunStatus
from app.schemas import ReviewEventRead

# ------------------------------------------------------------------ the chain, without a database


def _record(n: int, prev: str, run: str = "r1") -> dict:
    body = {
        "id": f"00000000-0000-0000-0000-{n:012d}",
        "run_id": run,
        "exception_id": None,
        "actor": "analyst@example",
        "action": "comment",
        "target_type": "run",
        "target_id": run,
        "before": None,
        "after": {"n": n},
        "rationale": f"note {n}",
        "created_at": f"2026-12-19T10:00:0{n}Z",
    }
    return {**body, "prev_hash": prev, "event_hash": digest(body, prev)}


def _chain(length: int) -> list[dict]:
    records, prev = [], GENESIS
    for n in range(1, length + 1):
        record = _record(n, prev)
        records.append(record)
        prev = record["event_hash"]
    return records


def test_an_untouched_chain_is_valid_and_reports_its_head() -> None:
    records = _chain(3)
    report = verify_records(records)
    assert report.valid and report.chained == 3 and report.problems == []
    assert report.head == records[-1]["event_hash"]
    assert verify_records(list(reversed(records))).valid  # order in the file does not matter


def test_editing_any_field_of_an_event_breaks_the_chain() -> None:
    for field in ("rationale", "actor", "after", "created_at", "action"):
        records = _chain(3)
        records[1][field] = "changed" if field != "after" else {"n": 99}
        report = verify_records(records)
        assert not report.valid, field
        assert "event 2 was changed" in report.problems[0]


def test_removing_an_event_from_the_middle_breaks_the_chain() -> None:
    records = _chain(4)
    del records[1]
    report = verify_records(records)
    assert not report.valid
    assert "not linked" in report.problems[0]


def test_inserting_an_event_that_claims_an_existing_place_is_a_fork() -> None:
    records = _chain(3)
    records.append(_record(9, records[0]["event_hash"]))
    report = verify_records(records)
    assert not report.valid and "forks" in report.problems[0]


def test_rewriting_one_hash_to_hide_an_edit_still_breaks_the_next_link() -> None:
    records = _chain(3)
    records[1]["rationale"] = "changed"
    records[1]["event_hash"] = digest(records[1], records[1]["prev_hash"])
    report = verify_records(records)
    assert not report.valid  # event 3 still points at the old hash


def test_events_older_than_the_chain_are_counted_not_checked() -> None:
    legacy = {**_record(7, GENESIS), "prev_hash": None, "event_hash": None}
    report = verify_records([*_chain(2), legacy])
    assert report.valid and report.chained == 2 and report.unchained == 1
    assert verify_records([]).valid


def test_a_chain_with_no_first_event_is_reported() -> None:
    records = _chain(3)[1:]
    report = verify_records(records)
    assert not report.valid and "no first event" in report.problems[0]


def test_timestamps_are_hashed_exactly_as_the_api_prints_them() -> None:
    event = ReviewEvent(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        actor="a",
        action=ReviewAction.COMMENT,
        target_type="run",
        target_id="x",
        rationale="why",
    )
    for moment in (
        datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        datetime(2026, 12, 19, 10, 0, 0, 123456, tzinfo=UTC),
        datetime(2026, 12, 19, 10, 0, 0, 5),  # naive, as SQLite returns it
    ):
        event.created_at = moment
        printed = ReviewEventRead.model_validate(event).model_dump(mode="json")["created_at"]
        assert iso_utc(moment) == printed


# ------------------------------------------------------------------ stored events


def _session() -> tuple[Session, object]:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False), engine


def _run(session: Session) -> Run:
    run = Run(status=RunStatus.COMPLETED, thread_id=str(uuid.uuid4()), document_ids=[])
    session.add(run)
    session.flush()
    return run


def _event(run: Run | None, note: str) -> ReviewEvent:
    return ReviewEvent(
        run_id=run.id if run else None,
        actor="analyst@example",
        action=ReviewAction.COMMENT,
        target_type="run",
        target_id=str(run.id) if run else "none",
        rationale=note,
    )


def test_stored_events_are_chained_in_the_order_they_were_added() -> None:
    session, engine = _session()
    try:
        run = _run(session)
        first, second = _event(run, "one"), _event(run, "two")
        session.add_all([first, second])  # one flush
        session.commit()
        third = _event(run, "three")
        session.add(third)  # a later flush continues the same chain
        session.commit()
        assert first.prev_hash == GENESIS
        assert second.prev_hash == first.event_hash
        assert third.prev_hash == second.event_hash
        report = verify_run(session, run.id)
        assert report.valid and report.chained == 3 and report.head == third.event_hash
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_each_run_has_its_own_chain_and_runless_events_are_not_chained() -> None:
    session, engine = _session()
    try:
        a, b = _run(session), _run(session)
        ea, eb, loose = _event(a, "run a"), _event(b, "run b"), _event(None, "no run")
        session.add_all([ea, eb, loose])
        session.commit()
        assert ea.prev_hash == GENESIS and eb.prev_hash == GENESIS
        assert loose.event_hash is None
        assert verify_run(session, a.id).valid and verify_run(session, b.id).valid
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_an_edit_made_straight_in_the_database_is_detected() -> None:
    session, engine = _session()
    try:
        run = _run(session)
        events = [_event(run, f"note {n}") for n in range(3)]
        session.add_all(events)
        session.commit()
        # Bypass the application, as someone with database access could.
        session.execute(
            text("UPDATE review_events SET rationale = 'quietly edited' WHERE id = :id"),
            {"id": events[1].id.hex},
        )
        session.commit()
        session.expire_all()
        report = verify_run(session, run.id)
        assert not report.valid and "changed" in report.problems[0]
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


def test_a_deletion_made_straight_in_the_database_is_detected() -> None:
    session, engine = _session()
    try:
        run = _run(session)
        events = [_event(run, f"note {n}") for n in range(3)]
        session.add_all(events)
        session.commit()
        session.execute(text("DELETE FROM review_events WHERE id = :id"), {"id": events[1].id.hex})
        session.commit()
        session.expire_all()
        assert not verify_run(session, run.id).valid
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]


# ------------------------------------------------------------------ API and audit package


def test_the_api_and_the_audit_package_report_the_same_intact_chain(
    client: TestClient, rhp_pdf: bytes, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    from tests.test_exports import _completed_run

    run_id = _completed_run(client, rhp_pdf)
    with client.app.state.services.session_factory() as db:
        run = db.get(Run, uuid.UUID(run_id))
        db.add_all([_event(run, "checked the price band"), _event(run, "checked the anchor")])
        db.commit()

    chain = client.get(f"/api/runs/{run_id}/review/audit-chain").json()
    assert chain["valid"] is True and chain["chained"] >= 2 and chain["head"]

    package = client.get(f"/api/runs/{run_id}/exports/audit.zip").content
    with ZipFile(io.BytesIO(package)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        events = json.loads(archive.read("review-events.json"))
    assert manifest["audit_chain"]["head"] == chain["head"]
    assert all(e["event_hash"] for e in events if e["run_id"] == run_id)

    good = tmp_path / "audit.zip"
    good.write_bytes(package)
    assert verify_audit.main([str(good)]) == 0

    # The same package with one rationale edited no longer verifies.
    events[0]["rationale"] = "edited after export"
    bad = tmp_path / "edited.zip"
    with ZipFile(io.BytesIO(package)) as source, ZipFile(bad, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "review-events.json":
                data = json.dumps(events).encode()
            target.writestr(item, data)
    assert verify_audit.main([str(bad)]) == 1


def test_nothing_in_the_app_can_update_a_stored_event() -> None:
    session, engine = _session()
    try:
        run = _run(session)
        stored = _event(run, "original")
        session.add(stored)
        session.commit()
        stored.rationale = "changed through the app"
        try:
            session.commit()
            raised = False
        except Exception:  # AppendOnlyViolation, wrapped by the flush
            raised = True
            session.rollback()
        assert raised
        assert session.scalars(select(ReviewEvent)).one().rationale == "original"
    finally:
        session.close()
        engine.dispose()  # type: ignore[attr-defined]
