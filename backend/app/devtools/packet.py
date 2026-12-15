"""A complete SYNTHETIC appraisal packet: one document of every type the extractors read.

    python -m app.devtools.packet ../fixtures/synthetic/packet

NOT TONBO DATA. Every value is invented, every page carries a SYNTHETIC banner, and the issuer
("Example Optics Limited") does not exist. The layouts follow the shapes the extractors were
built for (cover, chapters with bookmarks, ruled tables, statement tables with stacked headers,
scanned pages, a slide deck), so the whole path can be run and measured end to end:

    rhp.pdf                    native text, 10 pages, bookmarks, ruled and statement tables
    price_band_ad.pdf          a scanned (image-only) advertisement with a redaction box
    nse_parameters.pdf         the exchange's issue-parameters sheet
    anchor_allocation.pdf      the anchor allocation letter with ruled investor tables
    rating_rationale.pdf       a rating rationale, as printed from the agency's site
    investment_policy.pdf      a scanned (image-only) policy extract with draft rule clauses
    cme_exposure.pptx          the capital-market exposure deck

The answer key (`labels/gold_packet.json`) is written from the TRUTH constants below, which are
what the documents were generated from. It is never derived from extraction output, and
extraction never reads it. Output is byte-for-byte identical on every run.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf

LABEL = "SYNTHETIC TEST DOCUMENT - NOT TONBO DATA - FOR SOFTWARE TESTING ONLY"
_FIXED_DATE = "D:20261201000000+05'30'"
_A4 = (595.0, 842.0)
_FONT = "helv"

# --------------------------------------------------------------------------- the truth

ISSUER = "Example Optics Limited"
CIN = "U12345KA2001PLC012345"
FACE_VALUE = 10
PRICE_LOW, PRICE_HIGH = 100, 105
LOT = 140
PRE_SHARES = 5_000_000  # the offer is sale-only: pre = post
OFS_SHARES = 1_000_000
EMPLOYEE_SHARES = 10_000
ANCHOR_SHARES = 300_000
PROMOTER_SHARES, PUBLIC_SHARES = 3_600_000, 1_400_000
SELLERS = (("Asha Rao", 600_000, "10.50"), ("Example Holdings Private Limited", 400_000, "25.00"))
# Restated consolidated statement of profit and loss, INR million: stub, FY2026, FY2025, FY2024.
# Total income - total expenses = profit before tax; profit before tax - current tax = PAT.
PNL = {
    "Revenue from Operations": ("10.00", "100.00", "105.00", "95.00"),
    "Other Income": ("0.50", "2.00", "1.50", "1.00"),
    "Total Income": ("10.50", "102.00", "106.50", "96.00"),
    "Finance Costs": ("0.20", "1.00", "1.20", "1.10"),
    "Depreciation and Amortisation Expense": ("0.30", "1.50", "1.40", "1.30"),
    "Total expenses": ("6.50", "68.60", "66.50", "69.30"),
    "Restated Profit before tax": ("4.00", "33.40", "40.00", "26.70"),
    "Current tax": ("1.00", "8.40", "10.00", "6.70"),
    "Restated Profit for the year, net of Tax": ("3.00", "25.00", "30.00", "20.00"),
    "Basic earnings per share (Rs)": ("0.60", "5.00", "6.00", "4.00"),
    "Diluted earnings per share (Rs)": ("0.60", "5.00", "6.00", "4.00"),
}
# Restated consolidated statement of assets and liabilities, INR million, as at each date.
BALANCE = {
    "Equity Share Capital": ("50.00", "50.00", "50.00", "50.00"),
    "Other Equity": ("150.00", "147.00", "122.00", "92.00"),
    "Total Equity": ("200.00", "197.00", "172.00", "142.00"),
    "Long Term Borrowings": ("20.00", "21.00", "22.00", "25.00"),
    "Short Term Borrowings": ("10.00", "12.00", "8.00", "6.00"),
    "Total Liabilities": ("80.00", "83.00", "78.00", "70.00"),
    "Cash and Bank Balances": ("30.00", "28.00", "25.00", "15.00"),
    "Total Assets": ("280.00", "280.00", "250.00", "212.00"),
}
CASH_FLOW = {"Net Cash from Operating Activities": ("2.00", "20.00", "25.00", "15.00")}
PERIODS = ("3M_to_2026-06-30", "FY2026", "FY2025", "FY2024")
AS_AT = ("AS_AT_2026-06-30", "AS_AT_2026-03-31", "AS_AT_2025-03-31", "AS_AT_2024-03-31")
ANCHOR_INVESTORS = (  # name, shares, % of anchor portion
    ("Alpha Mutual Fund", 100_000, "33.33"),
    ("Beta Mutual Fund", 50_000, "16.67"),
    ("Gamma Life Insurance", 150_000, "50.00"),
)


def _inr(n: int) -> str:
    return f"{n:,}"


def _crore_from_million(text: str) -> str:
    return str((Decimal(text) / 10).normalize()) if Decimal(text) else "0"


# --------------------------------------------------------------------------- layout helpers


@dataclass
class _Cursor:
    page: pymupdf.Page
    y: float = 60.0

    def line(self, text: str, *, x: float = 40.0, size: float = 9.0, step: float = 12.0) -> None:
        self.page.insert_text((x, self.y), text, fontsize=size, fontname=_FONT)
        self.y += step

    def lines(self, texts: list[str], **kwargs: Any) -> None:
        for text in texts:
            self.line(text, **kwargs)

    def gap(self, points: float = 8.0) -> None:
        self.y += points

    def table(self, rows: list[list[str]], *, height: float = 16.0, size: float = 6.5) -> None:
        """A ruled table: every cell boxed, columns of equal width."""
        left, width = 40.0, 515.0
        col = width / len(rows[0])
        self.y += 6
        for r, row in enumerate(rows):
            top = self.y + r * height
            for c, text in enumerate(row):
                rect = pymupdf.Rect(left + c * col, top, left + (c + 1) * col, top + height)
                self.page.draw_rect(rect, color=(0, 0, 0), width=0.6)
                self.page.insert_text(
                    (rect.x0 + 2, rect.y1 - 5), text, fontsize=size, fontname=_FONT
                )
        self.y += len(rows) * height + 40

    def statement(
        self,
        title: str,
        unit: str,
        header: list[tuple[str, float]],
        body: Mapping[str, Sequence[str]],
    ) -> None:
        """A financial statement: a label column and right-aligned period columns."""
        columns = (380.0, 428.0, 476.0, 524.0)
        self.line(title)
        self.line(unit)
        top = self.y + 6
        self.page.insert_text((50, top), "Particulars", fontsize=9, fontname=_FONT)
        for text, x in header:
            for i, part in enumerate(text.split("\n")):
                self.page.insert_text((x, top + i * 10), part, fontsize=9, fontname=_FONT)
        y = top + 40
        for label, values in body.items():
            self.page.insert_text((50, y), label, fontsize=9, fontname=_FONT)
            for value, right in zip(values, columns, strict=True):
                width = pymupdf.get_text_length(value, _FONT, 9)
                self.page.insert_text((right - width, y), value, fontsize=9, fontname=_FONT)
            y += 12
        self.y = y + 30


def _banner(page: pymupdf.Page) -> None:
    page.insert_text((40, page.rect.height - 14), LABEL, fontsize=6, color=(0.6, 0, 0))


def _finish(doc: pymupdf.Document, title: str) -> bytes:
    doc.set_metadata(
        {
            "title": title,
            "author": "AURIS synthetic packet generator",
            "subject": LABEL,
            "creator": "AURIS",
            "producer": "AURIS",
            "creationDate": _FIXED_DATE,
            "modDate": _FIXED_DATE,
        }
    )
    data: bytes = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    return data


def _scan(
    lines: list[str],
    *,
    redact_line: int | None = None,
    width: float = _A4[0],
    height: float = _A4[1],
) -> bytes:
    """An image-only page with `lines` on it, as a scanner would produce it."""
    scratch = pymupdf.open()
    source = scratch.new_page(width=width, height=height)
    source.insert_text((30, 24), LABEL, fontsize=7)
    y = 50.0
    rects: list[pymupdf.Rect] = []
    for line in lines:
        source.insert_text((30, y), line, fontsize=8.5, fontname=_FONT)
        width = pymupdf.get_text_length(line, _FONT, 8.5)
        rects.append(pymupdf.Rect(28, y - 9, 32 + width, y + 3))
        y += 17
    if redact_line is not None:
        box = rects[redact_line]
        source.draw_rect(
            pymupdf.Rect(box.x0 + 120, box.y0, box.x1, box.y1), color=(0, 0, 0), fill=(0, 0, 0)
        )
    pix = source.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY, alpha=False)
    doc = pymupdf.open()
    page = doc.new_page(width=source.rect.width, height=source.rect.height)
    page.insert_image(page.rect, stream=pix.tobytes("png"))
    scratch.close()
    return _finish(doc, "Synthetic scanned document")


# --------------------------------------------------------------------------- RHP

_RHP_CHAPTERS = (
    (1, "RED HERRING PROSPECTUS"),
    (2, "SECTION II - RISK FACTORS"),
    (3, "GENERAL INFORMATION"),
    (4, "THE OFFER"),
    (5, "CAPITAL STRUCTURE"),
    (6, "OBJECTS OF THE OFFER"),
    (7, "SUMMARY FINANCIAL INFORMATION"),
    (8, "BASIS FOR OFFER PRICE"),
    (9, "SUMMARY OF CONTINGENT LIABILITIES"),
    (10, "SECTION VIII - OTHER REGULATORY AND STATUTORY DISCLOSURES"),
)
RHP_PAGE = {title: page for page, title in _RHP_CHAPTERS}


def build_rhp() -> bytes:
    doc = pymupdf.open()

    def next_page() -> _Cursor:
        # A page handle is only valid until the next page is added: write each in turn.
        cursor = _Cursor(doc.new_page(width=_A4[0], height=_A4[1]))
        _banner(cursor.page)
        return cursor

    cover = next_page()
    cover.lines(
        [
            "RED HERRING PROSPECTUS",
            "Dated October 5, 2026",
            "Please read Section 32 of the Companies Act, 2013",
            ISSUER.upper(),
            f"CORPORATE IDENTITY NUMBER: {CIN}",
            "Our Company was originally incorporated as a private limited company with a",
            "certificate of incorporation dated March 3, 2001 issued by the Registrar of Companies.",
            "Registered Office: 12 Lake Road, Pune 411001, Maharashtra, India Corporate Office:",
            "4 Hill Street, Mumbai 400001, Maharashtra, India",
            "OUR PROMOTERS: ASHA RAO AND BIJU NAIR",
            f"INITIAL PUBLIC OFFER OF UP TO {_inr(OFS_SHARES)} EQUITY SHARES OF FACE VALUE OF Rs{FACE_VALUE} EACH",
            f"THROUGH AN OFFER FOR SALE OF UP TO {_inr(OFS_SHARES)} EQUITY SHARES BY THE SELLING SHAREHOLDERS",
            "The Equity Shares are proposed to be listed on the Stock Exchanges, being BSE Limited",
            '("BSE") and National Stock Exchange of India Limited ("NSE").',
            "NAME AND LOGO OF THE BOOK RUNNING LEAD MANAGERS",
            "Alpha Capital Limited",
            "Beta Securities Limited",
            "REGISTRAR TO THE OFFER",
            "NAME OF THE REGISTRAR Gamma Registrars Limited",
            "Anchor Investor Bidding Date Monday, October 12, 2026",
            "Bid/Offer opens on Tuesday, October 13, 2026",
            "Bid/Offer closes on Thursday, October 15, 2026",
        ]
    )
    cover.table(
        [
            ["NAME", "TYPE", "SHARES OFFERED", "WACA (Rs)"],
            *[
                [name, kind, f"Up to {_inr(shares)} Equity Shares", waca]
                for (name, shares, waca), kind in zip(
                    SELLERS,
                    ("Promoter Selling Shareholder", "Investor Selling Shareholder"),
                    strict=True,
                )
            ],
        ]
    )

    risks = next_page()
    risks.line("SECTION II - RISK FACTORS")
    risks.line("Internal Risk Factors")
    risks.page.insert_text((40, risks.y), "1.", fontsize=9, fontname=_FONT)
    risks.line("We depend on a few defence customers for most of our revenue.", x=76)
    risks.line("Body text that explains the first risk in detail.")
    risks.page.insert_text((40, risks.y), "2.", fontsize=9, fontname=_FONT)
    risks.line("Our suppliers of imported sensors are concentrated.", x=76)
    risks.line("External Risk Factors")
    risks.page.insert_text((40, risks.y), "3.", fontsize=9, fontname=_FONT)
    risks.line("Changes in export-control law may affect us.", x=76)

    general = next_page()
    general.line("GENERAL INFORMATION")
    general.line("Board of Directors")
    general.table(
        [
            ["Name", "Designation", "DIN", "Address"],
            ["Asha Rao", "Managing Director", "01234567", "12 Lake Road, Pune"],
            ["Kiran Shah", "Independent Director", "07654321", "4 Hill Street, Mumbai"],
        ]
    )

    offer = next_page()
    offer.lines(
        [
            "THE OFFER",
            f"Offer for Sale Up to {_inr(OFS_SHARES)} Equity Shares of face value of Rs{FACE_VALUE} each",
            f"Employee Reservation Portion Up to {_inr(EMPLOYEE_SHARES)} Equity Shares",
            "Equity Shares outstanding prior to and after the Offer (as at the date of this RHP)",
            f"{_inr(PRE_SHARES)} Equity Shares bearing face value Rs{FACE_VALUE} each",
            "Our Company will not receive any portion of the proceeds from the Offer",
        ]
    )

    capital = next_page()
    capital.lines(
        [
            "CAPITAL STRUCTURE",
            "Shareholding pattern of our Company",
            f"(A) Promoters and Promoter Group 2 {_inr(PROMOTER_SHARES)} - - {_inr(PROMOTER_SHARES)} 72.00",
            f"(B) Public 15 {_inr(PUBLIC_SHARES)} - - {_inr(PUBLIC_SHARES)} 28.00",
            "Pursuant to Regulations 14 and 16 of the SEBI ICDR Regulations, an aggregate of 20% of",
            "the fully diluted post-Offer Equity Share capital of our Company held by our Promoters",
            "shall be considered as minimum promoters' contribution and locked-in for a period of",
            "eighteen months from the date of Allotment and the Equity Shares held by our Promoters",
            "in excess of Promoters' Contribution, shall be locked in for a period of six months,",
            "from the date of Allotment.",
            "The entire pre-Offer Equity Share capital of our Company held by persons other than our",
            "Promoters, shall, unless otherwise permitted, be locked in for a period of six months",
            "from the date of Allotment in the Offer.",
            "50% of the Equity Shares Allotted to Anchor Investors under the Anchor Investor Portion",
            "shall be locked-in for a period 90 days from the date of Allotment and the remaining 50%",
            "of the Equity Shares Allotted to Anchor Investors in the Anchor Investor Portion shall be",
            "locked-in for a period of 30 days from the date of Allotment.",
        ]
    )

    objects = next_page()
    objects.lines(
        [
            "OBJECTS OF THE OFFER",
            "The objects of the Offer are to achieve the benefits of listing the Equity Shares on the",
            f"Stock Exchanges and for the Offer for Sale of up to {_inr(OFS_SHARES)} Equity Shares aggregating",
            "to Rs [●] million. Each Selling Shareholder has authorised its participation.",
            "Offer-related Expenses",
            "The Offer expenses are estimated to be approximately Rs [●] million.",
        ]
    )

    financials = next_page()
    financials.line("SUMMARY FINANCIAL INFORMATION")
    financials.statement(
        "Summary of restated consolidated statement of profit and loss",
        "(in Rs. million, unless otherwise stated)",
        [
            ("For the period\nended June 30,\n2026", 330.0),
            ("For the year ended March 31,\n2026", 400.0),
            ("\n2025", 460.0),
            ("\n2024", 508.0),
        ],
        PNL,
    )
    financials.statement(
        "Summary of restated consolidated statement of assets and liabilities",
        "(in Rs. million)",
        [
            ("As at June 30,\n2026", 335.0),
            ("As at March 31,\n2026", 415.0),
            ("\n2025", 460.0),
            ("\n2024", 508.0),
        ],
        BALANCE,
    )
    financials.statement(
        "Summary of restated consolidated statement of cash flows",
        "(in Rs. million)",
        [
            ("For the period\nended June 30,\n2026", 330.0),
            ("For the year ended March 31,\n2026", 400.0),
            ("\n2025", 460.0),
            ("\n2024", 508.0),
        ],
        CASH_FLOW,
    )

    basis = next_page()
    basis.lines(
        [
            "BASIS FOR OFFER PRICE",
            "The Price Band of Rs [●] to Rs [●] per Equity Share will be decided by the Company.",
            "Among the listed industry peers, the highest P/E ratio is 40.00, the lowest P/E ratio is",
            "20.00 and the average P/E ratio is 30.00.",
        ]
    )
    basis.table(
        [
            ["Fiscal", "Basic EPS (Rs)", "Diluted EPS (Rs)", "Weight"],
            ["Fiscal 2026", "5.00", "5.00", "3"],
            ["Fiscal 2025", "6.00", "6.00", "2"],
            ["Fiscal 2024", "4.00", "4.00", "1"],
            ["Weighted average", "5.17", "5.17", ""],
        ]
    )
    basis.table(
        [
            ["Fiscal", "RoNW (%)", "Weight"],
            ["Fiscal 2026", "12.69", "3"],
            ["Fiscal 2025", "17.44", "2"],
            ["Fiscal 2024", "14.08", "1"],
            ["Weighted average", "12.50", ""],
        ]
    )

    contingent = next_page()
    contingent.line("SUMMARY OF CONTINGENT LIABILITIES")
    contingent.table(
        [
            ["(in Rs million)", "Particulars", "Amount as on June 30, 2026"],
            ["Bank Guarantee", "", "12.50"],
            ["Claims not acknowledged as debt", "", "3.25"],
            ["Total", "", "15.75"],
        ]
    )

    authority = next_page()
    authority.line("OTHER REGULATORY AND STATUTORY DISCLOSURES")
    authority.line("Authority for the Offer")
    authority.table(
        [
            ["Selling Shareholders", "Number of Offered Shares", "Date of consent letter"],
            *[
                [name, f"Up to {_inr(shares)} Equity Shares", "May 1, 2026"]
                for name, shares, _w in SELLERS
            ],
        ]
    )

    doc.set_toc([[1, title, page] for page, title in _RHP_CHAPTERS])
    return _finish(doc, "Synthetic RHP - Example Optics Limited")


# --------------------------------------------------------------------------- other documents

AD_LINES = [
    "EXAMPLE OPTICS LIMITED",
    "(TO BE LISTED ON THE MAIN BOARD OF BSE AND NSE)",
    f"Corporate Identity Number: {CIN}",
    "Registered Office: 12 Lake Road, Pune 411001 (address partly withheld)",
    "OUR PROMOTERS: ASHA RAO AND BIJU NAIR",
    f"INITIAL PUBLIC OFFER OF UP TO {_inr(OFS_SHARES)} EQUITY SHARES OF FACE VALUE OF {FACE_VALUE} EACH",
    f"PRICE BAND: {PRICE_LOW}.00 TO {PRICE_HIGH}.00 PER EQUITY SHARE BEARING FACE VALUE OF {FACE_VALUE} EACH.",
    f"BIDS CAN BE MADE FOR A MINIMUM OF {LOT} EQUITY SHARES OF FACE VALUE OF {FACE_VALUE} EACH",
    "THE PRICE TO EARNINGS (P/E RATIO) BASED ON DILUTED EPS FOR FISCAL 2026 FOR THE COMPANY AT THE UPPER END OF THE PRICE BAND IS 21.00",
    "TIMES AND AT THE LOWER END OF THE PRICE BAND IS 20.00 TIMES AS COMPARED TO THE AVERAGE INDUSTRY PEER GROUP P/E RATIO OF 30.00 TIMES.",
    "WEIGHTED AVERAGE RETURN ON NET WORTH FOR LAST THREE FISCAL YEARS IS 12.50%",
    # INR million, net of the INR 5 employee discount on the employee reservation portion.
    f"Offer for Sale {_inr(OFS_SHARES)} 99.95* {_inr(OFS_SHARES)} 104.95",
    f"Post-Offer market capitalization of the Company {_inr(PRE_SHARES)} 500.00 {_inr(PRE_SHARES)} 525.00",
    "ANCHOR INVESTOR BIDDING DATE : MONDAY, OCTOBER 12, 2026",
    "BID/OFFER OPENS ON : TUESDAY, OCTOBER 13, 2026",
    "BID/OFFER CLOSES ON : THURSDAY, OCTOBER 15, 2026",
]
AD_REDACTED_LINE = 3


def build_price_band_ad() -> bytes:
    return _scan(AD_LINES, redact_line=AD_REDACTED_LINE, width=842.0, height=420.0)  # newspaper


NSE_LINES = [
    "National Stock Exchange of India Limited",
    "Security Parameters - Example Optics Limited - EQ (Mainboard) IPO",
    f"Company Name {ISSUER}",
    f"Issue size Initial Public Offer comprising of Offer for Sale of up to {_inr(OFS_SHARES)}",
    "Equity Shares (including Employee Reservation Portion of up to",
    f"{_inr(EMPLOYEE_SHARES)} Equity Shares and Anchor reservation portion of",
    f"{_inr(ANCHOR_SHARES)} Equity Shares)",
    f"Face Value Rs. {FACE_VALUE} per Equity Share",
    f"Price Range Rs. {PRICE_LOW} to Rs. {PRICE_HIGH} per Equity Share",
    "Discount Rs. 5 per Equity Share offered to Eligible Employees",
    f"Lot size {LOT} Equity shares and in multiples thereof",
    f"Minimum Order Size {LOT} Equity Shares",
    "Tick size Re.1",
    "Book Running Lead Managers Alpha Capital Limited and Beta Securities Limited",
    "Registrar to Issue Gamma Registrars Limited",
    "Issue Period 13-Oct-2026 to 15-Oct-2026",
]


def _text_document(lines: list[str], title: str) -> bytes:
    doc = pymupdf.open()
    cursor = _Cursor(doc.new_page(width=_A4[0], height=_A4[1]))
    cursor.lines(lines)
    _banner(cursor.page)
    return _finish(doc, title)


def build_nse_sheet() -> bytes:
    return _text_document(NSE_LINES, "Synthetic NSE issue parameters")


def build_anchor_letter() -> bytes:
    price = Decimal(PRICE_HIGH)
    doc = pymupdf.open()
    cursor = _Cursor(doc.new_page(width=_A4[0], height=_A4[1]))
    _banner(cursor.page)
    mf_shares = sum(s for n, s, _p in ANCHOR_INVESTORS if "Mutual Fund" in n)
    cursor.lines(
        [
            "Date: October 12, 2026",
            "To, The Board of Directors",
            f"CIN: {CIN}",
            f'Sub: Initial public offering of {ISSUER} (the "Company")',
            f"We wish to inform you of the allocation of {_inr(ANCHOR_SHARES)} Equity Shares in aggregate, to Anchor",
            f"Investors at the Anchor Investor Allocation Price of Rs {PRICE_HIGH} per Equity Share as below.",
        ]
    )
    rows = [["S. No.", "Name of Anchor Investor", "No. of Equity Shares", "% of Anchor Portion",
             "Allocation price (Rs)", "Amount allocated (Rs)"]]  # fmt: skip
    for serial, (name, shares, pct) in enumerate(ANCHOR_INVESTORS, start=1):
        amount = price * shares
        rows.append([f"{serial}.", name, _inr(shares), f"{pct}%", f"{price:.2f}", f"{amount:,.2f}"])
    total_amount = price * ANCHOR_SHARES
    rows.append(["", "TOTAL", _inr(ANCHOR_SHARES), "100.00%", "", f"{total_amount:,.2f}"])
    cursor.table(rows)
    cursor.lines(
        [
            f"Out of the total allocation of {_inr(ANCHOR_SHARES)} Equity Shares to the Anchor Investors, {_inr(mf_shares)} Equity",
            "Shares (i.e. 50.00% of the total allocation to Anchor Investors) were allocated to 2 domestic",
            "Mutual Funds applied through a total of 3 schemes.",
        ],
        size=8.0,
    )
    cursor.table(
        [
            ["S. No.", "Name of Scheme", "No. of Equity Shares", "% of Anchor Portion",
             "Allocation price (Rs)", "Amount allocated (Rs)"],
            ["1.", "Alpha MF Growth", "60,000", "20.00%", "105.00", "6,300,000.00"],
            ["2.", "Alpha MF Value", "40,000", "13.33%", "105.00", "4,200,000.00"],
            ["3.", "Beta MF Flexi Cap", "50,000", "16.67%", "105.00", "5,250,000.00"],
            ["", "TOTAL", "150,000", "50.00%", "", "15,750,000.00"],
        ]
    )  # fmt: skip
    return _finish(doc, "Synthetic anchor allocation letter")


RATING_LINES = [
    "10/10/26, 2:15 PM Rating Rationale",
    "Rating Rationale",
    "August 14, 2026 | Mumbai",
    ISSUER,
    "'Crisil BBB / Stable / Crisil A3 ' assigned to Bank Debt",
    "Total Bank Loan Facilities Rated Rs.250 Crore Regulator Of",
    "Long Term Rating Crisil BBB/Stable (Assigned) RBI",
    "Short Term Rating Crisil A3 (Assigned) RBI",
]


def build_rating() -> bytes:
    return _text_document(RATING_LINES, "Synthetic rating rationale")


POLICY_LINES = [
    "INVESTMENT POLICY (EXTRACT) - SYNTHETIC",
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
    "vii. Equity Primary Issuance - SME IPO/FPO/OFS/QIB",
    "Maximum subscription limit of 1.5% of Bank's Net Worth as per previous audited",
    "Investee organization must be profitable from last 2 years",
    "The company should have at least 20% free float post IPO",
    "Post IPO the holding of the bank should be less than 5% in any company.",
    "III. Portfolio wise Risk Limits",
    "VI. Stop Loss Limits",
    "Equity-IPO Mainline / SME Equity Stop Loss 8% from Acquisition Price",
]


def build_policy() -> bytes:
    return _scan(POLICY_LINES)


def build_cme_deck() -> bytes:
    """A one-slide exposure deck, written the way PowerPoint stores it."""
    ns = (
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    )
    texts = ["-Exposure as on September 30, 2026 500.25 Crore", LABEL]
    table = [
        ["S. No.", "Exposure Details/ Remarks", "Limits (Regulatory)", "Limits (Internal)",
         "Limit Utilization Status"],
        ["1", "Capital Market Exposure", "40% of net worth", "12% of net worth", "3.50% of net worth"],
    ]  # fmt: skip
    shapes = "".join(
        f'<p:sp><p:spPr><a:xfrm><a:off x="228600" y="{5000000 + i * 400000}"/>'
        '<a:ext cx="8000000" cy="300000"/></a:xfrm></p:spPr>'
        f"<p:txBody><a:p><a:r><a:t>{line}</a:t></a:r></a:p></p:txBody></p:sp>"
        for i, line in enumerate(texts)
    )
    grid = "".join('<a:gridCol w="1500000"/>' for _ in table[0])
    rows = "".join(
        '<a:tr h="400000">'
        + "".join(
            f"<a:tc><a:txBody><a:p><a:r><a:t>{c}</a:t></a:r></a:p></a:txBody></a:tc>" for c in row
        )
        + "</a:tr>"
        for row in table
    )
    shapes += (
        '<p:graphicFrame><p:xfrm><a:off x="228600" y="1000000"/><a:ext cx="9000000" cy="2000000"/>'
        f"</p:xfrm><a:graphic><a:graphicData><a:tbl><a:tblGrid>{grid}</a:tblGrid>{rows}</a:tbl>"
        "</a:graphicData></a:graphic></p:graphicFrame>"
    )
    slide = f"<p:sld {ns}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>"
    presentation = f'<p:presentation {ns}><p:sldSz cx="12192000" cy="6858000"/></p:presentation>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in (
            ("ppt/presentation.xml", presentation),
            ("ppt/slides/slide1.xml", slide),
        ):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
            info.create_system = 3  # Use the committed fixture's Unix ZIP metadata on every OS.
            archive.writestr(info, body)
    return buffer.getvalue()


# --------------------------------------------------------------------------- the packet


@dataclass(frozen=True)
class PacketDocument:
    filename: str
    doc_type: str
    content_type: str
    build: Any  # () -> bytes
    scanned: bool = False


PDF = "application/pdf"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
DOCUMENTS = (
    PacketDocument("rhp.pdf", "rhp", PDF, build_rhp),
    PacketDocument("price_band_ad.pdf", "price_band_ad", PDF, build_price_band_ad, scanned=True),
    PacketDocument("nse_parameters.pdf", "market_snapshot", PDF, build_nse_sheet),
    PacketDocument("anchor_allocation.pdf", "anchor_letter", PDF, build_anchor_letter),
    PacketDocument("rating_rationale.pdf", "rating_rationale", PDF, build_rating),
    PacketDocument("investment_policy.pdf", "investment_policy", PDF, build_policy, scanned=True),
    PacketDocument("cme_exposure.pptx", "cme_exposure", PPTX, build_cme_deck),
)


def gold_key() -> dict[str, Any]:
    """The answer key, from the TRUTH constants (canonical units: money in INR crore)."""
    rhp, fin = RHP_PAGE, RHP_PAGE["SUMMARY FINANCIAL INFORMATION"]
    facts: list[dict[str, Any]] = []

    def fact(field: str, value: object, page: int | None, *, period: str | None = None,
             entity: str | None = None, mandatory: bool = False, document: str = "rhp.pdf") -> None:  # fmt: skip
        facts.append(
            {"field": field, "value": str(value), "period": period, "entity": entity,
             "page": page, "mandatory": mandatory, "document": document}
        )  # fmt: skip

    cover = rhp["RED HERRING PROSPECTUS"]
    fact("issuer.name", ISSUER, cover, mandatory=True)
    fact("issuer.cin", CIN, cover)
    fact("issuer.incorporation_date", "2001-03-03", cover)
    fact("issue.rhp_date", "2026-10-05", cover)
    fact("issue.face_value", FACE_VALUE, cover, mandatory=True)
    fact("issue.total_shares", OFS_SHARES, cover, mandatory=True)
    fact("issue.ofs_shares", OFS_SHARES, cover, mandatory=True)
    fact("issue.fresh_issue_shares", 0, rhp["THE OFFER"], mandatory=True)
    fact("issue.employee_reservation_shares", EMPLOYEE_SHARES, rhp["THE OFFER"])
    fact("capital.pre_offer_shares", PRE_SHARES, rhp["THE OFFER"], mandatory=True)
    fact("capital.post_offer_shares", PRE_SHARES, rhp["THE OFFER"], mandatory=True)
    fact("issue.date_anchor", "2026-10-12", cover)
    fact("issue.date_open", "2026-10-13", cover, mandatory=True)
    fact("issue.date_close", "2026-10-15", cover, mandatory=True)
    fact("issue.registrar", "Gamma Registrars Limited", cover)
    for name, shares, waca in SELLERS:
        fact("issue.selling_shareholder_shares", shares, cover, entity=name)
        fact("issue.selling_shareholder_waca", waca, cover, entity=name)
    fact("holding.promoter_pre_shares", PROMOTER_SHARES, rhp["CAPITAL STRUCTURE"])
    fact("holding.promoter_pre_pct", "72.00", rhp["CAPITAL STRUCTURE"])
    fact("lockin.promoter_contribution_months", 18, rhp["CAPITAL STRUCTURE"])
    fact("lockin.anchor_first_half_days", 90, rhp["CAPITAL STRUCTURE"])
    fact("lockin.anchor_second_half_days", 30, rhp["CAPITAL STRUCTURE"])
    for row, key in (
        ("Revenue from Operations", "fin.revenue_from_operations"),
        ("Restated Profit for the year, net of Tax", "fin.pat"),
    ):
        for period, value in zip(PERIODS, PNL[row], strict=True):
            fact(
                key, _crore_from_million(value), fin, period=period, mandatory=period != PERIODS[0]
            )
    for period, value in zip(PERIODS, PNL["Diluted earnings per share (Rs)"], strict=True):
        fact("fin.eps_diluted", value, fin, period=period)
    for row, key in (("Total Equity", "fin.total_equity"), ("Total Assets", "fin.total_assets")):
        for period, value in zip(AS_AT, BALANCE[row], strict=True):
            fact(key, _crore_from_million(value), fin, period=period)
    basis = rhp["BASIS FOR OFFER PRICE"]
    fact("valuation.peer_pe_high", "40.00", basis)
    fact("valuation.peer_pe_low", "20.00", basis)
    fact("valuation.peer_pe_average", "30.00", basis)
    fact("valuation.eps_weighted_diluted", "5.17", basis)
    fact("valuation.ronw_weighted", "12.50", basis)
    # From the other documents (the RHP leaves the price band blank: [●]).
    fact("issue.price_band_low", PRICE_LOW, 1, mandatory=True, document="price_band_ad.pdf")
    fact("issue.price_band_high", PRICE_HIGH, 1, mandatory=True, document="price_band_ad.pdf")
    fact("issue.lot_size", LOT, 1, mandatory=True, document="price_band_ad.pdf")
    fact("valuation.pe_cap_reported", "21.00", 1, document="price_band_ad.pdf")
    fact("valuation.pe_floor_reported", "20.00", 1, document="price_band_ad.pdf")
    fact("issue.employee_discount", 5, 1, document="nse_parameters.pdf")
    fact("market.tick_size", 1, 1, document="nse_parameters.pdf")
    fact("issue.anchor_shares", ANCHOR_SHARES, 1, document="anchor_allocation.pdf")
    fact("anchor.allocation_price", PRICE_HIGH, 1, document="anchor_allocation.pdf")
    fact("anchor.date", "2026-10-12", 1, document="anchor_allocation.pdf")
    for name, shares, _pct in ANCHOR_INVESTORS:
        fact("anchor.investor_shares", shares, 1, entity=name, document="anchor_allocation.pdf")
    fact("rating.agency", "Crisil", 1, mandatory=True, document="rating_rationale.pdf")
    fact("rating.long_term", "BBB", 1, mandatory=True, document="rating_rationale.pdf")
    fact("rating.outlook", "Stable", 1, mandatory=True, document="rating_rationale.pdf")
    fact("rating.date", "2026-08-14", 1, document="rating_rationale.pdf")
    fact("rating.facility_amount", 250, 1, document="rating_rationale.pdf")
    policy_facts: tuple[tuple[str, object], ...] = (
        ("policy.mainboard.rating_min", "BBB"),
        ("policy.mainboard.post_issue_mcap_min", 1500),
        ("policy.mainboard.profit_years", 3),
        ("policy.mainboard.free_float_min_pct", 12),
        ("policy.mainboard.bank_holding_max_pct", 2),
        ("policy.mainboard.concentration_max", 40),
        ("policy.stop_loss.pct", 8),
    )
    for policy_key, policy_value in policy_facts:
        fact(policy_key, policy_value, 1, mandatory=True, document="investment_policy.pdf")
    fact("exposure.capital_market_total", "500.25", 1, document="cme_exposure.pptx")
    fact("exposure.as_of", "2026-09-30", 1, document="cme_exposure.pptx")
    fact("exposure.limit_internal_pct_networth", 12, 1, document="cme_exposure.pptx")
    fact("exposure.utilisation_pct_networth", "3.50", 1, document="cme_exposure.pptx")
    return {
        "label": "SYNTHETIC packet answer key - NOT TONBO DATA (truth by construction)",
        "format_version": 2,
        "documents": [
            {"file": d.filename, "doc_type": d.doc_type, "scanned": d.scanned} for d in DOCUMENTS
        ],
        "facts": facts,
    }


def write_packet(out_dir: Path) -> list[Path]:
    documents, labels = out_dir / "documents", out_dir / "labels"
    documents.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for item in DOCUMENTS:
        path = documents / item.filename
        path.write_bytes(item.build())
        written.append(path)
    key = labels / "gold_packet.json"
    key.write_text(json.dumps(gold_key(), indent=2, ensure_ascii=False) + "\n")
    written.append(key)
    return written


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) > 1 or (args and args[0].startswith("-")):
        sys.exit(
            "usage: python -m app.devtools.packet [OUT_DIR]  (default ../fixtures/synthetic/packet)"
        )
    target = Path(args[0] if args else "../fixtures/synthetic/packet")
    for path in write_packet(target):
        print(path)
