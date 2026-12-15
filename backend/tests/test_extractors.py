"""Each extractor on a synthetic document that reproduces its real layout (fake values)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.extraction.base import Emitter, ExtractorBug
from app.extraction.extractors.ad import PriceBandAdExtractor
from app.extraction.extractors.cme import CmeExtractor
from app.extraction.extractors.nse import NseExtractor
from app.extraction.extractors.policy import PolicyExtractor
from app.extraction.extractors.rating import RatingExtractor
from app.extraction.extractors.rhp import RhpExtractor
from app.extraction.pages import EvidenceRef
from app.extraction.slides import SlideContext, UnsafePresentation
from app.extraction.units import Unit
from app.ingestion.printed_toc import printed_toc_sections
from app.models import DocumentType, ExtractionMethod, ValidationStatus
from tests.kit import context, ocr_context, pptx_bytes, text_pdf

D = Decimal


def by_key(output, key):  # type: ignore[no-untyped-def]
    return [c for c in output.candidates if c.field_key == key]


def one(output, key):  # type: ignore[no-untyped-def]
    found = by_key(output, key)
    assert len(found) == 1, f"{key}: expected one candidate, got {len(found)}"
    return found[0]


# --------------------------------------------------------------------------- rating


RATING_PAGE = [
    "10/16/26, 2:15 PM Rating Rationale",
    "Rating Rationale",
    "August 14, 2026 | Mumbai",
    "Example Optics Limited",
    "'Crisil BBB / Stable / Crisil A3 ' assigned to Bank Debt",
    "Total Bank Loan Facilities Rated Rs.250 Crore Regulator Of",
    "Long Term Rating Crisil BBB/Stable (Assigned) RBI",
    "Short Term Rating Crisil A3 (Assigned) RBI",
]


def test_rating_extractor_reads_grade_outlook_date_and_amount() -> None:
    out = RatingExtractor().extract(context(text_pdf([RATING_PAGE])))
    assert one(out, "rating.agency").value == "Crisil"
    assert one(out, "rating.long_term").value == "BBB"
    assert one(out, "rating.outlook").value == "Stable"
    assert one(out, "rating.short_term").value == "A3"
    assert one(out, "rating.date").value == dt.date(2026, 8, 14)  # not the print-out date
    facility = one(out, "rating.facility_amount")
    assert facility.value == D("250") and facility.unit == Unit.INR_CRORE
    assert one(out, "snapshot.retrieved_at").value == dt.datetime(2026, 10, 16, 14, 15)
    assert all(
        c.evidence.page == 1 and c.evidence.bbox[2] > c.evidence.bbox[0] for c in out.candidates
    )


def test_rating_with_an_unknown_grade_is_flagged_for_review_not_trusted() -> None:
    page = [line.replace("BBB/Stable", "BBX/Stable") for line in RATING_PAGE]
    # "BBX" is not matched by the grade pattern at all, so it is reported as not found.
    out = RatingExtractor().extract(context(text_pdf([page])))
    assert not by_key(out, "rating.long_term")
    assert any(n.field_key == "rating.long_term" for n in out.notes)


def test_rating_that_is_not_a_rating_document_yields_nothing_and_says_so() -> None:
    out = RatingExtractor().extract(context(text_pdf([["Just a letter about lunch."]])))
    assert out.candidates == []
    assert {n.field_key for n in out.notes} >= {"rating.long_term", "rating.date"}


# --------------------------------------------------------------------------- NSE


NSE_PAGE = [
    "National Stock Exchange of India Limited",
    "Security Parameters - Example Optics Limited - EQ (Mainboard) IPO",
    "Company Name Example Optics Limited",
    "Issue size Initial Public Offer comprising of Offer for Sale of up to 1,000,000",
    "Equity Shares (including Employee Reservation Portion of up to",
    "10,000 Equity Shares and Anchor reservation portion of",
    "300,000 Equity Shares)",
    "Face Value Rs. 10 per Equity Share",
    "Price Range Rs. 100 to Rs. 105 per Equity Share",
    "Discount Rs. 5 per Equity Share offered to Eligible Employees",
    "Lot size 140 Equity shares and in multiples thereof",
    "Minimum Order Size 140 Equity Shares",
    "Tick size Re.1",
    "Book Running Lead Managers Alpha Capital Limited and Beta Securities Limited",
    "Registrar to Issue Gamma Registrars Limited",
    "Issue Period 12-Oct-2026 to 14-Oct-2026",
]


def test_nse_extractor_reads_the_parameters_sheet() -> None:
    out = NseExtractor().extract(context(text_pdf([NSE_PAGE])))
    assert one(out, "issue.ofs_shares").value == D("1000000")
    assert one(out, "issue.employee_reservation_shares").value == D("10000")
    assert one(out, "issue.anchor_shares").value == D("300000")
    assert one(out, "issue.price_band_low").value == D("100")
    assert one(out, "issue.price_band_high").value == D("105")
    assert one(out, "issue.employee_discount").value == D("5")
    assert one(out, "issue.lot_size").value == D("140")
    assert one(out, "issue.date_open").value == dt.date(2026, 10, 12)
    assert one(out, "issue.date_close").value == dt.date(2026, 10, 14)
    assert sorted(c.value for c in by_key(out, "issue.lead_managers")) == [
        "Alpha Capital Limited",
        "Beta Securities Limited",
    ]
    assert one(out, "issue.registrar").value == "Gamma Registrars Limited"


def test_nse_scrambled_sentences_are_left_out_not_guessed() -> None:
    scrambled = [
        line.replace("Anchor reservation portion of", "Anchor Market Turnover") for line in NSE_PAGE
    ]
    out = NseExtractor().extract(context(text_pdf([scrambled])))
    assert not by_key(out, "issue.anchor_shares")
    assert any(n.field_key == "issue.anchor_shares" for n in out.notes)


# --------------------------------------------------------------------------- price-band ad (OCR)


AD_PAGE = [
    "EXAMPLE OPTICS LIMITED",
    "(TO BE LISTED ON THE MAIN BOARD OF BSE AND NSE)",
    "Corporate Identity Number: U12345KA2001PLC012345",
    "OUR PROMOTERS: ASHA RAO AND BIJU NAIR",
    "INITIAL PUBLIC OFFER OF UP TO 1,000,000 EQUITY SHARES OF FACE VALUE OF 10 EACH",
    "PRICE BAND: 100.00 TO 105.00 PER EQUITY SHARE BEARING FACE VALUE OF 10 EACH.",
    "BIDS CAN BE MADE FOR A MINIMUM OF 140 EQUITY SHARES OF FACE VALUE OF 10 EACH",
    "THE PRICE TO EARNINGS (P/E RATIO) BASED ON DILUTED EPS FOR FISCAL 2026 FOR THE COMPANY AT THE UPPER END OF THE PRICE BAND IS 21.00",
    "TIMES AND AT THE LOWER END OF THE PRICE BAND IS 20.00 TIMES AS COMPARED TO THE AVERAGE INDUSTRY PEER GROUP P/E RATIO OF 30.00 TIMES.",
    "WEIGHTED AVERAGE RETURN ON NET WORTH FOR LAST THREE FISCAL YEARS IS 12.50%",
    "Offer for Sale 1,000,000 100.00* 1,000,000 105.00",
    "Post-Offer market capitalization of the Company 5,000,000 500.00 5,000,000 525.00",
    "ANCHOR INVESTOR BIDDING DATE : MONDAY, OCTOBER 12, 2026",
    "BID/OFFER OPENS ON : TUESDAY, OCTOBER 13, 2026",
    "BID/OFFER CLOSES ON : THURSDAY, OCTOBER 15, 2026",
    "Asha Rao Promoter Selling Shareholder Up to 600,000 Equity Shares of face value of 10 each aggregating to [] million Nil",
    "Fund One LLC Investor Selling Shareholder Up to 400,000 Equity Shares of face value of 10 each aggregating to [] million Ni^",
    "details of our revenue from operations for the periods indicated",
    "ended June 30, 2026 Three month period Fiscal 2026 Fiscal 2025 Fiscal 2024",
    "Particulars",
    "Amount Percentage of Amount Percentage of Amount Percentage of Amount Percentage of",
    "Revenue from operations 10.00 NA 100.00 (5.00) 105.00 10.00 95.00 NA",
]


def test_ad_extractor_reads_terms_dates_valuation_and_sellers_from_ocr() -> None:
    out = PriceBandAdExtractor().extract(ocr_context([AD_PAGE]))
    assert one(out, "issue.price_band_low").value == D("100.00")
    assert one(out, "issue.price_band_high").value == D("105.00")
    assert one(out, "issue.lot_size").value == D("140")
    assert one(out, "valuation.pe_cap_reported").value == D("21.00")
    assert one(out, "valuation.pe_floor_reported").value == D("20.00")
    assert one(out, "issue.date_open").value == dt.date(2026, 10, 13)
    assert one(out, "issuer.name").value == "EXAMPLE OPTICS LIMITED"
    assert one(out, "issuer.cin").value == "U12345KA2001PLC012345"
    assert sorted(c.value for c in by_key(out, "issuer.promoters")) == ["ASHA RAO", "BIJU NAIR"]
    assert sorted(c.value for c in by_key(out, "issue.listing_exchanges")) == ["BSE", "NSE"]
    size = one(out, "issue.offer_size_cap")
    assert size.value == D("105.00") and size.unit == Unit.INR_MILLION
    assert size.normalized()[0] == D("10.500")  # million -> crore, exactly


def test_ad_sellers_keep_their_shares_even_when_the_cost_cell_is_unreadable() -> None:
    out = PriceBandAdExtractor().extract(ocr_context([AD_PAGE]))
    shares = {c.entity: c.value for c in by_key(out, "issue.selling_shareholder_shares")}
    assert shares == {"Asha Rao": D("600000"), "Fund One LLC": D("400000")}
    costs = {c.entity: c.value for c in by_key(out, "issue.selling_shareholder_waca")}
    assert costs == {"Asha Rao": D("0")}  # "Nil" is a real zero; "Ni^" is noted, not guessed
    assert any("Fund One LLC" in n.message for n in out.notes)


def test_ad_revenue_row_maps_amounts_to_stub_and_fiscal_years() -> None:
    out = PriceBandAdExtractor().extract(ocr_context([AD_PAGE]))
    revenue = {c.period.label: c.value for c in by_key(out, "fin.revenue_from_operations")}  # type: ignore[union-attr]
    assert revenue == {
        "3M_to_2026-06-30": D("10.00"),
        "FY2026": D("100.00"),
        "FY2025": D("105.00"),
        "FY2024": D("95.00"),
    }


def test_ad_evidence_reuses_the_ocr_line_and_carries_its_confidence() -> None:
    out = PriceBandAdExtractor().extract(ocr_context([AD_PAGE]))
    price = one(out, "issue.price_band_high")
    assert price.evidence.existing_id and price.evidence.existing_id.startswith("ev_1_")
    assert price.evidence.confidence == pytest.approx(0.98)
    assert price.evidence.method == ExtractionMethod.OCR


# --------------------------------------------------------------------------- policy (draft rules)


POLICY_PAGES = [
    [
        "vi. Equity - IPO/FPO/OFS/QIB",
        "Internal Limit:",
        "Maximum subscription limit of 12% of Bank's Net Worth as per previous audited",
        "Balance Sheet for Equity IPO investments, out of which a maximum subscription limit",
        "of 6% of Net Worth for any Single IPO/FPO/OFS/QIB.",
        'Rating Issuer\'s long-term rating should be minimum "BBB" with stable outlook',
        "post-Issue Market Minimum Rs 1500 crores",
        "Investee organization must be profitable from last 3 years(excluding Tech led",
        "companies with profitability of atleast 2 years).",
        "The company should have at least 12% free float post IPO excluding promoters",
        "Post IPO the holding of the bank should be less than 2% in any company.",
        "the concentration to any industry or group should not be more than Rs 40 Crores in terms of allotment.",
    ],
    [
        "vii. Equity Primary Issuance - SME IPO/FPO/OFS/QIB",
        "Maximum subscription limit of 1.5% of Bank's Net Worth as per previous audited",
        "Investee organization must be profitable from last 2 years",
        "The company should have at least 20% free float post IPO",
        "Post IPO the holding of the bank should be less than 5% in any company.",
        "III. Portfolio wise Risk Limits",
    ],
]


def test_policy_clauses_become_draft_candidates_scoped_to_mainboard_or_sme() -> None:
    out = PolicyExtractor().extract(ocr_context(POLICY_PAGES))
    get = lambda key: one(out, key).value  # noqa: E731
    assert get("policy.mainboard.rating_min") == "BBB"
    assert get("policy.mainboard.rating_outlook") == "Stable"
    assert get("policy.mainboard.post_issue_mcap_min") == D("1500")
    assert get("policy.mainboard.profit_years") == D("3") and get(
        "policy.mainboard.profit_years_tech"
    ) == D("2")
    assert get("policy.mainboard.free_float_min_pct") == D("12")
    assert get("policy.mainboard.bank_holding_max_pct") == D("2")
    assert get("policy.mainboard.concentration_max") == D("40")
    assert get("policy.mainboard.limit_total_pct_networth") == D("12")
    assert get("policy.mainboard.limit_single_pct_networth") == D("6")
    # The same wording in the SME section reads differently there.
    assert get("policy.sme.profit_years") == D("2")
    assert get("policy.sme.free_float_min_pct") == D("20")
    assert get("policy.sme.bank_holding_max_pct") == D("5")
    assert get("policy.sme.limit_pct_networth") == D("1.5")


def test_every_policy_reading_is_a_draft_that_needs_authorised_validation() -> None:
    out = PolicyExtractor().extract(ocr_context(POLICY_PAGES))
    assert out.candidates
    for candidate in out.candidates:
        assert candidate.status == ValidationStatus.NEEDS_REVIEW
        assert candidate.details["draft"] is True
        assert candidate.details["requires_authorised_validation"] is True
        assert candidate.details["clause_text"]


def test_policy_stop_loss_is_read_with_its_basis() -> None:
    page = [
        "VI. Stop Loss Limits",
        "Equity-IPO Mainline / SME Equity Stop Loss 8% from Acquisition Price",
    ]
    out = PolicyExtractor().extract(ocr_context([page]))
    assert one(out, "policy.stop_loss.pct").value == D("8")
    assert one(out, "policy.stop_loss.basis").value == "Acquisition Price"


# --------------------------------------------------------------------------- exposure deck


def test_cme_extractor_reads_exposure_limits_and_utilisation_from_a_deck() -> None:
    deck = pptx_bytes(
        ["-Exposure as on September 30, 2026 500.25 Crore"],
        table=[
            [
                "S. No.",
                "Exposure Details/ Remarks",
                "Limits (Regulatory)",
                "Limits (Internal)",
                "Limit Utilization Status",
            ],
            [
                "1",
                "Capital Market Exposure",
                "40% of net worth",
                "12% of net worth",
                "3.50% of net worth",
            ],
        ],
    )
    slides = SlideContext.from_bytes(deck, filename="cme.pptx", document_sha256="0" * 64)
    out = CmeExtractor().extract(slides)
    assert one(out, "exposure.capital_market_total").value == D("500.25")
    assert one(out, "exposure.as_of").value == dt.date(2026, 9, 30)
    assert one(out, "exposure.limit_regulatory_pct_networth").value == D("40")
    assert one(out, "exposure.limit_internal_pct_networth").value == D("12")
    assert one(out, "exposure.utilisation_pct_networth").value == D("3.50")
    # Evidence points at the cell's position on the slide, in points.
    assert one(out, "exposure.limit_internal_pct_networth").evidence.bbox[0] > 0


def test_a_deck_that_declares_entities_is_refused() -> None:
    evil = pptx_bytes(["x"], slide_prefix='<!DOCTYPE x [<!ENTITY a "b">]>')
    with pytest.raises(UnsafePresentation):
        SlideContext.from_bytes(evil, filename="evil.pptx", document_sha256="0" * 64)


# --------------------------------------------------------------------------- printed contents


def test_chapters_are_read_from_a_printed_contents_page() -> None:
    toc = ["TABLE OF CONTENTS"] + [
        f"SECTION {r} - PART {r} " + "." * 40 + f" {n}"
        for r, n in zip("IIIIVVVI", (1, 2, 3, 4, 5, 6, 7, 8), strict=False)
    ]
    toc[2] = "THE OFFER " + "." * 40 + " 2"
    pages = [toc, *([f"{n}", f"body of printed page {n}"] for n in range(1, 9))]
    import pymupdf

    sections = printed_toc_sections(pymupdf.open(stream=text_pdf(pages), filetype="pdf"))
    assert sections, "the contents page should be recognised"
    offer = next(s for s in sections if s["title"] == "THE OFFER")
    assert offer["level"] == 2 and offer["start_page"] == 3  # printed page 2 is physical page 3


# --------------------------------------------------------------------------- RHP


def rhp_pages() -> list[list[str]]:
    cover = [
        "RED HERRING PROSPECTUS",
        "Dated October 10, 2026",
        "EXAMPLE OPTICS LIMITED",
        "CORPORATE IDENTITY NUMBER: U12345KA2001PLC012345",
        "OUR PROMOTERS: ASHA RAO AND BIJU NAIR",
        "INITIAL PUBLIC OFFER OF UP TO 1,000,000 EQUITY SHARES OF FACE VALUE OF Rs10 EACH",
        "Anchor Investor Bidding Date Monday, October 12, 2026",
        "Bid/Offer opens on Tuesday, October 13, 2026",
        "Bid/Offer closes on Thursday, October 15, 2026",
    ]
    offer = [
        "THE OFFER",
        "Offer for Sale Up to 1,000,000 Equity Shares of face value of Rs10 each",
        "Equity Shares outstanding prior to and after the Offer (as at the date of this RHP)",
        "5,000,000 Equity Shares bearing face value Rs10 each",
        "Our Company will not receive any portion of the proceeds from the Offer",
    ]
    return [cover, offer]


def test_rhp_extractor_reads_cover_offer_terms_and_placeholders() -> None:
    sections = [{"level": 2, "title": "THE OFFER", "start_page": 2, "end_page": 2}]
    out = RhpExtractor().extract(context(text_pdf(rhp_pages()), sections=sections))
    assert one(out, "issue.rhp_date").value == dt.date(2026, 10, 10)
    assert one(out, "issuer.cin").value == "U12345KA2001PLC012345"
    assert one(out, "issue.total_shares").value == D("1000000")
    assert one(out, "issue.date_open").value == dt.date(2026, 10, 13)
    assert one(out, "issue.ofs_shares").value == D("1000000")
    assert one(out, "capital.pre_offer_shares").value == D("5000000")
    assert one(out, "capital.post_offer_shares").value == D("5000000")
    fresh = one(out, "issue.fresh_issue_shares")
    assert fresh.value == D("0") and fresh.details["derived"] is True  # sale-only: no proceeds


def test_rhp_blank_price_band_is_a_placeholder_not_a_value() -> None:
    pages = [
        *rhp_pages(),
        ["BASIS FOR OFFER PRICE", "Price Band of Rs [●] to Rs [●] per Equity Share"],
    ]
    sections = [{"level": 2, "title": "BASIS FOR OFFER PRICE", "start_page": 3, "end_page": 3}]
    out = RhpExtractor().extract(context(text_pdf(pages), sections=sections))
    low = one(out, "issue.price_band_low")
    assert low.status == ValidationStatus.PLACEHOLDER and low.value is None
    assert "blank" in low.details["reason"]


# --------------------------------------------------------------------------- the catalogue guards every extractor


def test_the_emitter_refuses_a_value_the_catalogue_says_is_impossible() -> None:
    em = Emitter("test", DocumentType.RHP)
    ref = EvidenceRef(1, (0.0, 0.0, 1.0, 1.0), "x", ExtractionMethod.NATIVE_TEXT)
    from app.extraction.numbers import parse_cell

    price = parse_cell("700")
    assert price is not None
    with pytest.raises(ExtractorBug):  # a price is not in crore
        em.number("issue.price_band_high", price, Unit.INR_CRORE, ref)
    with pytest.raises(ExtractorBug):  # revenue needs a period
        em.number("fin.revenue_from_operations", price, Unit.INR_MILLION, ref)
    with pytest.raises(ExtractorBug):  # nobody told us who this peer is
        em.number("peer.pe", price, Unit.TIMES, ref)
    with pytest.raises(ExtractorBug):  # the RHP is not a source for the rating
        Emitter("test", DocumentType.RHP).text("rating.agency", "Crisil", ref)
