"""The approved output templates, as labels and layout only.

Mapped from the bank's sample outputs for the use case (an "IPO working" / "IPO Summary"
workbook and an "INVESTMENT APPROVAL NOTE" document). Only sheet names, row and column labels,
section headings and table headers are recorded here: no value from a sample is copied, and the
samples themselves stay out of the repository (/private/). ``python -m app.devtools.template_check``
compares generated files with the samples and reports any label that is missing.

Where AURIS adds something the samples do not have (a section the use-case brief requires, or
the cited-facts register), it is listed in ADDITIONS with the reason, so a reviewer can tell
template structure from additions.
"""

from __future__ import annotations

TEMPLATE_VERSION = "templates-1.0.0 (mapped to the approved IPO Working and IC Note samples)"

# --------------------------------------------------------------------------- workbook

SUMMARY_SHEET = "IPO Summary"  # the sample's tab name carries a trailing space; compared trimmed
WORKING_SHEET = "IPO working"
SUPPORTING_SHEETS = ("Summary", "Facts", "Financials", "Policy & Limits", "Exceptions & Sources")
SHEETS = (SUMMARY_SHEET, WORKING_SHEET, *SUPPORTING_SHEETS)

# Row labels of the sample's IPO Summary sheet that AURIS fills (in sample order).
SUMMARY_LABELS = (
    "Company", "Symbol", "Issue Size (In Crs)", "Fresh Issue (In Crs)", "OFS (In Crs)",
    "Employee Discount", "Issue Opening Day", "Issue Closing Day", "Lisiting Date",
    "Money Blocked for No. of Days", "Lower Band", "Upper Band", "EPS Annualized For",
    "P/E at Upper Band", "P/E at Lower Band", "Face Value", "Lot Size", "Grey Market Premium",
    "Networth", "Price to Book", "Market Cap", "Full Book Calculation", "Pre Issue Equity Shares",
    "Post Issue Equity Shares", "Pre issue Share Capital", "Post issue Share Capital",
    "Post Issue Market Cap (In Crs)", "Full Book Size", "Free Float of Equity Shares",
    "Investment Policy guidelines", "Limits", "Current exposure", "Available Limit",
    "Application Amt", "Expected Subscription Times", "Expected Allotment (In Crs)",
)  # fmt: skip
SUMMARY_CATEGORIES = (
    "QIB", "Anchor", "NIB", "NIB2 @ upperband (Above Rs 10 Lacs)",
    "NIB1 @ upperband (Between Rs 2 To 10 Lacs)", "Retail", "Employee",
)  # fmt: skip
CATEGORY_COLUMNS = ("Category", "No. of Equity Shares", "% of Total Issue", "Amount in Crs")
LIMIT_COLUMNS = (
    "Limits", "Narration", "Amt (In Crs)", "Current exposure", "Available Limit", "Application Amt",
)  # fmt: skip
POLICY_COLUMNS = ("Particulars", "Investment Policy Guidelines")  # + the issuer's name

# Row and column labels of the sample's IPO working sheet (the application scenarios).
WORKING_LABELS = (
    "Work-Sheet: ", "Appln for", "Issue Price", "Bid Margin", "Cost of Borrowing through TREPS",
    "Less  Interest Rate of Bank FD for 7 days", "Time to Listing", "Cost of Funds",
    "Expected Subscription Times", "Pro Rata Allot. (Amt)", "Pro Rata Allot. (No of Shares)",
    "Expected Listing Premium", "Expected Return", "Expected Return (Net of cost)",
    "% Return(Annld.)",
)  # fmt: skip
SCENARIO_TIMES = (50, 75, 100, 150, 200)  # the sample's oversubscription scenarios
APPLICATION_TIMES = (25, 50, 75, 100)  # the sample's expected-allotment table

# --------------------------------------------------------------------------- IC note

