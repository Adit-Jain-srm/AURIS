"""Consistency checks between extracted facts: do they all hold together?"""

from __future__ import annotations

from app.extraction.units import Unit
from app.extraction.validate import run_checks
from app.models import ExceptionKind, Severity
from tests.factory import AD, ANCHOR, FY24, FY26, NSE, RHP, as_at_period, num


def titles(findings):  # type: ignore[no-untyped-def]
    return [f.title for f in findings]


def anchor_book(total_shares: str = "300", total_amount: str = "150000.00") -> list:  # type: ignore[type-arg]
    """Three investors at INR 500: 100 + 100 + 100 shares."""
    price = num("anchor.allocation_price", "500.00", Unit.INR_PER_SHARE, ANCHOR)
    rows = []
    for name in ("Alpha Fund", "Beta Fund", "Gamma Fund"):
        rows += [
            num("anchor.investor_shares", "100", Unit.SHARES, ANCHOR, entity=name),
            num("anchor.investor_amount", "50000.00", Unit.INR, ANCHOR, entity=name),
            num("anchor.investor_pct", "33.33", Unit.PERCENT, ANCHOR, entity=name),
        ]
    total = num(
        "anchor.total_shares", total_shares, Unit.SHARES, ANCHOR, details={"source": "TOTAL row"}
    )
    amount = num("anchor.letter_total_amount", total_amount, Unit.INR, ANCHOR)
    return [price, *rows, total, amount]


# --------------------------------------------------------------------------- anchor book


def test_a_consistent_anchor_book_passes() -> None:
    assert run_checks(anchor_book()) == []


def test_anchor_rows_that_do_not_sum_to_the_printed_total_are_flagged() -> None:
    findings = run_checks(anchor_book(total_shares="301"))
    assert any("do not add up to the printed total" in f.title for f in findings)
    assert findings[0].data["row_sum"] == "300" and findings[0].data["printed_total"] == "301"


def test_anchor_amount_must_equal_shares_times_price_exactly() -> None:
    book = anchor_book()
    book[2] = num("anchor.investor_amount", "50000.01", Unit.INR, ANCHOR, entity="Alpha Fund")
    assert any(
        "Alpha Fund: amount is not shares x allocation price" in t for t in titles(run_checks(book))
    )


def test_anchor_percentages_must_sum_to_about_100() -> None:
    book = [c for c in anchor_book() if c.field_key != "anchor.investor_pct"]
    book += [
        num("anchor.investor_pct", "50.00", Unit.PERCENT, ANCHOR, entity=n) for n in ("A", "B", "C")
    ]
    assert any("percentages do not add up to 100%" in t for t in titles(run_checks(book)))


# --------------------------------------------------------------------------- offer structure


def offer(**overrides: str) -> list:  # type: ignore[type-arg]
    values = {"qib": "1000000", "nib": "750000", "retail": "1750000", "emp": "10000", "net": "3510000",
              "anchor": "1500000", "total": "5010000"} | overrides  # fmt: skip
    return [
        num("issue.qib_shares", values["qib"], Unit.SHARES, NSE),
        num("issue.nib_shares", values["nib"], Unit.SHARES, NSE),
        num("issue.retail_shares", values["retail"], Unit.SHARES, NSE),
        num("issue.employee_reservation_shares", values["emp"], Unit.SHARES, NSE),
        num("issue.net_offer_shares", values["net"], Unit.SHARES, NSE),
        num("issue.anchor_shares", values["anchor"], Unit.SHARES, NSE),
        num("issue.total_shares", values["total"], Unit.SHARES, NSE),
    ]


def test_offer_categories_and_anchor_add_up_to_the_total() -> None:
    assert run_checks(offer()) == []
    assert any("categories do not add up" in t for t in titles(run_checks(offer(retail="1750001"))))
    assert any(
        "anchor portion is not the total offer" in t
        for t in titles(run_checks(offer(total="5010001")))
    )


def test_price_band_and_lot_sanity() -> None:
    bad_band = [
        num("issue.price_band_low", "500", Unit.INR_PER_SHARE, AD),
        num("issue.price_band_high", "475", Unit.INR_PER_SHARE, AD),
    ]
    findings = run_checks(bad_band)
    assert findings[0].severity == Severity.BLOCKING
    big_lot = [
        num("issue.price_band_high", "500", Unit.INR_PER_SHARE, AD),
        num("issue.lot_size", "450", Unit.SHARES, AD),
    ]
    assert any("exceeds INR 2 lakh" in t for t in titles(run_checks(big_lot)))


