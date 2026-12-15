# Field catalogue

Every fact the extraction layer produces. The financial and policy engines read these keys, in these units. Generated from `app/extraction/catalog.py`; do not edit by hand.

**Conventions**

- Money is stored in **INR crore** (the document's own unit is kept alongside, as `original_unit`).
- A *flow* field needs a period (`FY2026`, or a stub such as `3M_to_2026-06-30`); a *point* field is *as at* a date (`AS_AT_2026-03-31`). Period lengths are never mixed.
- `Sources` lists the authority tiers, most authoritative first. Documents in the same tier are equally authoritative: if they disagree, a person decides.
- A fact with `validation_status = needs_review` is not agreed and must not feed a calculation or a policy decision until a reviewer confirms it. Draft policy rules are always `needs_review`.
- `entity` scoped fields have one value per peer, investor or shareholder; `list` fields have one value per item.

162 fields, 54 mandatory.

## Issuer

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `issuer.name` | Issuer name | text | - | rhp > price band ad / market snapshot / anchor letter | yes (blocking if missing) |
| `issuer.cin` | Corporate identity number | text | - | rhp > price band ad / anchor letter | - |
| `issuer.registered_office` | Registered office | text | - | rhp > price band ad | - |
| `issuer.incorporation_date` | Date of incorporation | date | - | rhp > price band ad | - |
| `issuer.promoters` | Promoters (list) | text | - | rhp > price band ad | - |
| `issuer.business_description` | Business description | text | - | rhp | - |

## The offer

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `issue.ofs_shares` | Offer for Sale (shares) | shares | - | rhp > price band ad / market snapshot | yes (blocking if missing) |
| `issue.fresh_issue_shares` | Fresh issue (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.total_shares` | Total offer (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.net_offer_shares` | Net offer excluding anchor (shares) | shares | - | market snapshot | - |
| `issue.employee_reservation_shares` | Employee reservation (shares) | shares | - | rhp > price band ad / market snapshot | - |
| `issue.employee_discount` | Employee discount (INR per share) | INR_per_share | - | market snapshot / price band ad | - |
| `issue.anchor_shares` | Anchor portion (shares) | shares | - | anchor letter > market snapshot / price band ad | - |
| `issue.qib_shares` | QIB portion excl. anchor (shares) | shares | - | market snapshot | - |
| `issue.nib_shares` | Non-institutional portion (shares) | shares | - | market snapshot | - |
| `issue.nib_large_shares` | NIB above INR 10 lakh (shares) | shares | - | market snapshot | - |
| `issue.nib_small_shares` | NIB INR 2-10 lakh (shares) | shares | - | market snapshot | - |
| `issue.retail_shares` | Retail portion (shares) | shares | - | market snapshot | - |
| `issue.face_value` | Face value (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.price_band_low` | Price band floor (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (blocking if missing) |
| `issue.price_band_high` | Price band cap (INR per share) | INR_per_share | - | rhp > price band ad / market snapshot | yes (blocking if missing) |
| `issue.lot_size` | Bid lot (shares) | shares | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.date_anchor` | Anchor bidding date | date | - | rhp > price band ad / market snapshot > anchor letter | - |
| `issue.date_open` | Bid/offer opening date | date | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.date_close` | Bid/offer closing date | date | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.rhp_date` | RHP date | date | - | rhp | - |
| `issue.listing_exchanges` | Listing exchanges (list) | text | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.lead_managers` | Book running lead managers (list) | text | - | rhp > price band ad / market snapshot | yes (critical if missing) |
| `issue.registrar` | Registrar to the issue | text | - | rhp > market snapshot / price band ad | - |
| `issue.offer_size_floor` | Offer size at floor price | INR_crore | - | price band ad | - |
| `issue.offer_size_cap` | Offer size at cap price | INR_crore | - | price band ad | - |
| `issue.max_bid_qib_shares` | Max bid, QIB (shares) | shares | - | market snapshot | - |
| `issue.max_bid_qib_value` | Max bid, QIB (value) | INR_crore | - | market snapshot | - |
| `issue.selling_shareholder_shares` | Shares offered by a selling shareholder (entity) | shares | - | rhp > price band ad | - |
| `issue.selling_shareholder_waca` | Weighted average cost of acquisition (entity) | INR_per_share | - | rhp > price band ad | - |
| `issue.objects` | Objects of the offer | text | - | rhp | - |
| `issue.offer_expenses` | Estimated offer expenses | INR_crore | - | rhp | - |

## Capital and holdings

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `capital.pre_offer_shares` | Equity shares before the offer | shares | - | rhp > price band ad / market snapshot | yes (blocking if missing) |
| `capital.post_offer_shares` | Equity shares after the offer | shares | - | rhp > price band ad | yes (blocking if missing) |
| `holding.promoter_pre_pct` | Promoter & promoter group, pre-offer (%) | percent | - | rhp | yes (critical if missing) |
| `holding.promoter_pre_shares` | Promoter & promoter group shares, pre-offer | shares | - | rhp | yes (critical if missing) |
| `holding.public_pre_pct` | Public, pre-offer (%) | percent | - | rhp | - |
| `holding.public_pre_shares` | Public shares, pre-offer | shares | - | rhp | - |

## Lock-in

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `lockin.promoter_contribution_pct` | Minimum promoters' contribution (% of post-offer) | percent | - | rhp | - |
| `lockin.promoter_contribution_months` | Promoters' contribution lock-in (months) | months | - | rhp | - |
| `lockin.promoter_excess_months` | Promoter shares above the contribution, lock-in (months) | months | - | rhp | - |
| `lockin.pre_offer_others_months` | Other pre-offer shareholders, lock-in (months) | months | - | rhp | - |
| `lockin.anchor_first_half_days` | Anchor shares, first 50%, lock-in (days) | days | - | rhp | - |
| `lockin.anchor_second_half_days` | Anchor shares, remaining 50%, lock-in (days) | days | - | rhp | - |

## Board of directors

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `director.designation` | Director's designation (entity) | text | - | rhp | - |
| `director.din` | Director identification number (DIN) (entity) | text | - | rhp | - |

## Risk factors

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `risk.factor` | Risk factor (list) | text | - | rhp | - |

## Restated financials

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `fin.revenue_from_operations` | Revenue from operations | INR_crore | FY / stub | rhp > price band ad | yes (critical if missing) |
| `fin.other_income` | Other income | INR_crore | FY / stub | rhp | - |
| `fin.total_income` | Total income | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.cost_of_materials` | Cost of materials consumed | INR_crore | FY / stub | rhp | - |
| `fin.employee_benefit_expenses` | Employee benefit expenses | INR_crore | FY / stub | rhp | - |
| `fin.finance_costs` | Finance costs | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.depreciation_amortisation` | Depreciation and amortisation | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.other_expenses` | Other expenses | INR_crore | FY / stub | rhp | - |
| `fin.total_expenses` | Total expenses | INR_crore | FY / stub | rhp | - |
| `fin.pbt_before_exceptional` | Profit before exceptional items and tax | INR_crore | FY / stub | rhp | - |
| `fin.exceptional_items` | Exceptional items | INR_crore | FY / stub | rhp | - |
| `fin.pbt` | Restated profit before tax | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.tax_current` | Current tax | INR_crore | FY / stub | rhp | - |
| `fin.tax_deferred` | Deferred tax | INR_crore | FY / stub | rhp | - |
| `fin.pat` | Restated profit after tax | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.total_comprehensive_income` | Total comprehensive income | INR_crore | FY / stub | rhp | - |
| `fin.operating_cash_flow` | Net cash from operating activities | INR_crore | FY / stub | rhp | yes (critical if missing) |
| `fin.eps_basic` | Basic EPS (INR) | INR_per_share | FY / stub | rhp | - |
| `fin.eps_diluted` | Diluted EPS (INR) | INR_per_share | FY / stub | rhp | yes (critical if missing) |
| `fin.total_assets` | Total assets | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.total_equity` | Total equity | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.equity_share_capital` | Equity share capital | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.other_equity` | Other equity | INR_crore | as at | rhp | - |
| `fin.borrowings_long_term` | Long-term borrowings | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.borrowings_short_term` | Short-term borrowings | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.lease_liabilities_long_term` | Long-term lease liabilities | INR_crore | as at | rhp | - |
| `fin.lease_liabilities_short_term` | Short-term lease liabilities | INR_crore | as at | rhp | - |
| `fin.cash_and_bank` | Cash and bank balances | INR_crore | as at | rhp | yes (critical if missing) |
| `fin.other_bank_balances` | Other bank balances | INR_crore | as at | rhp | - |
| `fin.inventories` | Inventories | INR_crore | as at | rhp | - |
| `fin.trade_receivables` | Trade receivables | INR_crore | as at | rhp | - |
| `fin.total_current_assets` | Total current assets | INR_crore | as at | rhp | - |
| `fin.total_current_liabilities` | Total current liabilities | INR_crore | as at | rhp | - |
| `fin.total_liabilities` | Total liabilities | INR_crore | as at | rhp | - |

## Contingent liabilities and commitments

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `contingent.total` | Contingent liabilities (total) | INR_crore | as at | rhp | - |
| `contingent.item` | Contingent liability (entity) | INR_crore | as at | rhp | - |
| `contingent.disputed_dues` | Disputed dues not provided for (entity) | INR_crore | as at | rhp | - |
| `contingent.capital_commitments` | Capital commitments | INR_crore | as at | rhp | - |
| `contingent.other_commitments` | Other commitments | INR_crore | as at | rhp | - |

## Valuation, ratios and peers

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `issue.post_offer_market_cap_floor` | Post-offer market cap at floor | INR_crore | - | price band ad | - |
| `issue.post_offer_market_cap_cap` | Post-offer market cap at cap | INR_crore | - | price band ad | - |
| `kpi.ebitda` | EBITDA (reported) | INR_crore | FY / stub | rhp | - |
| `kpi.ebitda_margin` | EBITDA margin (reported, %) | percent | FY / stub | rhp | - |
| `kpi.pat_margin` | PAT margin (reported, %) | percent | FY / stub | rhp | - |
| `kpi.roce` | ROCE (reported, %) | percent | FY / stub | rhp | - |
| `kpi.roe` | ROE (reported, %) | percent | FY / stub | rhp | - |
| `kpi.ronw` | RoNW (reported, %) | percent | FY / stub | rhp | - |
| `kpi.nav_per_share` | NAV per share (reported, INR) | INR_per_share | as at | rhp | - |
| `valuation.eps_weighted_diluted` | Weighted average diluted EPS (INR) | INR_per_share | - | rhp | - |
| `valuation.ronw_weighted` | Weighted average RoNW (%) | percent | - | rhp > price band ad | - |
| `valuation.pe_floor_reported` | P/E at floor price (as published) | times | - | rhp > price band ad | - |
| `valuation.pe_cap_reported` | P/E at cap price (as published) | times | - | rhp > price band ad | - |
| `valuation.peer_pe_high` | Peer P/E, highest | times | - | rhp > price band ad | - |
| `valuation.peer_pe_low` | Peer P/E, lowest | times | - | rhp | - |
| `valuation.peer_pe_average` | Peer P/E, average | times | - | rhp > price band ad | - |
| `peer.pe` | Peer P/E (entity) | times | - | rhp | - |
| `peer.eps_diluted` | Peer diluted EPS (INR) (entity) | INR_per_share | - | rhp | - |
| `peer.ronw` | Peer RoNW (%) (entity) | percent | - | rhp | - |
| `peer.nav_per_share` | Peer NAV per share (INR) (entity) | INR_per_share | - | rhp | - |
| `peer.revenue` | Peer revenue from operations (entity) | INR_crore | - | rhp | - |
| `peer.face_value` | Peer face value (INR) (entity) | INR_per_share | - | rhp | - |
| `peer.closing_price` | Peer closing price (INR) (entity) | INR_per_share | - | rhp | - |

## Anchor investors

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `anchor.total_shares` | Anchor shares allotted (total) | shares | - | anchor letter > market snapshot / price band ad | yes (critical if missing) |
| `anchor.allocation_price` | Anchor allocation price (INR) | INR_per_share | - | anchor letter | yes (critical if missing) |
| `anchor.date` | Anchor allocation date | date | - | anchor letter | yes (critical if missing) |
| `anchor.investor_shares` | Anchor investor: shares allotted (entity) | shares | - | anchor letter | yes (critical if missing) |
| `anchor.investor_pct` | Anchor investor: % of anchor portion (entity) | percent | - | anchor letter | - |
| `anchor.investor_amount` | Anchor investor: amount allotted (entity) | INR_crore | - | anchor letter | - |
| `anchor.category_shares` | Anchor category: shares allotted (entity) | shares | - | anchor letter | - |
| `anchor.category_member_shares` | Anchor category member: shares allotted (entity) | shares | - | anchor letter | - |
| `anchor.category_pct` | Anchor category: % of anchor portion (entity) | percent | - | anchor letter | - |
| `anchor.category_amount` | Anchor category: amount allotted (entity) | INR_crore | - | anchor letter | - |
| `anchor.category_investor_count` | Anchor category: number of investors (entity) | count | - | anchor letter | - |
| `anchor.category_scheme_count` | Anchor category: number of schemes (entity) | count | - | anchor letter | - |
| `anchor.letter_total_amount` | Anchor allotment total amount | INR_crore | - | anchor letter | - |

## Credit rating

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `rating.agency` | Rating agency | text | - | rating rationale | yes (blocking if missing) |
| `rating.long_term` | Long-term rating | text | - | rating rationale | yes (blocking if missing) |
| `rating.outlook` | Rating outlook | text | - | rating rationale | yes (blocking if missing) |
| `rating.short_term` | Short-term rating | text | - | rating rationale | - |
| `rating.date` | Rating date | date | - | rating rationale | yes (critical if missing) |
| `rating.facility_amount` | Rated facilities | INR_crore | - | rating rationale | - |
| `rating.action` | Rating action | text | - | rating rationale | - |

## Market data

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `snapshot.retrieved_at` | Snapshot retrieved at | datetime | - | market snapshot / rating rationale | - |
| `market.minimum_order_quantity` | Minimum order quantity (shares) | shares | - | market snapshot > price band ad | - |
| `market.tick_size` | Tick size (INR) | INR_per_share | - | market snapshot | - |

## Bank exposure

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `exposure.capital_market_total` | Capital market exposure | INR_crore | - | cme exposure | yes (blocking if missing) |
| `exposure.as_of` | Exposure as of | date | - | cme exposure | yes (critical if missing) |
| `exposure.limit_regulatory_pct_networth` | Capital market limit, regulatory (% of net worth) | percent | - | cme exposure | yes (critical if missing) |
| `exposure.limit_internal_pct_networth` | Capital market limit, internal (% of net worth) | percent | - | cme exposure | yes (critical if missing) |
| `exposure.utilisation_pct_networth` | Limit utilisation (% of net worth) | percent | - | cme exposure | - |

## Policy rules (draft; never active until validated)

| Key | Meaning | Unit | Period | Sources | Mandatory |
|---|---|---|---|---|---|
| `policy.mainboard.rating_min` | Minimum issuer long-term rating | text | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.rating_outlook` | Required rating outlook | text | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.post_issue_mcap_min` | Minimum post-issue market cap | INR_crore | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.profit_years` | Years of profitability required | count | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.profit_years_tech` | Years of profitability, tech-led companies | count | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.free_float_min_pct` | Minimum free float post-IPO (%) | percent | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.bank_holding_max_pct` | Bank holding must be below (%) | percent | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.concentration_max` | Maximum industry/group allotment | INR_crore | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.track_record_years` | Minimum track record (years) | count | - | investment policy | - |
| `policy.mainboard.default_lookback_years` | No default in the last (years) | count | - | investment policy | - |
| `policy.mainboard.limit_total_pct_networth` | Total IPO limit (% of net worth) | percent | - | investment policy | yes (blocking if missing) |
| `policy.mainboard.limit_single_pct_networth` | Single IPO limit (% of net worth) | percent | - | investment policy | yes (blocking if missing) |
| `policy.regulatory.single_entity_pct` | Regulatory cap per entity (% of paid-up capital and reserves) | percent | - | investment policy | - |
| `policy.regulatory.aggregate_pct` | Regulatory cap, all entities (% of paid-up capital and reserves) | percent | - | investment policy | - |
| `policy.stop_loss.pct` | Equity IPO stop loss (%) | percent | - | investment policy | yes (blocking if missing) |
| `policy.stop_loss.basis` | Stop loss measured from | text | - | investment policy | yes (blocking if missing) |
| `policy.sme.profit_years` | SME: years of profitability required | count | - | investment policy | - |
| `policy.sme.free_float_min_pct` | SME: minimum free float (%) | percent | - | investment policy | - |
| `policy.sme.bank_holding_max_pct` | SME: bank holding must be below (%) | percent | - | investment policy | - |
| `policy.sme.limit_pct_networth` | SME: IPO limit (% of net worth) | percent | - | investment policy | - |