NOTE_HEADER = "INVESTMENT APPROVAL NOTE"
MEMO_ROWS = ("Date", "To", "From", "Subject")
MEMO_TO, MEMO_FROM = "Investment Committee", "Treasury Front Office"
EXECUTIVE_SUMMARY = "EXECUTIVE SUMMARY"
EXECUTIVE_ROWS = (
    "Issuer", "Sector / Industry / Date of Inc.", "Business", "Promoter/s",
    "Reg. Office  & Corp Office", "Present Issue – Details", "EPS    &      P/E Ratio",
    "Date of Issue Opening / Closure", "Lead Manager / Book Runner", "Underwritten by",
    "Listing Proposed", "Objects of Issue",
)  # fmt: skip
PROPOSAL_ROWS = (
    "Amount Reserved under QIB Investors", "Present Investment proposal",
    "Amount to be Blocked for No of days", "Tentative Date of Listing of Shares",
    "Expected Oversubscription under QIB", "Expected Allotment",
    "Expected Listing Premium per share", "Stop Loss Limit per share (5% of Issue Price)",
)  # fmt: skip
REGULATORY_COLUMNS = ("Name", "Limit", "Applicable limit in amount", "Proposed Investment")
SIGNATURE_COLUMNS = ("Name", "Signature")
DIRECTOR_COLUMNS = ("Name", "Designation")
KEY_FINANCIALS = (
    ("Equity Share Capital", "fin.equity_share_capital"),
    ("Other Equity", "fin.other_equity"),
    ("Total Equity", "fin.total_equity"),
    ("Revenue", "fin.revenue_from_operations"),
    ("PAT", "fin.pat"),
    ("EBIDTA", "kpi.ebitda"),
    ("EBIDTA Margin", "kpi.ebitda_margin"),
    ("PAT Margin", "kpi.pat_margin"),
    ("ROCE (%)", "kpi.roce"),
    ("ROE(%)", "kpi.roe"),
)
PEER_COLUMNS = ("Company", "FV/Shares", "EPS (Rs)", "P/E (x)", "RoNW(%)", "NAV (RS)")

# The sample's headings, in order (each starts a paragraph of its own in the sample).
NOTE_HEADINGS = (
    EXECUTIVE_SUMMARY, "Promoter Background", "Background", "Business Overview",
    "COMPETITIVE STRENGTHS", "Key Business Strategies", "Limits", "Current Exposure Summary",
    "Proposal", "Investment Policy guidelines", "Deviation", "Regulatory limits",
    "Recommendation", "Proposed By", "Checked By", "Approved by", "Annexure 1",
    "Brief Biographies of Other Directors", "Key Financial Numbers",
    "Issued Share Capital (Rs crores)", "Post Issue P/E", "Peer Comparison",
)  # fmt: skip

# What AURIS adds to the sample layout, and why.
ADDITIONS: dict[str, str] = {
    "Financial Analysis": "brief: the IC Note must include financial analysis",
    "Valuation": "brief: the IC Note must include valuation",
    "Anchor Assessment": "brief: the IC Note must include an anchor assessment",
    "Key Risks": "brief: the IC Note must include risks",
    "Open Exceptions": "brief: exceptions and compliance status must be visible",
    "Annexure 2: Cited Facts Register": "every extracted fact with its page and evidence ID",
    "System Calculations": "every calculation with its formula version",
    "Sources": "every source document with its SHA-256",
    SUMMARY_SHEET + " / " + WORKING_SHEET + " columns C-E": "status and citation of each value",
    "Supporting sheets": ", ".join(SUPPORTING_SHEETS) + ": facts, checks and exceptions",
}

UNAVAILABLE = "Not available in source: analyst to complete"
REVIEWER_INPUT = "Reviewer input (not from source)"

# Why a policy input is missing, in plain words. Each is shown only while its calculation has no
# result, so a figure that arrives (from a source or a reviewer) removes the note by itself.
POLICY_INPUT_NOTES = {
    "R04": (
        "holding.free_float_pct",
        "No post-issue free-float figure is stated in the source documents. The RHP's post-offer "
        "shareholding table shows [●] until the offer is final, and the NSE pages do not give one. "
        "The free-float definition is still to be confirmed, so the analyst completes this.",
    ),
    "R05": (
        "holding.bank_post_issue_pct",
        "The bank's existing shares and its proposed allotment are not in any source document: the "
        "proposing analyst supplies them. Until then the bank holding cannot be calculated.",
    ),
}