def test_published_offer_size_equals_shares_times_price_less_the_employee_discount() -> None:
    facts = [
        num("issue.ofs_shares", "5010000", Unit.SHARES, RHP),
        num("issue.employee_reservation_shares", "10000", Unit.SHARES, RHP),
        num("issue.employee_discount", "40", Unit.INR_PER_SHARE, NSE),
        num("issue.price_band_high", "500.00", Unit.INR_PER_SHARE, AD),
        num(
            "issue.offer_size_cap", "2504.60", Unit.INR_MILLION, AD
        ),  # 5,010,000 x 500 - 10,000 x 40
    ]
    assert run_checks(facts) == []
    facts[-1] = num("issue.offer_size_cap", "2505.00", Unit.INR_MILLION, AD)  # forgot the discount
    assert any("offer size differs from shares x price" in t for t in titles(run_checks(facts)))


def test_published_market_cap_equals_post_offer_shares_times_price() -> None:
    facts = [
        num("capital.post_offer_shares", "20000000", Unit.SHARES, RHP),
        num("issue.price_band_high", "500.00", Unit.INR_PER_SHARE, AD),
        num("issue.post_offer_market_cap_cap", "10000.00", Unit.INR_MILLION, AD),
    ]
    assert run_checks(facts) == []
    facts[-1] = num("issue.post_offer_market_cap_cap", "10000.03", Unit.INR_MILLION, AD)
    assert any("market capitalisation differs" in t for t in titles(run_checks(facts)))


def test_seller_lists_are_checked_against_the_offer_for_sale() -> None:
    ofs = num("issue.ofs_shares", "1000", Unit.SHARES, RHP)

    def sellers(doc: str, *amounts: str) -> list:  # type: ignore[type-arg]
        return [
            num(
                "issue.selling_shareholder_shares",
                a,
                Unit.SHARES,
                RHP,
                entity=f"S{i}",
                document=doc,
            )
            for i, a in enumerate(amounts)
        ]

    exact = run_checks([ofs, *sellers("a.pdf", "600", "400")])
    assert not [f for f in exact if f.field_key == "issue.selling_shareholder_shares"]
    over = run_checks([ofs, *sellers("a.pdf", "600", "500")])
    assert any(f.severity == Severity.CRITICAL and "more shares" in f.title for f in over)
    partial = run_checks([ofs, *sellers("a.pdf", "600", "300")])
    assert any(f.severity == Severity.INFORMATIONAL for f in partial)
    # One document lists fewer sellers than another: some rows were probably missed.
    uneven = run_checks([ofs, *sellers("a.pdf", "600", "400"), *sellers("b.pdf", "600")])
    assert any(f.kind == ExceptionKind.LOW_CONFIDENCE and "fewer" in f.title for f in uneven)


def test_an_advert_repeating_the_rhp_cover_summary_is_not_a_misread() -> None:
    """The RHP's cover lists some sellers and its full list adds the rest; an advertisement that
    prints the cover's sellers is a summary, not a table with rows missed."""
    ofs = num("issue.ofs_shares", "1000", Unit.SHARES, RHP)
    rhp = [
        num("issue.selling_shareholder_shares", "600", Unit.SHARES, RHP, entity="A", document="rhp.pdf"),
        num("issue.selling_shareholder_shares", "300", Unit.SHARES, RHP, entity="B", document="rhp.pdf"),
        num("issue.selling_shareholder_shares", "100", Unit.SHARES, RHP, entity="C", document="rhp.pdf",
            details={"complete_list": True}),
    ]  # fmt: skip
    advert = [
        num("issue.selling_shareholder_shares", "600", Unit.SHARES, AD, entity="A", document="ad.pdf"),
        num("issue.selling_shareholder_shares", "300", Unit.SHARES, AD, entity="B", document="ad.pdf"),
    ]  # fmt: skip
    found = [
        f
        for f in run_checks([ofs, *rhp, *advert])
        if f.field_key == "issue.selling_shareholder_shares"
    ]
    assert [(f.severity, f.title) for f in found] == [
        (Severity.INFORMATIONAL, "A document lists only some of the selling shareholders")
    ]
    # An advert missing a row of the summary is still suspicious.
    short = [
        f
        for f in run_checks([ofs, *rhp, advert[0]])
        if f.field_key == "issue.selling_shareholder_shares"
    ]
    assert any(f.kind == ExceptionKind.LOW_CONFIDENCE for f in short)


