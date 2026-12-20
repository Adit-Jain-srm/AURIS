# Field catalogue

Every fact the extraction layer produces. The financial and policy engines read these keys, in these units. Generated from `app/extraction/catalog.py`; do not edit by hand.

**Conventions**

- Money is stored in **INR crore** (the document's own unit is kept alongside, as `original_unit`).
- A *flow* field needs a period (`FY2026`, or a stub such as `3M_to_2026-06-30`); a *point* field is *as at* a date (`AS_AT_2026-03-31`). Period lengths are never mixed.
- `Sources` lists the authority tiers, most authoritative first. Documents in the same tier are equally authoritative: if they disagree, a person decides.
- A fact with `validation_status = needs_review` is not agreed and must not feed a calculation or a policy decision until a reviewer confirms it. Draft policy rules are always `needs_review`.
- `entity` scoped fields have one value per peer, investor or shareholder; `list` fields have one value per item.
- `Output` is where the value goes in the deliverables (IPO Working summary, IC Note section, audit). The mapping is proposed: it has not been checked against an approved sample template.

167 fields, 54 mandatory.

## Issuer

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `issuer.name` | Issuer name | text | - | rhp > price band ad / market snapshot / anchor letter | yes (blocking if missing) | IC Note: Issuer; IPO Summary: Company |
| `issuer.cin` | Corporate identity number | text | - | rhp > price band ad / anchor letter | - | IC Note: Issuer |
| `issuer.registered_office` | Registered office | text | - | rhp > price band ad | - | IC Note: Reg. Office |
| `issuer.incorporation_date` | Date of incorporation | date | - | rhp > price band ad | - | IC Note: Sector / Date of Inc. |
| `issuer.promoters` | Promoters (list) | text | - | rhp > price band ad | - | IC Note: Promoters |
| `issuer.business_description` | Business description | text | - | rhp | - | IC Note: Business |

## The offer

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `issue.ofs_shares` | Offer for Sale (shares) | shares | - | rhp > price band ad / market snapshot | yes (blocking if missing) | IPO Summary: OFS; IC Note: Present Issue |
| `issue.fresh_issue_shares` | Fresh issue (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Fresh Issue |
| `issue.total_shares` | Total offer (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Issue Size |
| `issue.net_offer_shares` | Net offer excluding anchor (shares) | shares | - | market snapshot | - | IPO Summary: Full Book |
| `issue.employee_reservation_shares` | Employee reservation (shares) | shares | - | rhp > price band ad / market snapshot | - | IPO Summary: Employee Reservation |
| `issue.employee_discount` | Employee discount (INR per share) | INR_per_share | - | market snapshot / price band ad | - | IPO Summary: Employee Discount |
| `issue.anchor_shares` | Anchor portion (shares) | shares | - | anchor letter > market snapshot / price band ad | - | IPO Summary: Anchor |
| `issue.qib_shares` | QIB portion excl. anchor (shares) | shares | - | market snapshot | - | IPO Summary: QIB |
| `issue.nib_shares` | Non-institutional portion (shares) | shares | - | market snapshot | - | IPO Summary: NIB |
| `issue.nib_large_shares` | NIB above INR 10 lakh (shares) | shares | - | market snapshot | - | IPO Summary: NIB2 |
| `issue.nib_small_shares` | NIB INR 2-10 lakh (shares) | shares | - | market snapshot | - | IPO Summary: NIB1 |
| `issue.retail_shares` | Retail portion (shares) | shares | - | market snapshot | - | IPO Summary: Retail |
| `issue.face_value` | Face value (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Face Value |
| `issue.price_band_low` | Price band floor (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (blocking if missing) | IPO Summary: Lower Band |
| `issue.price_band_high` | Price band cap (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (blocking if missing) | IPO Summary: Upper Band |
| `issue.lot_size` | Bid lot (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Lot Size |
| `issue.date_anchor` | Anchor bidding date | date | - | rhp > price band ad / market snapshot > anchor letter | - | IC Note: Issue dates |
| `issue.date_open` | Bid/offer opening date | date | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Issue Opening Day |
| `issue.date_close` | Bid/offer closing date | date | - | rhp > price band ad / market snapshot | yes (critical if missing) | IPO Summary: Issue Closing Day |
| `issue.rhp_date` | RHP date | date | - | rhp | - | Audit: source dates |
| `issue.listing_exchanges` | Listing exchanges (list) | text | - | rhp > price band ad / market snapshot | yes (critical if missing) | IC Note: Listing Proposed |
| `issue.lead_managers` | Book running lead managers (list) | text | - | rhp > price band ad / market snapshot | yes (critical if missing) | IC Note: Lead Manager / Book Runner |
| `issue.registrar` | Registrar to the issue | text | - | rhp > market snapshot / price band ad | - | IC Note: Registrar |
| `issue.offer_size_floor` | Offer size at floor price | INR_crore | - | price band ad | - | IPO Summary: Size (Lower Price) |
| `issue.offer_size_cap` | Offer size at cap price | INR_crore | - | price band ad | - | IPO Summary: Issue Size |
| `issue.max_bid_qib_shares` | Max bid, QIB (shares) | shares | - | market snapshot | - | IPO Summary: Max Application |
| `issue.max_bid_qib_value` | Max bid, QIB (value) | INR_crore | - | market snapshot | - | IPO Summary: Max Value |
| `issue.selling_shareholder_shares` | Shares offered by a selling shareholder (entity) | shares | - | rhp > price band ad | - | IC Note: Promoter selling |
| `issue.selling_shareholder_waca` | Weighted average cost of acquisition (entity) | INR_per_share | - | rhp > price band ad | - | IC Note: Valuation |
| `issue.objects` | Objects of the offer | text | - | rhp | - | IC Note: Objects of the Issue |
| `issue.offer_expenses` | Estimated offer expenses | INR_crore | - | rhp | - | IC Note: Objects of the Issue |

## Capital and holdings

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `capital.pre_offer_shares` | Equity shares before the offer | shares | - | rhp > price band ad / market snapshot | yes (blocking if missing) | IPO Summary: Pre Issue Equity Shares |
| `capital.post_offer_shares` | Equity shares after the offer | shares | - | rhp > price band ad | yes (blocking if missing) | IPO Summary: Post Issue Equity Shares |
| `holding.promoter_pre_pct` | Promoter & promoter group, pre-offer (%) | percent | - | rhp | yes (critical if missing) | IPO Summary: Shareholding of Promoters |
| `holding.promoter_pre_shares` | Promoter & promoter group shares, pre-offer | shares | - | rhp | yes (critical if missing) | IPO Summary: Shareholding of Promoters |
| `holding.public_pre_pct` | Public, pre-offer (%) | percent | - | rhp | - | IPO Summary: Shareholding of Public |
| `holding.public_pre_shares` | Public shares, pre-offer | shares | - | rhp | - | IPO Summary: Shareholding of Public |
| `holding.free_float_shares` | Post-issue free float shares | shares | - | market snapshot | - | IPO Summary: Post-issue free float |
| `holding.bank_existing_shares` | Bank existing shares | shares | - | cme exposure | - | IC Note: Bank holding |
| `holding.bank_proposed_allotment_shares` | Bank proposed allotment shares | shares | - | cme exposure | - | IC Note: Bank holding |

## Lock-in

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `lockin.promoter_contribution_pct` | Minimum promoters' contribution (% of post-offer) | percent | - | rhp | - | IC Note: Lock-in |
| `lockin.promoter_contribution_months` | Promoters' contribution lock-in (months) | months | - | rhp | - | IC Note: Lock-in |
| `lockin.promoter_excess_months` | Promoter shares above the contribution, lock-in (months) | months | - | rhp | - | IC Note: Lock-in |
| `lockin.pre_offer_others_months` | Other pre-offer shareholders, lock-in (months) | months | - | rhp | - | IC Note: Lock-in |
| `lockin.anchor_first_half_days` | Anchor shares, first 50%, lock-in (days) | days | - | rhp | - | IC Note: Lock-in |
| `lockin.anchor_second_half_days` | Anchor shares, remaining 50%, lock-in (days) | days | - | rhp | - | IC Note: Lock-in |

## Board of directors

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `director.designation` | Director's designation (entity) | text | - | rhp | - | IC Note: Board of Directors |
| `director.din` | Director identification number (DIN) (entity) | text | - | rhp | - | IC Note: Board of Directors |

## Risk factors

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `risk.factor` | Risk factor (list) | text | - | rhp | - | IC Note: Key Risks |

## Strengths and strategies

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `business.strength` | Competitive strength (list) | text | - | rhp | - | IC Note: COMPETITIVE STRENGTHS |
| `business.strategy` | Business strategy (list) | text | - | rhp | - | IC Note: Key Business Strategies |

## Restated financials

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `fin.revenue_from_operations` | Revenue from operations | INR_crore | FY / stub | rhp > price band ad | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.other_income` | Other income | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_income` | Total income | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.cost_of_materials` | Cost of materials consumed | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.employee_benefit_expenses` | Employee benefit expenses | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.finance_costs` | Finance costs | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.depreciation_amortisation` | Depreciation and amortisation | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.other_expenses` | Other expenses | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_expenses` | Total expenses | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.pbt_before_exceptional` | Profit before exceptional items and tax | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.exceptional_items` | Exceptional items | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.pbt` | Restated profit before tax | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.tax_current` | Current tax | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.tax_deferred` | Deferred tax | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.pat` | Restated profit after tax | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_comprehensive_income` | Total comprehensive income | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.operating_cash_flow` | Net cash from operating activities | INR_crore | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.eps_basic` | Basic EPS (INR) | INR_per_share | FY / stub | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.eps_diluted` | Diluted EPS (INR) | INR_per_share | FY / stub | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_assets` | Total assets | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_equity` | Total equity | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.equity_share_capital` | Equity share capital | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.other_equity` | Other equity | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.borrowings_long_term` | Long-term borrowings | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.borrowings_short_term` | Short-term borrowings | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.lease_liabilities_long_term` | Long-term lease liabilities | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.lease_liabilities_short_term` | Short-term lease liabilities | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.cash_and_bank` | Cash and bank balances | INR_crore | as at | rhp | yes (critical if missing) | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.other_bank_balances` | Other bank balances | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.inventories` | Inventories | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.trade_receivables` | Trade receivables | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_current_assets` | Total current assets | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_current_liabilities` | Total current liabilities | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |
| `fin.total_liabilities` | Total liabilities | INR_crore | as at | rhp | - | IC Note: Key Financial Numbers; IPO Working: financials |

## Contingent liabilities and commitments

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `contingent.total` | Contingent liabilities (total) | INR_crore | as at | rhp | - | IC Note: Contingent Liabilities |
| `contingent.item` | Contingent liability (entity) | INR_crore | as at | rhp | - | IC Note: Contingent Liabilities |
| `contingent.disputed_dues` | Disputed dues not provided for (entity) | INR_crore | as at | rhp | - | IC Note: Contingent Liabilities |
| `contingent.capital_commitments` | Capital commitments | INR_crore | as at | rhp | - | IC Note: Contingent Liabilities |
| `contingent.other_commitments` | Other commitments | INR_crore | as at | rhp | - | IC Note: Contingent Liabilities |

## Valuation, ratios and peers

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `issue.post_offer_market_cap_floor` | Post-offer market cap at floor | INR_crore | - | price band ad | - | IPO Summary: Post Issue Market Cap |
| `issue.post_offer_market_cap_cap` | Post-offer market cap at cap | INR_crore | - | price band ad | - | IPO Summary: Post Issue Market Cap |
| `kpi.ebitda` | EBITDA (reported) | INR_crore | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.ebitda_margin` | EBITDA margin (reported, %) | percent | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.pat_margin` | PAT margin (reported, %) | percent | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.roce` | ROCE (reported, %) | percent | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.roe` | ROE (reported, %) | percent | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.ronw` | RoNW (reported, %) | percent | FY / stub | rhp | - | IC Note: Key Financial Numbers |
| `kpi.nav_per_share` | NAV per share (reported, INR) | INR_per_share | as at | rhp | - | IC Note: Peer Comparison |
| `valuation.eps_weighted_diluted` | Weighted average diluted EPS (INR) | INR_per_share | - | rhp | - | IC Note: EPS |
| `valuation.ronw_weighted` | Weighted average RoNW (%) | percent | - | rhp > price band ad | - | IC Note: Valuation |
| `valuation.pe_floor_reported` | P/E at floor price (as published) | times | - | rhp > price band ad | - | IPO Summary: P/E at Lower Band |
| `valuation.pe_cap_reported` | P/E at cap price (as published) | times | - | rhp > price band ad | - | IPO Summary: P/E at Upper Band |
| `valuation.peer_pe_high` | Peer P/E, highest | times | - | rhp > price band ad | - | IC Note: Peer Comparison |
| `valuation.peer_pe_low` | Peer P/E, lowest | times | - | rhp | - | IC Note: Peer Comparison |
| `valuation.peer_pe_average` | Peer P/E, average | times | - | rhp > price band ad | - | IC Note: Peer Comparison |
| `peer.pe` | Peer P/E (entity) | times | - | rhp | - | IC Note: Peer Comparison |
| `peer.eps_diluted` | Peer diluted EPS (INR) (entity) | INR_per_share | - | rhp | - | IC Note: Peer Comparison |
| `peer.ronw` | Peer RoNW (%) (entity) | percent | - | rhp | - | IC Note: Peer Comparison |
| `peer.nav_per_share` | Peer NAV per share (INR) (entity) | INR_per_share | - | rhp | - | IC Note: Peer Comparison |
| `peer.revenue` | Peer revenue from operations (entity) | INR_crore | - | rhp | - | IC Note: Peer Comparison |
| `peer.face_value` | Peer face value (INR) (entity) | INR_per_share | - | rhp | - | IC Note: Peer Comparison |
| `peer.closing_price` | Peer closing price (INR) (entity) | INR_per_share | - | rhp | - | IC Note: Peer Comparison |

## Anchor investors

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `anchor.total_shares` | Anchor shares allotted (total) | shares | - | anchor letter > market snapshot / price band ad | yes (critical if missing) | IPO Summary: Anchor |
| `anchor.allocation_price` | Anchor allocation price (INR) | INR_per_share | - | anchor letter | yes (critical if missing) | IC Note: Anchor |
| `anchor.date` | Anchor allocation date | date | - | anchor letter | yes (critical if missing) | Audit: source dates |
| `anchor.investor_shares` | Anchor investor: shares allotted (entity) | shares | - | anchor letter | yes (critical if missing) | IC Note: Anchor |
| `anchor.investor_pct` | Anchor investor: % of anchor portion (entity) | percent | - | anchor letter | - | IC Note: Anchor |
| `anchor.investor_amount` | Anchor investor: amount allotted (entity) | INR_crore | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_shares` | Anchor category: shares allotted (entity) | shares | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_member_shares` | Anchor category member: shares allotted (entity) | shares | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_pct` | Anchor category: % of anchor portion (entity) | percent | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_amount` | Anchor category: amount allotted (entity) | INR_crore | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_investor_count` | Anchor category: number of investors (entity) | count | - | anchor letter | - | IC Note: Anchor |
| `anchor.category_scheme_count` | Anchor category: number of schemes (entity) | count | - | anchor letter | - | IC Note: Anchor |
| `anchor.letter_total_amount` | Anchor allotment total amount | INR_crore | - | anchor letter | - | IPO Summary: Anchor |

## Credit rating

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `rating.agency` | Rating agency | text | - | rating rationale | yes (blocking if missing) | IC Note: Issuer Long term rating |
| `rating.long_term` | Long-term rating | text | - | rating rationale | yes (blocking if missing) | IC Note: Issuer Long term rating |
| `rating.outlook` | Rating outlook | text | - | rating rationale | yes (blocking if missing) | IC Note: Issuer Long term rating |
| `rating.short_term` | Short-term rating | text | - | rating rationale | - | IC Note: Issuer Long term rating |
| `rating.date` | Rating date | date | - | rating rationale | yes (critical if missing) | Audit: source dates |
| `rating.facility_amount` | Rated facilities | INR_crore | - | rating rationale | - | IC Note: rating |
| `rating.action` | Rating action | text | - | rating rationale | - | IC Note: rating |

## Market data

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `snapshot.retrieved_at` | Snapshot retrieved at | datetime | - | market snapshot / rating rationale | - | Audit: source dates |
| `market.minimum_order_quantity` | Minimum order quantity (shares) | shares | - | market snapshot > price band ad | - | IPO Summary: Lot Size |
| `market.tick_size` | Tick size (INR) | INR_per_share | - | market snapshot | - | IPO Summary |

## Bank exposure

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `exposure.capital_market_total` | Capital market exposure | INR_crore | - | cme exposure | yes (blocking if missing) | IPO Summary: Current Exposure |
| `exposure.as_of` | Exposure as of | date | - | cme exposure | yes (critical if missing) | Audit: source dates |
| `exposure.limit_regulatory_pct_networth` | Capital market limit, regulatory (% of net worth) | percent | - | cme exposure | yes (critical if missing) | IPO Summary: Limits |
| `exposure.limit_internal_pct_networth` | Capital market limit, internal (% of net worth) | percent | - | cme exposure | yes (critical if missing) | IPO Summary: Limits |
| `exposure.utilisation_pct_networth` | Limit utilisation (% of net worth) | percent | - | cme exposure | - | IPO Summary: Limits |

## Policy rules (draft; never active until validated)

| Key | Meaning | Unit | Period | Sources | Mandatory | Output |
|---|---|---|---|---|---|---|
| `policy.mainboard.rating_min` | Minimum issuer long-term rating | text | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.rating_outlook` | Required rating outlook | text | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.post_issue_mcap_min` | Minimum post-issue market cap | INR_crore | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.profit_years` | Years of profitability required | count | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.profit_years_tech` | Years of profitability, tech-led companies | count | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.free_float_min_pct` | Minimum free float post-IPO (%) | percent | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.bank_holding_max_pct` | Bank holding must be below (%) | percent | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.concentration_max` | Maximum industry/group allotment | INR_crore | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.track_record_years` | Minimum track record (years) | count | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.default_lookback_years` | No default in the last (years) | count | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.limit_total_pct_networth` | Total IPO limit (% of net worth) | percent | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.mainboard.limit_single_pct_networth` | Single IPO limit (% of net worth) | percent | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.regulatory.single_entity_pct` | Regulatory cap per entity (% of paid-up capital and reserves) | percent | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.regulatory.aggregate_pct` | Regulatory cap, all entities (% of paid-up capital and reserves) | percent | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.stop_loss.pct` | Equity IPO stop loss (%) | percent | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.stop_loss.basis` | Stop loss measured from | text | - | investment policy | yes (blocking if missing) | Policy: candidate rule (needs authorised validation) |
| `policy.sme.profit_years` | SME: years of profitability required | count | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.sme.free_float_min_pct` | SME: minimum free float (%) | percent | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.sme.bank_holding_max_pct` | SME: bank holding must be below (%) | percent | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
| `policy.sme.limit_pct_networth` | SME: IPO limit (% of net worth) | percent | - | investment policy | - | Policy: candidate rule (needs authorised validation) |
