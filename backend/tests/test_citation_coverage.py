"""Citation coverage: the reasons a strict check can miss a correct citation, and a real run."""

from __future__ import annotations

import io
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.devtools.citation_coverage import (
    BRACKET,
    NEEDS_LOOK,
    NIL,
    WORDS,
    classify_missing,
    format_report,
    measure,
)
from app.models import Run


def D(x: str) -> Decimal:
    return Decimal(x)


def test_a_bracketed_loss_is_a_negative_the_strict_check_cannot_read() -> None:
    assert (
        classify_missing(D("-17.737"), "-177.37", None, "Restated Profit for the period (177.37)")
        == BRACKET
    )
    assert classify_missing(D("-3.2"), "-3.20", None, "Basic earnings per share (3.20)") == BRACKET
    assert classify_missing(D("-5"), "-5", None, "Net loss -5") == BRACKET


def test_a_nil_is_a_dash_or_a_word() -> None:
    assert classify_missing(D("0"), "0", None, "Exceptional items -") == NIL
    assert classify_missing(D("0"), "0", None, "Long Term Borrowings –") == NIL
    assert (
        classify_missing(
            D("0"), "0", None, "Our Company will not receive any portion of the proceeds"
        )
        == NIL
    )
    assert classify_missing(D("0"), "0", None, "Fresh issue: Nil") == NIL


def test_a_number_written_as_a_word_is_recognised_for_whole_numbers_only() -> None:
    assert classify_missing(D("18"), "18", None, "locked in for eighteen months") == WORDS
    assert classify_missing(D("6"), "6", None, "six") == WORDS
    assert classify_missing(D("6.5"), "6.5", None, "six") == NEEDS_LOOK


def test_anything_else_is_left_for_a_person_never_waved_through() -> None:
    assert classify_missing(D("42"), "42", None, "a region with no figure at all") == NEEDS_LOOK
    assert classify_missing(D("12"), "12", None, "Exceptional items 7") == NEEDS_LOOK
    # A zero with no dash or word of nil is not assumed to be nil.
    assert classify_missing(D("0"), "0", None, "Exceptional items 7") == NEEDS_LOOK
    assert (
        classify_missing(None, None, "NSE", "National Stock Exchange of India Limited")
        == NEEDS_LOOK
    )


def test_a_real_synthetic_run_is_fully_cited_and_every_value_is_printed(
    client: TestClient, rhp_pdf: bytes
) -> None:
    from tests.test_exports import _completed_run

    run_id = _completed_run(client, rhp_pdf)
    with client.app.state.services.session_factory() as db:
        run = db.scalars(select(Run)).first()
        assert str(run.id) == run_id
        report = measure(db, run)
    assert report["facts"] > 0
    assert report["cited"] == report["facts"]
    assert report["evidence_in_run_document"] == report["cited"]
    assert report["evidence_has_page_and_region"] == report["cited"]
    assert report["uncited_fields"] == {}
    # On the synthetic packet no value sits in brackets, so the strict check passes everywhere
    # except values it cannot read; nothing may be left unexplained.
    assert NEEDS_LOOK not in report["misses_by_reason"], report["misses_by_reason"]
    text = format_report(report)
    assert f"cited (evidence exists):          {report['facts']}/{report['facts']}" in text
    assert io.StringIO(text).readable()
