"""The field catalogue: every fact the extraction layer produces, and its rules.

For each field: what it means, its canonical unit, whether it needs a period, whether the
appraisal cannot proceed without it, which sources are authoritative (in tiers, most
authoritative first), and which output section it feeds. This is the contract between
extraction and the financial / policy engines: they read these keys, in these units.

Source tiers follow the brief: (1) the RHP / offer document, (2) official exchange, issuer or
lead-manager publications (NSE sheets, the price-band advertisement), (3) the anchor
allocation filing, (4) the approved Investment Policy, (5) approved public-data snapshots.
Documents in the same tier are equally authoritative: if they disagree, a person decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.extraction.units import Unit
from app.models import DocumentType, Severity

Kind = Literal["decimal", "text", "date", "datetime"]
Periodicity = Literal["none", "flow", "point"]  # flow = FY or stub; point = "as at" a date

RHP = DocumentType.RHP
AD = DocumentType.PRICE_BAND_AD
NSE = DocumentType.MARKET_SNAPSHOT
ANCHOR = DocumentType.ANCHOR_LETTER
POLICY = DocumentType.INVESTMENT_POLICY
RATING = DocumentType.RATING_RATIONALE
CME = DocumentType.CME_EXPOSURE

SourceTiers = tuple[tuple[DocumentType, ...], ...]


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    group: str
    kind: Kind
    unit: Unit  # canonical unit of the stored value (money is INR crore)
    description: str
    periodic: Periodicity = "none"
    mandatory: bool = False
    # How serious a missing value is. BLOCKING stops dependent calculations and approval.
    if_missing: Severity = Severity.CRITICAL
    tiers: SourceTiers = ()
    entity_scoped: bool = False  # one value per peer / investor / shareholder
    per_document: bool = False  # a fact about each document itself (its print time)
    multi: bool = False  # a list: lead managers, promoters
    section: str = ""  # where it appears in the outputs

    @property
    def authority_tiers(self) -> SourceTiers:
        return self.tiers

    def priority_of(self, doc_type: DocumentType) -> int | None:
        """1 = most authoritative. None if this document type is not a source for the field."""
        for rank, tier in enumerate(self.tiers, start=1):
            if doc_type in tier:
                return rank
        return None


_REGISTRY: dict[str, FieldSpec] = {}


def _add(spec: FieldSpec) -> FieldSpec:
    if spec.key in _REGISTRY:
        raise ValueError(f"duplicate field key {spec.key}")
    _REGISTRY[spec.key] = spec
    return spec


def _f(
    key: str,
    label: str,
    group: str,
    kind: Kind,
    unit: Unit,
    description: str,
    **options: object,
) -> FieldSpec:
    return _add(FieldSpec(key, label, group, kind, unit, description, **options))  # type: ignore[arg-type]


# --------------------------------------------------------------------------- issuer

_f("issuer.name", "Issuer name", "issuer", "text", Unit.TEXT, "Legal name of the issuer.",
   mandatory=True, if_missing=Severity.BLOCKING, tiers=((RHP,), (AD, NSE, ANCHOR)),
   section="IC Note: Issuer; IPO Summary: Company")  # fmt: skip
_f("issuer.cin", "Corporate identity number", "issuer", "text", Unit.TEXT,
   "CIN as printed on the RHP cover.", tiers=((RHP,), (AD, ANCHOR)), section="IC Note: Issuer")  # fmt: skip
_f("issuer.registered_office", "Registered office", "issuer", "text", Unit.TEXT,
   "Registered office address.", tiers=((RHP,), (AD,)), section="IC Note: Reg. Office")  # fmt: skip
_f("issuer.incorporation_date", "Date of incorporation", "issuer", "date", Unit.DATE,
   "Date the company was incorporated.", tiers=((RHP,), (AD,)), section="IC Note: Sector / Date of Inc.")  # fmt: skip
_f("issuer.promoters", "Promoters", "issuer", "text", Unit.TEXT,
   "Names of the promoters (one value each).", multi=True, tiers=((RHP,), (AD,)),
   section="IC Note: Promoters")  # fmt: skip
_f("issuer.business_description", "Business description", "issuer", "text", Unit.TEXT,
   "The company's own opening description of its business (source text, not a summary).",
   tiers=((RHP,),), section="IC Note: Business")  # fmt: skip

# --------------------------------------------------------------------------- issue

_f("issue.ofs_shares", "Offer for Sale (shares)", "issue", "decimal", Unit.SHARES,
   "Number of equity shares offered by selling shareholders.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RHP,), (AD, NSE)), section="IPO Summary: OFS; IC Note: Present Issue")  # fmt: skip
_f("issue.fresh_issue_shares", "Fresh issue (shares)", "issue", "decimal", Unit.SHARES,
   "Number of new shares issued by the company. Zero when the offer is sale-only.",
   mandatory=True, tiers=((RHP,), (AD, NSE)), section="IPO Summary: Fresh Issue")  # fmt: skip
_f("issue.total_shares", "Total offer (shares)", "issue", "decimal", Unit.SHARES,
   "Total shares in the offer including the anchor and employee portions.", mandatory=True,
   tiers=((RHP,), (AD, NSE)), section="IPO Summary: Issue Size")  # fmt: skip
_f("issue.net_offer_shares", "Net offer excluding anchor (shares)", "issue", "decimal", Unit.SHARES,
   "Shares available to bidders other than anchor investors, including employees.",
   tiers=((NSE,),), section="IPO Summary: Full Book")  # fmt: skip
_f("issue.employee_reservation_shares", "Employee reservation (shares)", "issue", "decimal",
   Unit.SHARES, "Shares reserved for eligible employees.", tiers=((RHP,), (AD, NSE)),
   section="IPO Summary: Employee Reservation")  # fmt: skip
_f("issue.employee_discount", "Employee discount (INR per share)", "issue", "decimal",
   Unit.INR_PER_SHARE, "Discount to the offer price for eligible employees.", tiers=((NSE, AD),),
   section="IPO Summary: Employee Discount")  # fmt: skip
_f("issue.anchor_shares", "Anchor portion (shares)", "issue", "decimal", Unit.SHARES,
   "Shares reserved for anchor investors.", tiers=((ANCHOR,), (NSE, AD)),
   section="IPO Summary: Anchor")  # fmt: skip
_f("issue.qib_shares", "QIB portion excl. anchor (shares)", "issue", "decimal", Unit.SHARES,
   "Shares for qualified institutional buyers, excluding the anchor portion.",
   tiers=((NSE,),), section="IPO Summary: QIB")  # fmt: skip
_f("issue.nib_shares", "Non-institutional portion (shares)", "issue", "decimal", Unit.SHARES,
   "Total shares for non-institutional bidders.", tiers=((NSE,),), section="IPO Summary: NIB")  # fmt: skip
_f("issue.nib_large_shares", "NIB above INR 10 lakh (shares)", "issue", "decimal", Unit.SHARES,
   "Non-institutional shares for applications above INR 10 lakh.", tiers=((NSE,),),
   section="IPO Summary: NIB2")  # fmt: skip
_f("issue.nib_small_shares", "NIB INR 2-10 lakh (shares)", "issue", "decimal", Unit.SHARES,
   "Non-institutional shares for applications of INR 2 to 10 lakh.", tiers=((NSE,),),
   section="IPO Summary: NIB1")  # fmt: skip
_f("issue.retail_shares", "Retail portion (shares)", "issue", "decimal", Unit.SHARES,
   "Shares for retail individual investors.", tiers=((NSE,),), section="IPO Summary: Retail")  # fmt: skip
_f("issue.face_value", "Face value (INR per share)", "issue", "decimal", Unit.INR_PER_SHARE,
   "Face value of each equity share.", mandatory=True, tiers=((RHP,), (AD, NSE)),
   section="IPO Summary: Face Value")  # fmt: skip
_f("issue.price_band_low", "Price band floor (INR per share)", "issue", "decimal",
   Unit.INR_PER_SHARE, "Lower end of the price band.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RHP,), (AD, NSE)), section="IPO Summary: Lower Band")  # fmt: skip
_f("issue.price_band_high", "Price band cap (INR per share)", "issue", "decimal",
   Unit.INR_PER_SHARE, "Upper end of the price band.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RHP,), (AD, NSE)), section="IPO Summary: Upper Band")  # fmt: skip
_f("issue.lot_size", "Bid lot (shares)", "issue", "decimal", Unit.SHARES,
   "Minimum bid quantity.", mandatory=True, tiers=((RHP,), (AD, NSE)),
   section="IPO Summary: Lot Size")  # fmt: skip
_f("issue.date_anchor", "Anchor bidding date", "issue", "date", Unit.DATE,
   "Date of anchor investor bidding.", tiers=((RHP,), (AD, NSE), (ANCHOR,)), section="IC Note: Issue dates")  # fmt: skip
_f("issue.date_open", "Bid/offer opening date", "issue", "date", Unit.DATE,
   "First day of bidding.", mandatory=True, tiers=((RHP,), (AD, NSE)),
   section="IPO Summary: Issue Opening Day")  # fmt: skip
_f("issue.date_close", "Bid/offer closing date", "issue", "date", Unit.DATE,
   "Last day of bidding.", mandatory=True, tiers=((RHP,), (AD, NSE)),
   section="IPO Summary: Issue Closing Day")  # fmt: skip
_f("issue.rhp_date", "RHP date", "issue", "date", Unit.DATE,
   "Date printed on the red herring prospectus.", tiers=((RHP,),), section="Audit: source dates")  # fmt: skip
_f("issue.listing_exchanges", "Listing exchanges", "issue", "text", Unit.TEXT,
   "Stock exchanges on which the shares will list (one value each).", multi=True,
   mandatory=True, tiers=((RHP,), (AD, NSE)), section="IC Note: Listing Proposed")  # fmt: skip
_f("issue.lead_managers", "Book running lead managers", "issue", "text", Unit.TEXT,
   "BRLMs (one value each).", multi=True, mandatory=True, tiers=((RHP,), (AD, NSE)),
   section="IC Note: Lead Manager / Book Runner")  # fmt: skip
_f("issue.registrar", "Registrar to the issue", "issue", "text", Unit.TEXT,
   "Registrar.", tiers=((RHP,), (NSE, AD)), section="IC Note: Registrar")  # fmt: skip
_f("issue.offer_size_floor", "Offer size at floor price", "issue", "decimal", Unit.INR_CRORE,
   "Offer for sale amount at the floor price, as published.", tiers=((AD,),),
   section="IPO Summary: Size (Lower Price)")  # fmt: skip
_f("issue.offer_size_cap", "Offer size at cap price", "issue", "decimal", Unit.INR_CRORE,
   "Offer for sale amount at the cap price, as published.", tiers=((AD,),),
   section="IPO Summary: Issue Size")  # fmt: skip
_f("issue.max_bid_qib_shares", "Max bid, QIB (shares)", "issue", "decimal", Unit.SHARES,
   "Maximum bid quantity for QIBs after the anchor allocation.", tiers=((NSE,),),
   section="IPO Summary: Max Application")  # fmt: skip
_f("issue.max_bid_qib_value", "Max bid, QIB (value)", "issue", "decimal", Unit.INR_CRORE,
   "Maximum bid value for QIBs after the anchor allocation.", tiers=((NSE,),),
   section="IPO Summary: Max Value")  # fmt: skip
_f("issue.selling_shareholder_shares", "Shares offered by a selling shareholder", "issue",
   "decimal", Unit.SHARES, "Maximum shares each selling shareholder offers.",
   entity_scoped=True, tiers=((RHP,), (AD,)), section="IC Note: Promoter selling")  # fmt: skip
_f("issue.selling_shareholder_waca", "Weighted average cost of acquisition",
   "issue", "decimal", Unit.INR_PER_SHARE, "Weighted average cost of acquisition per share "
   "of each selling shareholder.", entity_scoped=True, tiers=((RHP,), (AD,)),
   section="IC Note: Valuation")  # fmt: skip
_f("issue.post_offer_market_cap_floor", "Post-offer market cap at floor", "valuation", "decimal",
   Unit.INR_CRORE, "Post-offer market capitalisation at the floor price, as published.",
   tiers=((AD,),), section="IPO Summary: Post Issue Market Cap")  # fmt: skip
_f("issue.post_offer_market_cap_cap", "Post-offer market cap at cap", "valuation", "decimal",
   Unit.INR_CRORE, "Post-offer market capitalisation at the cap price, as published.",
   tiers=((AD,),), section="IPO Summary: Post Issue Market Cap")  # fmt: skip

# --------------------------------------------------------------------------- capital & holding

_f("capital.pre_offer_shares", "Equity shares before the offer", "capital", "decimal",
   Unit.SHARES, "Equity shares outstanding before the offer.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RHP,), (AD, NSE)), section="IPO Summary: Pre Issue Equity Shares")  # fmt: skip
_f("capital.post_offer_shares", "Equity shares after the offer", "capital", "decimal",
   Unit.SHARES, "Equity shares outstanding after the offer.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RHP,), (AD,)), section="IPO Summary: Post Issue Equity Shares")  # fmt: skip
_f("holding.promoter_pre_pct", "Promoter & promoter group, pre-offer (%)", "capital",
   "decimal", Unit.PERCENT, "Share of pre-offer capital held by promoters and promoter group.",
   mandatory=True, tiers=((RHP,),), section="IPO Summary: Shareholding of Promoters")  # fmt: skip
_f("holding.promoter_pre_shares", "Promoter & promoter group shares, pre-offer", "capital",
   "decimal", Unit.SHARES, "Shares held by promoters and promoter group before the offer.",
   mandatory=True, tiers=((RHP,),), section="IPO Summary: Shareholding of Promoters")  # fmt: skip
_f("holding.public_pre_pct", "Public, pre-offer (%)", "capital", "decimal", Unit.PERCENT,
   "Share of pre-offer capital held by the public.", tiers=((RHP,),),
   section="IPO Summary: Shareholding of Public")  # fmt: skip
_f("holding.public_pre_shares", "Public shares, pre-offer", "capital", "decimal", Unit.SHARES,
   "Shares held by the public before the offer.", tiers=((RHP,),),
   section="IPO Summary: Shareholding of Public")  # fmt: skip

_f("holding.free_float_shares", "Post-issue free float shares", "capital", "decimal",
   Unit.SHARES, "Eligible shares explicitly reported as free float after the issue.",
   tiers=((NSE,),), section="IPO Summary: Post-issue free float")  # fmt: skip
_f("holding.bank_existing_shares", "Bank existing shares", "capital", "decimal",
   Unit.SHARES, "Bank shares already held in the issuer before this allotment.",
   tiers=((CME,),), section="IC Note: Bank holding")  # fmt: skip
_f("holding.bank_proposed_allotment_shares", "Bank proposed allotment shares", "capital",
   "decimal", Unit.SHARES, "Shares proposed for allotment to the bank in this issue.",
   tiers=((CME,),), section="IC Note: Bank holding")  # fmt: skip

_f("issue.objects", "Objects of the offer", "issue", "text", Unit.TEXT,
   "The RHP's own statement of what the offer is for (source text, not a summary).",
   tiers=((RHP,),), section="IC Note: Objects of the Issue")  # fmt: skip
_f("issue.offer_expenses", "Estimated offer expenses", "issue", "decimal", Unit.INR_CRORE,
   "Estimated total offer expenses. Usually a blank ([●]) until the final prospectus.",
   tiers=((RHP,),), section="IC Note: Objects of the Issue")  # fmt: skip

# --------------------------------------------------------------------------- lock-in
# Read from the Capital Structure chapter. The periods are what the RHP commits to; the share
# counts locked in are fixed only at allotment, so they are not read here.

_LOCKIN = "IC Note: Lock-in"
_f("lockin.promoter_contribution_pct", "Minimum promoters' contribution (% of post-offer)",
   "lockin", "decimal", Unit.PERCENT,
   "Share of the fully diluted post-offer capital locked in as the minimum promoters' contribution.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip
_f("lockin.promoter_contribution_months", "Promoters' contribution lock-in (months)", "lockin",
   "decimal", Unit.MONTHS, "Lock-in period of the minimum promoters' contribution, from allotment.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip
_f("lockin.promoter_excess_months", "Promoter shares above the contribution, lock-in (months)",
   "lockin", "decimal", Unit.MONTHS,
   "Lock-in of promoter shares held in excess of the minimum contribution, from allotment.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip
_f("lockin.pre_offer_others_months", "Other pre-offer shareholders, lock-in (months)", "lockin",
   "decimal", Unit.MONTHS, "Lock-in of pre-offer capital held by persons other than the promoters.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip
_f("lockin.anchor_first_half_days", "Anchor shares, first 50%, lock-in (days)", "lockin",
   "decimal", Unit.DAYS, "Lock-in of the first half of the shares allotted to anchor investors.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip
_f("lockin.anchor_second_half_days", "Anchor shares, remaining 50%, lock-in (days)", "lockin",
   "decimal", Unit.DAYS, "Lock-in of the remaining half of the shares allotted to anchor investors.",
   tiers=((RHP,),), section=_LOCKIN)  # fmt: skip

# --------------------------------------------------------------------------- board, risks
# Directors' home addresses are printed next to their names; they are deliberately not read.

_f("director.designation", "Director's designation", "governance", "text", Unit.TEXT,
   "Each director's designation on the board, as printed (one value per director).",
   entity_scoped=True, tiers=((RHP,),), section="IC Note: Board of Directors")  # fmt: skip
_f("director.din", "Director identification number (DIN)", "governance", "text", Unit.TEXT,
   "Each director's DIN.", entity_scoped=True, tiers=((RHP,),),
   section="IC Note: Board of Directors")  # fmt: skip
_f("risk.factor", "Risk factor", "risk", "text", Unit.TEXT,
   "Each numbered risk factor heading, in order, with its category (internal / external).",
   multi=True, tiers=((RHP,),), section="IC Note: Key Risks")  # fmt: skip
_f("business.strength", "Competitive strength", "business", "text", Unit.TEXT,
   "Each competitive strength heading under the RHP's 'Our Strengths', in order.",
   multi=True, tiers=((RHP,),), section="IC Note: COMPETITIVE STRENGTHS")  # fmt: skip
_f("business.strategy", "Business strategy", "business", "text", Unit.TEXT,
   "Each business strategy heading under the RHP's 'Our Strategies', in order.",
   multi=True, tiers=((RHP,),), section="IC Note: Key Business Strategies")  # fmt: skip

# --------------------------------------------------------------------------- financials
# Restated consolidated statements, in INR million in the RHP and stored as INR crore.

_FIN_SECTION = "IC Note: Key Financial Numbers; IPO Working: financials"


def _flow(key: str, label: str, description: str, *, mandatory: bool = False) -> None:
    _f(key, label, "financial", "decimal", Unit.INR_CRORE, description, periodic="flow",
       mandatory=mandatory, tiers=((RHP,),), section=_FIN_SECTION)  # fmt: skip


def _point(key: str, label: str, description: str, *, mandatory: bool = False) -> None:
    _f(key, label, "financial", "decimal", Unit.INR_CRORE, description, periodic="point",
       mandatory=mandatory, tiers=((RHP,),), section=_FIN_SECTION)  # fmt: skip


_f(
    "fin.revenue_from_operations",
    "Revenue from operations",
    "financial",
    "decimal",
    Unit.INR_CRORE,
    "Restated revenue from operations. The advertisement repeats it: a second source to cross-check.",
    periodic="flow",
    mandatory=True,
    tiers=((RHP,), (AD,)),
    section=_FIN_SECTION,
)
_flow("fin.other_income", "Other income", "Restated other income.")
_flow("fin.total_income", "Total income", "Restated total income.", mandatory=True)
_flow("fin.cost_of_materials", "Cost of materials consumed", "Cost of materials consumed.")
_flow("fin.employee_benefit_expenses", "Employee benefit expenses", "Employee benefits expense.")
_flow(
    "fin.finance_costs",
    "Finance costs",
    "Finance costs in the statement of profit and loss.",
    mandatory=True,
)
_flow(
    "fin.depreciation_amortisation",
    "Depreciation and amortisation",
    "Depreciation and amortisation expense.",
    mandatory=True,
)
_flow("fin.other_expenses", "Other expenses", "Other expenses.")
_flow("fin.total_expenses", "Total expenses", "Total expenses.")
_flow(
    "fin.pbt_before_exceptional",
    "Profit before exceptional items and tax",
    "Profit / (loss) before exceptional and extraordinary items and tax.",
)
_flow("fin.exceptional_items", "Exceptional items", "Exceptional items.")
_flow(
    "fin.pbt", "Restated profit before tax", "Restated profit / (loss) before tax.", mandatory=True
)
_flow("fin.tax_current", "Current tax", "Current tax expense.")
_flow("fin.tax_deferred", "Deferred tax", "Deferred tax expense.")
_flow(
    "fin.pat",
    "Restated profit after tax",
    "Restated profit / (loss) for the year, net of tax.",
    mandatory=True,
)
_flow(
    "fin.total_comprehensive_income",
    "Total comprehensive income",
    "Total comprehensive income for the period.",
)
_flow(
    "fin.operating_cash_flow",
    "Net cash from operating activities",
    "Net cash generated from / (used in) operating activities.",
    mandatory=True,
)
_f("fin.eps_basic", "Basic EPS (INR)", "financial", "decimal", Unit.INR_PER_SHARE,
   "Restated basic earnings per share, face value INR 2.", periodic="flow", tiers=((RHP,),),
   section=_FIN_SECTION)  # fmt: skip
_f("fin.eps_diluted", "Diluted EPS (INR)", "financial", "decimal", Unit.INR_PER_SHARE,
   "Restated diluted earnings per share, face value INR 2.", periodic="flow", mandatory=True,
   tiers=((RHP,),), section=_FIN_SECTION)  # fmt: skip
_point("fin.total_assets", "Total assets", "Total assets.", mandatory=True)
_point("fin.total_equity", "Total equity", "Total equity.", mandatory=True)
_point("fin.equity_share_capital", "Equity share capital", "Equity share capital.", mandatory=True)
_point("fin.other_equity", "Other equity", "Other equity attributable to owners.")
_point("fin.borrowings_long_term", "Long-term borrowings", "Long-term borrowings.", mandatory=True)
_point(
    "fin.borrowings_short_term", "Short-term borrowings", "Short-term borrowings.", mandatory=True
)
_point(
    "fin.lease_liabilities_long_term", "Long-term lease liabilities", "Long-term lease liabilities."
)
_point(
    "fin.lease_liabilities_short_term",
    "Short-term lease liabilities",
    "Short-term lease liabilities.",
)
_point("fin.cash_and_bank", "Cash and bank balances", "Cash and bank balances.", mandatory=True)
_point("fin.other_bank_balances", "Other bank balances", "Other bank balances.")
_point("fin.inventories", "Inventories", "Inventories.")
_point("fin.trade_receivables", "Trade receivables", "Trade receivables.")
_point("fin.total_current_assets", "Total current assets", "Total current assets.")
_point("fin.total_current_liabilities", "Total current liabilities", "Total current liabilities.")
_point("fin.total_liabilities", "Total liabilities", "Total liabilities.")

# Company-reported ratios. The engine recomputes its own; these are what the document states.
for _key, _label, _unit in (
    ("kpi.ebitda", "EBITDA (reported)", Unit.INR_CRORE),
    ("kpi.ebitda_margin", "EBITDA margin (reported, %)", Unit.PERCENT),
    ("kpi.pat_margin", "PAT margin (reported, %)", Unit.PERCENT),
    ("kpi.roce", "ROCE (reported, %)", Unit.PERCENT),
    ("kpi.roe", "ROE (reported, %)", Unit.PERCENT),
    ("kpi.ronw", "RoNW (reported, %)", Unit.PERCENT),
):
    _f(_key, _label, "valuation", "decimal", _unit, f"{_label} as printed in the RHP.",
       periodic="flow", tiers=((RHP,),), section="IC Note: Key Financial Numbers")  # fmt: skip
_f("kpi.nav_per_share", "NAV per share (reported, INR)", "valuation", "decimal",
   Unit.INR_PER_SHARE, "Net asset value per equity share as printed.", periodic="point",
   tiers=((RHP,),), section="IC Note: Peer Comparison")  # fmt: skip
_f("valuation.eps_weighted_diluted", "Weighted average diluted EPS (INR)", "valuation",
   "decimal", Unit.INR_PER_SHARE, "Weighted average diluted EPS from Basis for Offer Price.",
   tiers=((RHP,),), section="IC Note: EPS")  # fmt: skip
_f("valuation.ronw_weighted", "Weighted average RoNW (%)", "valuation", "decimal", Unit.PERCENT,
   "Weighted average return on net worth; also printed in the advertisement.",
   tiers=((RHP,), (AD,)), section="IC Note: Valuation")  # fmt: skip
_f("valuation.pe_floor_reported", "P/E at floor price (as published)", "valuation", "decimal",
   Unit.TIMES, "P/E on diluted FY2026 EPS at the floor price, as the document states it.",
   tiers=((RHP,), (AD,)), section="IPO Summary: P/E at Lower Band")  # fmt: skip
_f("valuation.pe_cap_reported", "P/E at cap price (as published)", "valuation", "decimal",
   Unit.TIMES, "P/E on diluted FY2026 EPS at the cap price, as the document states it.",
   tiers=((RHP,), (AD,)), section="IPO Summary: P/E at Upper Band")  # fmt: skip
_f("valuation.peer_pe_high", "Peer P/E, highest", "valuation", "decimal", Unit.TIMES,
   "Highest P/E among listed industry peers.", tiers=((RHP,), (AD,)), section="IC Note: Peer Comparison")  # fmt: skip
_f("valuation.peer_pe_low", "Peer P/E, lowest", "valuation", "decimal", Unit.TIMES,
   "Lowest P/E among listed industry peers.", tiers=((RHP,),), section="IC Note: Peer Comparison")  # fmt: skip
_f("valuation.peer_pe_average", "Peer P/E, average", "valuation", "decimal", Unit.TIMES,
   "Average P/E among listed industry peers.", tiers=((RHP,), (AD,)), section="IC Note: Peer Comparison")  # fmt: skip
for _key, _label, _unit in (
    ("peer.pe", "Peer P/E", Unit.TIMES),
    ("peer.eps_diluted", "Peer diluted EPS (INR)", Unit.INR_PER_SHARE),
    ("peer.ronw", "Peer RoNW (%)", Unit.PERCENT),
    ("peer.nav_per_share", "Peer NAV per share (INR)", Unit.INR_PER_SHARE),
    ("peer.revenue", "Peer revenue from operations", Unit.INR_CRORE),
    ("peer.face_value", "Peer face value (INR)", Unit.INR_PER_SHARE),
    ("peer.closing_price", "Peer closing price (INR)", Unit.INR_PER_SHARE),
):
    _f(_key, _label, "valuation", "decimal", _unit, f"{_label} from the peer comparison table.",
       entity_scoped=True, tiers=((RHP,),), section="IC Note: Peer Comparison")  # fmt: skip

# --------------------------------------------------------------------------- contingent
# The RHP's "Summary of Contingent Liabilities": restated, as at the latest balance sheet date.

_CONTINGENT = "IC Note: Contingent Liabilities"
_f("contingent.total", "Contingent liabilities (total)", "contingent", "decimal",
   Unit.INR_CRORE, "Total contingent liabilities not provided for, as summarised in the RHP.",
   periodic="point", tiers=((RHP,),), section=_CONTINGENT)  # fmt: skip
_f("contingent.item", "Contingent liability", "contingent", "decimal", Unit.INR_CRORE,
   "Each line of the contingent liabilities summary (bank guarantees, claims, ...).",
   periodic="point", entity_scoped=True, tiers=((RHP,),), section=_CONTINGENT)  # fmt: skip
_f("contingent.disputed_dues", "Disputed dues not provided for", "contingent", "decimal",
   Unit.INR_CRORE, "Each disputed statutory due listed in the notes, by statute and period.",
   periodic="point", entity_scoped=True, tiers=((RHP,),), section=_CONTINGENT)  # fmt: skip
_f("contingent.capital_commitments", "Capital commitments", "contingent", "decimal",
   Unit.INR_CRORE, "Capital commitments disclosed with the contingent liabilities.",
   periodic="point", tiers=((RHP,),), section=_CONTINGENT)  # fmt: skip
_f("contingent.other_commitments", "Other commitments", "contingent", "decimal",
   Unit.INR_CRORE, "Other contractual commitments disclosed with the contingent liabilities.",
   periodic="point", tiers=((RHP,),), section=_CONTINGENT)  # fmt: skip

# --------------------------------------------------------------------------- anchor

_f("anchor.total_shares", "Anchor shares allotted (total)", "anchor", "decimal", Unit.SHARES,
   "Total shares allocated to anchor investors.", mandatory=True, tiers=((ANCHOR,), (NSE, AD)),
   section="IPO Summary: Anchor")  # fmt: skip
_f("anchor.allocation_price", "Anchor allocation price (INR)", "anchor", "decimal",
   Unit.INR_PER_SHARE, "Price at which anchor shares were allocated.", mandatory=True,
   tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.date", "Anchor allocation date", "anchor", "date", Unit.DATE,
   "Date of the anchor allocation filing.", mandatory=True, tiers=((ANCHOR,),), section="Audit: source dates")  # fmt: skip
_f("anchor.investor_shares", "Anchor investor: shares allotted", "anchor", "decimal",
   Unit.SHARES, "Shares allotted to each anchor investor.", entity_scoped=True,
   mandatory=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.investor_pct", "Anchor investor: % of anchor portion", "anchor", "decimal",
   Unit.PERCENT, "Allotment as a share of the anchor portion, as printed.",
   entity_scoped=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.investor_amount", "Anchor investor: amount allotted", "anchor", "decimal",
   Unit.INR_CRORE, "Amount allotted to each anchor investor.", entity_scoped=True,
   tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip

_f("anchor.category_shares", "Anchor category: shares allotted", "anchor", "decimal", Unit.SHARES,
   "Total shares allotted to an investor category (mutual funds, life insurers), as printed.",
   entity_scoped=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.category_member_shares", "Anchor category member: shares allotted", "anchor", "decimal",
   Unit.SHARES, "Shares allotted to one scheme or company listed under a category.",
   entity_scoped=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.category_pct", "Anchor category: % of anchor portion", "anchor", "decimal", Unit.PERCENT,
   "Category allotment as a share of the anchor portion, as printed.", entity_scoped=True,
   tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.category_amount", "Anchor category: amount allotted", "anchor", "decimal", Unit.INR_CRORE,
   "Total amount allotted to an investor category, as printed.", entity_scoped=True,
   tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.category_investor_count", "Anchor category: number of investors", "anchor", "decimal",
   Unit.COUNT, "Number of investors in the category, as stated in the letter.",
   entity_scoped=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.category_scheme_count", "Anchor category: number of schemes", "anchor", "decimal",
   Unit.COUNT, "Number of schemes the category applied through, as stated in the letter.",
   entity_scoped=True, tiers=((ANCHOR,),), section="IC Note: Anchor")  # fmt: skip
_f("anchor.letter_total_amount", "Anchor allotment total amount", "anchor", "decimal", Unit.INR_CRORE,
   "Total amount allotted to all anchor investors, as printed in the TOTAL row.",
   tiers=((ANCHOR,),), section="IPO Summary: Anchor")  # fmt: skip

# --------------------------------------------------------------------------- rating

_f("rating.agency", "Rating agency", "rating", "text", Unit.TEXT, "Agency that assigned the rating.",
   mandatory=True, if_missing=Severity.BLOCKING, tiers=((RATING,),), section="IC Note: Issuer Long term rating")  # fmt: skip
_f("rating.long_term", "Long-term rating", "rating", "text", Unit.TEXT,
   "Long-term rating grade, e.g. BBB+.", mandatory=True, if_missing=Severity.BLOCKING,
   tiers=((RATING,),), section="IC Note: Issuer Long term rating")  # fmt: skip
_f("rating.outlook", "Rating outlook", "rating", "text", Unit.TEXT,
   "Outlook attached to the long-term rating: Stable, Positive, Negative.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((RATING,),), section="IC Note: Issuer Long term rating")  # fmt: skip
_f("rating.short_term", "Short-term rating", "rating", "text", Unit.TEXT, "Short-term rating grade.",
   tiers=((RATING,),), section="IC Note: Issuer Long term rating")  # fmt: skip
_f("rating.date", "Rating date", "rating", "date", Unit.DATE, "Date of the rating rationale.",
   mandatory=True, tiers=((RATING,),), section="Audit: source dates")  # fmt: skip
_f("rating.facility_amount", "Rated facilities", "rating", "decimal", Unit.INR_CRORE,
   "Total bank facilities rated.", tiers=((RATING,),), section="IC Note: rating")  # fmt: skip
_f("rating.action", "Rating action", "rating", "text", Unit.TEXT,
   "Assigned / reaffirmed / upgraded etc.", tiers=((RATING,),), section="IC Note: rating")  # fmt: skip

# --------------------------------------------------------------------------- snapshots

_f("snapshot.retrieved_at", "Snapshot retrieved at", "market", "datetime", Unit.DATETIME,
   "When the public snapshot was captured (from the page's own print header).",
   tiers=((NSE, RATING),), per_document=True, section="Audit: source dates")  # fmt: skip
_f("market.minimum_order_quantity", "Minimum order quantity (shares)", "market", "decimal",
   Unit.SHARES, "Minimum order size.", tiers=((NSE,), (AD,)), section="IPO Summary: Lot Size")  # fmt: skip
_f("market.tick_size", "Tick size (INR)", "market", "decimal", Unit.INR_PER_SHARE, "Tick size.",
   tiers=((NSE,),), section="IPO Summary")  # fmt: skip

# --------------------------------------------------------------------------- exposure

_f("exposure.capital_market_total", "Capital market exposure", "exposure", "decimal",
   Unit.INR_CRORE, "The bank's capital market exposure at the stated date.", mandatory=True,
   if_missing=Severity.BLOCKING, tiers=((CME,),), section="IPO Summary: Current Exposure")  # fmt: skip
_f("exposure.as_of", "Exposure as of", "exposure", "date", Unit.DATE,
   "Date of the exposure figure.", mandatory=True, tiers=((CME,),), section="Audit: source dates")  # fmt: skip
_f("exposure.limit_regulatory_pct_networth", "Capital market limit, regulatory (% of net worth)",
   "exposure", "decimal", Unit.PERCENT, "Regulatory cap on capital market exposure.",
   mandatory=True, tiers=((CME,),), section="IPO Summary: Limits")  # fmt: skip
_f("exposure.limit_internal_pct_networth", "Capital market limit, internal (% of net worth)",
   "exposure", "decimal", Unit.PERCENT, "Internal cap on capital market exposure.",
   mandatory=True, tiers=((CME,),), section="IPO Summary: Limits")  # fmt: skip
_f("exposure.utilisation_pct_networth", "Limit utilisation (% of net worth)", "exposure",
   "decimal", Unit.PERCENT, "Exposure as a share of net worth, as reported.", tiers=((CME,),),
   section="IPO Summary: Limits")  # fmt: skip

# --------------------------------------------------------------------------- policy
# Candidate rules read from the scanned Investment Policy. Always draft: nothing here is
# active until an authorised person validates it.

_POLICY = "Policy: candidate rule (needs authorised validation)"


def _policy(
    key: str, label: str, unit: Unit, kind: Kind = "decimal", *, mandatory: bool = False
) -> None:
    _f(key, label, "policy", kind, unit, f"{label}, read from the policy clause.",
       mandatory=mandatory, if_missing=Severity.BLOCKING, tiers=((POLICY,),), section=_POLICY)  # fmt: skip


_policy(
    "policy.mainboard.rating_min",
    "Minimum issuer long-term rating",
    Unit.TEXT,
    "text",
    mandatory=True,
)
_policy(
    "policy.mainboard.rating_outlook", "Required rating outlook", Unit.TEXT, "text", mandatory=True
)
_policy(
    "policy.mainboard.post_issue_mcap_min",
    "Minimum post-issue market cap",
    Unit.INR_CRORE,
    mandatory=True,
)
_policy(
    "policy.mainboard.profit_years", "Years of profitability required", Unit.COUNT, mandatory=True
)
_policy(
    "policy.mainboard.profit_years_tech",
    "Years of profitability, tech-led companies",
    Unit.COUNT,
    mandatory=True,
)
_policy(
    "policy.mainboard.free_float_min_pct",
    "Minimum free float post-IPO (%)",
    Unit.PERCENT,
    mandatory=True,
)
_policy(
    "policy.mainboard.bank_holding_max_pct",
    "Bank holding must be below (%)",
    Unit.PERCENT,
    mandatory=True,
)
_policy(
    "policy.mainboard.concentration_max",
    "Maximum industry/group allotment",
    Unit.INR_CRORE,
    mandatory=True,
)
_policy("policy.mainboard.track_record_years", "Minimum track record (years)", Unit.COUNT)
_policy("policy.mainboard.default_lookback_years", "No default in the last (years)", Unit.COUNT)
_policy(
    "policy.mainboard.limit_total_pct_networth",
    "Total IPO limit (% of net worth)",
    Unit.PERCENT,
    mandatory=True,
)
_policy(
    "policy.mainboard.limit_single_pct_networth",
    "Single IPO limit (% of net worth)",
    Unit.PERCENT,
    mandatory=True,
)
_policy(
    "policy.regulatory.single_entity_pct",
    "Regulatory cap per entity (% of paid-up capital and reserves)",
    Unit.PERCENT,
)
_policy(
    "policy.regulatory.aggregate_pct",
    "Regulatory cap, all entities (% of paid-up capital and reserves)",
    Unit.PERCENT,
)
_policy("policy.stop_loss.pct", "Equity IPO stop loss (%)", Unit.PERCENT, mandatory=True)
_policy("policy.stop_loss.basis", "Stop loss measured from", Unit.TEXT, "text", mandatory=True)
_policy("policy.sme.profit_years", "SME: years of profitability required", Unit.COUNT)
_policy("policy.sme.free_float_min_pct", "SME: minimum free float (%)", Unit.PERCENT)
_policy("policy.sme.bank_holding_max_pct", "SME: bank holding must be below (%)", Unit.PERCENT)
_policy("policy.sme.limit_pct_networth", "SME: IPO limit (% of net worth)", Unit.PERCENT)


# --------------------------------------------------------------------------- access


def get_spec(key: str) -> FieldSpec:
    try:
        return _REGISTRY[key]
    except KeyError as exc:
        raise KeyError(f"unknown field key {key!r}: add it to the catalogue first") from exc


def all_specs() -> list[FieldSpec]:
    return list(_REGISTRY.values())


def mandatory_specs() -> list[FieldSpec]:
    return [s for s in _REGISTRY.values() if s.mandatory]


def specs_in_group(group: str) -> list[FieldSpec]:
    return [s for s in _REGISTRY.values() if s.group == group]