# --------------------------------------------------------------------------- statements


def statement(**overrides: str) -> list:  # type: ignore[type-arg]
    v = {"rev": "123.456", "other": "5.000", "income": "128.456", "exp": "100.000", "pbt_pre": "28.456",
         "exc": "0", "pbt": "28.456"} | overrides  # fmt: skip
    return [
        num("fin.revenue_from_operations", v["rev"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.other_income", v["other"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.total_income", v["income"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.total_expenses", v["exp"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.pbt_before_exceptional", v["pbt_pre"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.exceptional_items", v["exc"], Unit.INR_CRORE, RHP, period=FY26),
        num("fin.pbt", v["pbt"], Unit.INR_CRORE, RHP, period=FY26),
    ]


def test_statement_identities_hold_for_a_clean_income_statement() -> None:
    assert run_checks(statement()) == []


def test_each_broken_identity_is_reported_with_its_period() -> None:
    assert any(
        "FY2026: revenue + other income" in t
        for t in titles(run_checks(statement(income="130.000")))
    )
    assert any(
        "total income - total expenses" in t
        for t in titles(run_checks(statement(pbt_pre="29.500")))
    )
    assert any(
        "profit before tax does not follow" in t
        for t in titles(run_checks(statement(pbt="28.000")))
    )


def test_balance_sheet_must_balance() -> None:
    point = as_at_period(2026, 3, 31)
    ok = [
        num("fin.total_assets", "500.000", Unit.INR_CRORE, RHP, period=point),
        num("fin.total_equity", "350.000", Unit.INR_CRORE, RHP, period=point),
        num("fin.total_liabilities", "150.000", Unit.INR_CRORE, RHP, period=point),
    ]
    assert run_checks(ok) == []
    ok[2] = num("fin.total_liabilities", "200.000", Unit.INR_CRORE, RHP, period=point)
    finding = run_checks(ok)[0]
    assert "does not balance" in finding.title and finding.severity == Severity.BLOCKING


def test_eps_anomalies_are_surfaced_but_only_for_information() -> None:
    far = [
        num("fin.eps_basic", "60.00", Unit.INR_PER_SHARE, RHP, period=FY24),
        num("fin.eps_diluted", "12.00", Unit.INR_PER_SHARE, RHP, period=FY24),
    ]
    finding = run_checks(far)[0]
    assert finding.severity == Severity.INFORMATIONAL and "far apart" in finding.title
    inverted = [
        num("fin.eps_basic", "8.00", Unit.INR_PER_SHARE, RHP, period=FY26),
        num("fin.eps_diluted", "9.00", Unit.INR_PER_SHARE, RHP, period=FY26),
    ]
    assert run_checks(inverted)[0].severity == Severity.CONDITIONAL


def test_reported_margins_must_match_the_lines_they_are_defined_from() -> None:
    facts = [
        num("fin.revenue_from_operations", "123.456", Unit.INR_CRORE, RHP, period=FY26),
        num("fin.total_income", "128.456", Unit.INR_CRORE, RHP, period=FY26),
        num("fin.pat", "17.000", Unit.INR_CRORE, RHP, period=FY26),
        num("kpi.pat_margin", "13.23", Unit.PERCENT, RHP, period=FY26),
        num("kpi.ebitda", "35.000", Unit.INR_CRORE, RHP, period=FY26),
        num("kpi.ebitda_margin", "28.35", Unit.PERCENT, RHP, period=FY26),
    ]
    assert run_checks(facts) == []
    facts[3] = num("kpi.pat_margin", "15.00", Unit.PERCENT, RHP, period=FY26)
    assert any("PAT margin differs" in t for t in titles(run_checks(facts)))


def test_a_promoter_percentage_that_differs_from_shares_over_total_is_noted() -> None:
    facts = [
        num("holding.promoter_pre_shares", "3500400", Unit.SHARES, RHP),
        num("holding.promoter_pre_pct", "17.40", Unit.PERCENT, RHP),
        num("capital.pre_offer_shares", "20000000", Unit.SHARES, RHP),
    ]
    finding = run_checks(facts)[0]
    assert finding.severity == Severity.INFORMATIONAL and finding.data["from_shares"] == "17.502"


def test_checks_with_missing_inputs_are_skipped_not_failed() -> None:
    assert run_checks([]) == []
    assert run_checks([num("issue.lot_size", "21", Unit.SHARES, RHP)]) == []
