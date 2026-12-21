"""RHP chapters beyond the cover and the financials: sellers, lock-in, objects, contingent
liabilities, the board and the risk factors. Every document here is synthetic (FAKE values)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.extraction.base import ExtractionOutput
from app.extraction.extractors.rhp import RhpExtractor
from app.extraction.types import Candidate
from app.extraction.units import Unit
from app.models import ValidationStatus
from tests.kit import Item, context, layout_pdf

D = Decimal


def row(*pieces: tuple[float, str]) -> Item:
    return ("row", list(pieces))


def line(text: str) -> Item:
    return ("row", [(40.0, text)])


def table(*rows: list[str]) -> Item:
    return ("table", list(rows))


COVER: list[Item] = [
    line("RED HERRING PROSPECTUS"),
    table(
        ["NAME", "TYPE", "SHARES OFFERED", "WACA (Rs)"],
        ["Asha Rao", "Promoter Selling Shareholder", "Up to 600,000 Equity Shares", "10.50"],
        ["Example Holdings Private Limited", "Investor Selling Shareholder", "Up to 300,000 Equity Shares", "Nil"],
    ),
]  # fmt: skip

CAPITAL: list[Item] = [
    line("CAPITAL STRUCTURE"),
    line("Pursuant to Regulations 14 and 16 of the SEBI ICDR Regulations, an aggregate of 20% of"),
    line("the fully diluted post-"),
    line("Offer Equity Share capital of our Company held by our Promoters shall be considered as"),
    line("minimum promoters' contribution and locked-in for a period of eighteen months from the"),
    line("date of Allotment and the Equity Shares held by our Promoters in excess of Promoters'"),
    line(
        "Contribution, shall be locked in for a period of six months, from the date of Allotment."
    ),
    line("The entire pre-Offer Equity Share capital of our Company held by persons other than our"),
    line("Promoters, shall, unless otherwise permitted, be locked in for a period of six months"),
    line("from the date of Allotment in the Offer."),
    line("Lock-in of Equity Shares Allotted to Anchor Investors"),
    line("50% of the Equity Shares Allotted to Anchor Investors under the Anchor Investor Portion"),
    line(
        "shall be locked-in for a period 90 days from the date of Allotment and the remaining 50%"
    ),
    line(
        "of the Equity Shares Allotted to Anchor Investors in the Anchor Investor Portion shall be"
    ),
    line("locked-in for a period of 30 days from the date of Allotment."),
    table(
        ["S. No.", "Name", "Shares held", "Weighted average"],
        ["", "", "", "cost of acquisition (Rs)"],
        ["1.", "Ravi Menon", "250,000", "45.20"],
        ["2.", "Asha Rao", "900,000", "10.50"],
    ),
]

OBJECTS: list[Item] = [
    line("OBJECTS OF THE OFFER"),
    line(
        "The objects of the Offer are to achieve the benefits of listing the Equity Shares on the"
    ),
    line("Stock Exchanges and for the Offer for Sale of up to 1,000,000 Equity Shares aggregating"),
    line("to Rs [●] million. Each Selling Shareholder has authorised its participation."),
    line("Offer-related Expenses"),
    line("The Offer expenses are estimated to be approximately Rs [●] million."),
]

CONTINGENT: list[Item] = [
    line("SUMMARY OF CONTINGENT LIABILITIES"),
    table(
        ["(in Rs million)", "Particulars", "Amount as on June 30, 2026"],
        ["Bank Guarantee", "", "120.50"],
        ["Claims not acknowledged as debt", "", "30.25"],
        ["Total", "", "150.75"],
    ),
    table(
        ["Name of the statute", "Amount (Rs million)", "Nature of dues", "Period to which it relates", "Forum"],
        ["Income Tax Act, 1961", "4.10", "Income tax", "FY 2022", "CIT (Appeals)"],
    ),
    table(
        ["S. No.", "Particulars", "Amount (Rs million)"],
        ["1.", "Capital commitments", "12.00"],
        ["2.", "Other commitments", "40.00"],
    ),
]  # fmt: skip

BOARD: list[Item] = [
    line("GENERAL INFORMATION"),
    line("Board of Directors"),
    table(
        ["Name", "Designation", "DIN", "Address"],
        ["Asha Rao", "Managing Director", "01234567", "12 Lake Road, Pune"],
        ["Kiran Shah", "Independent Director*", "07654321", "4 Hill Street, Mumbai"],
        ["", "", "", "Maharashtra, India"],
    ),
]


def authority(asha_shares: str = "600,000") -> list[Item]:
    return [
        line("OTHER REGULATORY AND STATUTORY DISCLOSURES"),
        line("Authority for the Offer"),
        table(
            ["Selling Shareholders", "Number of Offered Shares", "Date of consent letter"],
            ["Asha Rao", f"Up to {asha_shares} Equity Shares", "May 1, 2026"],
            ["Example India", "Up to 300,000 Equity Shares", "May 1, 2026"],
            ["Ravi Menon", "Up to 100,000 Equity Shares", "May 2, 2026"],
        ),
    ]


RISKS_1: list[Item] = [
    line("SECTION II - RISK FACTORS"),
    line("Internal Risk Factors"),
    row(
        (40, "1."), (76, "We depend on a few customers for most of our revenue, and losing any of")
    ),
    row((76, "them could hurt our business.")),
    line("Body text that explains the first risk in detail."),
    row((40, "1."), (76, "A numbered note inside the body, not a heading.")),
    row((40, "2."), (76, "Our suppliers are concentrated.")),
    line("More body text at the margin."),
]
RISKS_2: list[Item] = [
    line("External Risk Factors"),
    row((40, "3."), (76, "Changes in law may affect us.")),
]

TITLES = (
    "COVER",
    "CAPITAL STRUCTURE",
    "OBJECTS OF THE OFFER",
    "SUMMARY OF CONTINGENT LIABILITIES",
    "GENERAL INFORMATION",
    "SECTION VIII - OTHER REGULATORY AND STATUTORY DISCLOSURES",
    "SECTION II - RISK FACTORS",
)


def extract(asha_shares: str = "600,000") -> ExtractionOutput:
    pages = [COVER, CAPITAL, OBJECTS, CONTINGENT, BOARD, authority(asha_shares), RISKS_1, RISKS_2]
    sections: list[dict[str, Any]] = [
        {"level": 2, "title": t, "start_page": n, "end_page": n}
        for n, t in enumerate(TITLES, start=1)
    ]
    sections[-1]["end_page"] = 8  # the risk factors run over two pages
    return RhpExtractor().extract(context(layout_pdf(pages), sections=sections))


def all_of(out: ExtractionOutput, key: str) -> list[Candidate]:
    return [c for c in out.candidates if c.field_key == key]


def one(out: ExtractionOutput, key: str) -> Candidate:
    found = all_of(out, key)
    assert len(found) == 1, f"{key}: {found}"
    return found[0]


def by_entity(out: ExtractionOutput, key: str) -> dict[str | None, Candidate]:
    return {c.entity: c for c in all_of(out, key)}


# --------------------------------------------------------------------------- sellers


def test_full_seller_list_adds_sellers_the_cover_leaves_out_without_double_counting() -> None:
    out = extract()
    shares = by_entity(out, "issue.selling_shareholder_shares")
    # Asha Rao is on both lists with the same count; "Example India" is the cover's
    # "Example Holdings Private Limited" (same unique count); Ravi Menon is only in the full list.
    assert set(shares) == {"Asha Rao", "Example Holdings Private Limited", "Ravi Menon"}
    assert sum(c.value for c in shares.values()) == D("1000000")  # type: ignore[misc]
    assert shares["Ravi Menon"].evidence.page == 6
    assert any(n.kind == "matched" and "Example India" in n.message for n in out.notes)
    # The new seller's cost of acquisition comes from the Capital Structure table.
    waca = by_entity(out, "issue.selling_shareholder_waca")
    assert waca["Ravi Menon"].value == D("45.20") and waca["Ravi Menon"].evidence.page == 2
    assert waca["Asha Rao"].evidence.page == 1  # already on the cover: not read again


def test_cover_sellers_are_read_when_ruled_table_detection_misses_the_table() -> None:
    ctx = context(layout_pdf([COVER]))
    ctx.ruled_tables = lambda _number: []  # type: ignore[method-assign]

    out = RhpExtractor().extract(ctx)
    shares = by_entity(out, "issue.selling_shareholder_shares")
    assert {name: candidate.value for name, candidate in shares.items()} == {
        "Asha Rao": D("600000"),
        "Example Holdings Private Limited": D("300000"),
    }
    assert all(candidate.evidence.page == 1 for candidate in shares.values())
    waca = by_entity(out, "issue.selling_shareholder_waca")
    assert {name: candidate.value for name, candidate in waca.items()} == {
        "Asha Rao": D("10.50"),
        "Example Holdings Private Limited": D("0"),
    }
    assert waca["Asha Rao"].evidence.page == 1


def test_a_seller_whose_count_differs_between_lists_is_stated_twice_so_it_is_flagged() -> None:
    out = extract(asha_shares="650,000")
    asha = [c for c in all_of(out, "issue.selling_shareholder_shares") if c.entity == "Asha Rao"]
    assert sorted(c.value for c in asha) == [D("600000"), D("650000")]  # type: ignore[type-var]


# --------------------------------------------------------------------------- objects, lock-in


def test_objects_sentence_and_blank_offer_expenses() -> None:
    out = extract()
    objects = one(out, "issue.objects").value
    assert isinstance(objects, str)
    assert objects.startswith("The objects of the Offer are to achieve the benefits of listing")
    assert objects.endswith("million.")  # one sentence, not the paragraph
    expenses = one(out, "issue.offer_expenses")
    assert expenses.status == ValidationStatus.PLACEHOLDER and expenses.value is None


def test_lockin_periods_are_read_as_numbers_with_their_units() -> None:
    out = extract()
    assert one(out, "lockin.promoter_contribution_pct").value == D("20")
    months = one(out, "lockin.promoter_contribution_months")
    assert months.value == D("18") and months.unit == Unit.MONTHS and months.raw == "eighteen"
    assert one(out, "lockin.promoter_excess_months").value == D("6")
    assert one(out, "lockin.pre_offer_others_months").value == D("6")
    assert one(out, "lockin.anchor_first_half_days").value == D("90")
    assert one(out, "lockin.anchor_second_half_days").value == D("30")


# --------------------------------------------------------------------------- contingent liabilities


def test_contingent_liabilities_disputed_dues_and_commitments_carry_unit_and_date() -> None:
    out = extract()
    total = one(out, "contingent.total")
    assert total.value == D("150.75") and total.unit == Unit.INR_MILLION
    assert total.period is not None and total.period.label == "AS_AT_2026-06-30"
    items = by_entity(out, "contingent.item")
    assert {k: v.value for k, v in items.items()} == {
        "Bank Guarantee": D("120.50"),
        "Claims not acknowledged as debt": D("30.25"),
    }
    dues = one(out, "contingent.disputed_dues")
    assert dues.entity == "Income Tax Act, 1961 (FY 2022)" and dues.value == D("4.10")
    assert dues.details["forum"] == "CIT (Appeals)"
    assert one(out, "contingent.capital_commitments").value == D("12.00")
    assert one(out, "contingent.other_commitments").value == D("40.00")


# --------------------------------------------------------------------------- the board


def test_directors_are_read_without_their_home_addresses() -> None:
    out = extract()
    roles = by_entity(out, "director.designation")
    assert {k: v.value for k, v in roles.items()} == {
        "Asha Rao": "Managing Director",
        "Kiran Shah": "Independent Director",  # footnote marker dropped
    }
    assert by_entity(out, "director.din")["Kiran Shah"].value == "07654321"
    for c in all_of(out, "director.designation") + all_of(out, "director.din"):
        assert "Road" not in c.evidence.text and "Street" not in c.evidence.text


# --------------------------------------------------------------------------- risk factors


def test_risk_factor_headings_in_sequence_with_their_category() -> None:
    out = extract()
    risks = all_of(out, "risk.factor")
    assert [c.details["number"] for c in risks] == [1, 2, 3]  # the "1." note in the body is skipped
    assert risks[0].value == (
        "We depend on a few customers for most of our revenue, and losing any of "
        "them could hurt our business."
    )  # the wrapped line joined; the body text below it left out
    assert risks[1].value == "Our suppliers are concentrated."
    assert [c.details["category"] for c in risks] == [
        "Internal Risk Factors",
        "Internal Risk Factors",
        "External Risk Factors",
    ]
    assert risks[2].evidence.page == 8
