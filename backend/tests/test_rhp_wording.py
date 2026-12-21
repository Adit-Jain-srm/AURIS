"""A prospectus the readers have never seen: other wording must not cost facts, and one
unreadable step must not cost the rest. Every text here is synthetic (FAKE values)."""

from __future__ import annotations

import pytest

from app.extraction.extractors import rhp
from app.extraction.extractors.rhp import RhpExtractor
from tests.test_rhp_sections import all_of, extract


def test_company_name_and_cin_are_read_under_either_wording() -> None:
    for word in ("IDENTITY", "IDENTIFICATION"):
        text = f"\nEXAMPLE WIDGETS LIMITED\nCORPORATE {word} NUMBER: U12345MH2015PLC123456\n"
        assert rhp._ISSUER.search(text), word
        assert rhp._CIN.search(text), word


def test_bid_dates_are_read_with_a_spaced_slash_and_a_footnote_mark() -> None:
    text = "BID/ OFFER OPENS ON Tuesday, December 22, 2026\nBID/ OFFER CLOSES ON(1) Thursday, December 24, 2026"
    opens = rhp._BID_DATES[1][1].search(text)
    closes = rhp._BID_DATES[2][1].search(text)
    assert opens and opens.group("d") == "December 22, 2026"
    assert closes and closes.group("d") == "December 24, 2026"


def test_a_cover_dated_with_a_colon_and_promoters_of_our_company() -> None:
    assert rhp._RHP_DATE.search("RED HERRING PROSPECTUS Dated: December 16, 2026")
    found = rhp._PROMOTERS.search("THE PROMOTERS OF OUR COMPANY: ASHA RAO AND KIRAN SHAH\n")
    assert found and found.group("v") == "ASHA RAO AND KIRAN SHAH"


def test_the_summary_financials_chapter_is_found_under_its_other_names() -> None:
    pattern = r"^SUMMARY(?: OF)?(?: RESTATED)?(?: CONSOLIDATED)? FINANCIAL INFORMATION$"
    import re

    for title in (
        "SUMMARY FINANCIAL INFORMATION",
        "SUMMARY OF RESTATED FINANCIAL INFORMATION",
        "SUMMARY OF RESTATED CONSOLIDATED FINANCIAL INFORMATION",
    ):
        assert re.match(pattern, title)


def test_one_unreadable_step_costs_only_its_own_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: RhpExtractor, em: object, ctx: object) -> None:
        raise ValueError("not a printed number: '1,298,109,44'")

    broken.__name__ = "_shareholding"  # the note names the step that failed
    monkeypatch.setattr(RhpExtractor, "_shareholding", broken)
    out = extract()
    assert len(all_of(out, "risk.factor")) == 3  # the later steps still read their facts
    assert all_of(out, "director.din")
    skipped = [n for n in out.notes if n.kind == "skipped" and "shareholding" in n.message]
    assert skipped and "could not be read" in skipped[0].message


def test_statement_rows_are_matched_without_their_numbering() -> None:
    from app.extraction.extractors.rhp import statement_label

    assert statement_label("I. Revenue from Operations") == "Revenue from Operations"
    assert statement_label("III. Total Income (I+II)") == "Total Income"
    assert statement_label("(i) Cost of materials consumed") == "Cost of materials consumed"
    assert statement_label("Total Equity (A)") == "Total Equity"
    assert statement_label("Total Assets (A+B)") == "Total Assets"
    assert statement_label("Restated Profit After Tax") == "Restated Profit After Tax"
    assert statement_label("Current tax") == "Current tax"


def test_listing_face_value_and_the_count_before_a_blank_offer() -> None:
    listing = rhp._LISTING_SENTENCE.search(
        "are proposed to be listed on the BSE Limited (“BSE”) and the National\n"
        "Stock Exchange of India Limited (“NSE”)"
    )
    assert listing and listing.group("a") == "BSE Limited"
    face = rhp._FACE_VALUE.search("[●] Equity Shares of face value of ₹2 each aggregating up to")
    assert face and face.group("fv") == "2"
    before = rhp._PRE_ONLY.search(
        "Equity Shares outstanding prior to the Offer as on the date of this Red\n"
        "Herring Prospectus 2,084,731,257 Equity Shares of face value of ₹2 each\n"
        "Equity Shares outstanding after the Offer [●] Equity Shares"
    )
    assert before and before.group("n") == "2,084,731,257"
    assert not rhp._PRE_ONLY.search(
        "Equity Shares outstanding prior to the Offer [●] Equity Shares of face value"
    )
