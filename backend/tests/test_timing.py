"""Time-saved report: worked numbers, idle-gap capping, and the cases that must not flatter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.devtools.timing import (
    TARGET_SAVING,
    active_review_minutes,
    build_report,
    format_markdown,
)

T0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def iso(minutes: float) -> str:
    return at(minutes).isoformat()


CAP = timedelta(minutes=10)


def test_active_time_adds_the_gaps_between_actions_from_the_review_start() -> None:
    # start 0, actions at 1, 3 and 4 minutes: gaps of 1, 2 and 1.
    assert active_review_minutes([at(1), at(3), at(4)], start=at(0), idle_cap=CAP) == 4.0


def test_a_long_idle_gap_counts_only_up_to_the_cap() -> None:
    # 2 minutes to the first action, then two hours away: 2 + 10, not 2 + 120.
    assert active_review_minutes([at(2), at(122)], start=at(0), idle_cap=CAP) == 12.0


def test_events_may_arrive_in_any_order() -> None:
    assert active_review_minutes([at(4), at(1), at(3)], start=at(0), idle_cap=CAP) == 4.0


def test_no_actions_means_no_review_time() -> None:
    assert active_review_minutes([], start=at(0), idle_cap=CAP) == 0.0


def test_a_start_after_the_first_action_is_ignored_not_made_negative() -> None:
    # The pause time is later than the first action (clock skew): count from the first action.
    assert active_review_minutes([at(1), at(3)], start=at(5), idle_cap=CAP) == 2.0


def _inputs(**overrides):  # type: ignore[no-untyped-def]
    base = dict(
        documents=[{"ingested_at": iso(0)}, {"ingested_at": iso(1)}],
        run={"id": "r1", "created_at": iso(2), "finished_at": iso(5)},
        events=[{"created_at": iso(6)}, {"created_at": iso(8)}],
        export_seconds={"ipo-working.xlsx": 30.0, "ic-note.docx": 30.0},
    )
    base.update(overrides)
    return base


def test_the_assisted_time_is_the_sum_of_its_four_parts() -> None:
    report = build_report(**_inputs())
    minutes = report["minutes"]
    assert minutes["intake"] == 2.0  # first document at 0, run at 2
    assert minutes["processing"] == 3.0  # run 2 to 5
    assert minutes["review"] == 3.0  # 5 to 6, then 6 to 8
    assert minutes["drafts"] == 1.0  # 60 seconds of downloads
    assert minutes["assisted_total"] == 9.0
    assert report["not_measured"] == []


def test_a_measured_baseline_gives_the_saving_and_checks_it_against_the_target() -> None:
    report = build_report(**_inputs(), manual_minutes=120, baseline_kind="measured")
    assert report["saving_percent"] == 92.5  # 1 - 9 / 120
    assert report["meets_target"] is True
    text = format_markdown(report)
    assert "Time saved: 92.5%" in text and "meets the 60% target" in text
    assert "is an estimate" not in text  # a measured baseline gets no caveat


def test_an_estimated_baseline_is_called_an_estimate_in_the_report() -> None:
    report = build_report(**_inputs(), manual_minutes=120, baseline_kind="estimated")
    assert "baseline is an estimate" in format_markdown(report)


def test_without_a_baseline_no_saving_is_computed() -> None:
    report = build_report(**_inputs())
    assert report["saving_percent"] is None and report["meets_target"] is None
    assert "no saving is computed" in format_markdown(report)
    assert build_report(**_inputs(), manual_minutes=0)["saving_percent"] is None


def test_exactly_the_target_meets_it_and_just_under_does_not() -> None:
    assert build_report(**_inputs(), manual_minutes=22.5)["saving_percent"] == 60.0  # 9 / 22.5
    assert build_report(**_inputs(), manual_minutes=22.5)["meets_target"] is True
    just_under = build_report(**_inputs(), manual_minutes=22.0)  # 9 / 22 = 59.1%
    assert just_under["saving_percent"] == 59.1 and just_under["meets_target"] is False
    assert TARGET_SAVING == 60.0


def test_a_slower_assisted_run_reports_a_negative_saving_honestly() -> None:
    report = build_report(**_inputs(), manual_minutes=6)  # assisted 9 vs manual 6
    assert report["saving_percent"] == -50.0 and report["meets_target"] is False
    assert "does not meet" in format_markdown(report)


def test_a_stopwatch_review_time_replaces_the_estimate_and_keeps_it_for_comparison() -> None:
    report = build_report(**_inputs(), stopwatch_review_minutes=40)
    assert report["minutes"]["review"] == 40
    assert report["minutes"]["assisted_total"] == 46.0  # 2 + 3 + 40 + 1
    assert report["review_estimate_from_events"] == 3.0
    assert "stopwatch" in report["review_basis"]


def test_a_missing_timestamp_is_listed_and_left_out_never_guessed() -> None:
    report = build_report(**_inputs(run={"id": "r1", "created_at": iso(2)}))
    assert "processing" in report["not_measured"]
    assert report["minutes"]["processing"] is None
    # Intake 2 + review 2 (no pause time, so counted from the first action: 6 to 8) + drafts 1.
    assert report["minutes"]["assisted_total"] == 5.0
    assert "Not measured: processing" in format_markdown(report)
