"""Checks that facts can all be true at once.

These are consistency checks on extracted values (does the anchor list add up to its printed
total? does offer size equal shares times price?). They compute nothing that reaches a report:
the financial engine owns every number that is calculated. A failed check is reported as an
exception for a person to look at, never silently corrected.

Money is compared in INR crore using exact Decimal arithmetic, at the precision the document
printed (so a figure printed to two decimals in INR million is allowed to differ by half of the
last printed digit, and no more).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from app.extraction.findings import Finding
from app.extraction.types import Candidate
from app.extraction.units import Unit, normalize
from app.models import ExceptionKind, Severity, ValidationStatus

ZERO = Decimal(0)


def _tolerance(candidate: Candidate) -> Decimal:
    """Half of the last printed digit, expressed in the candidate's normalized unit."""
    if candidate.decimals is None or not isinstance(candidate.value, Decimal):
        return ZERO
    printed_half = Decimal(5) * Decimal(10) ** (-candidate.decimals - 1)
    normalized, _unit = normalize(printed_half, candidate.unit)
    return normalized


def _value(candidate: Candidate) -> Decimal | None:
    value, _unit = candidate.normalized()
    return value if isinstance(value, Decimal) else None


class _Facts:
    """Valid candidates indexed for lookup by key / period / entity."""

    def __init__(self, candidates: list[Candidate]) -> None:
        self.candidates = candidates
        self.index: dict[tuple[str, str | None], list[int]] = defaultdict(list)
        for i, c in enumerate(candidates):
            if c.status == ValidationStatus.VALID and isinstance(c.value, Decimal):
                self.index[(c.field_key, c.period.label if c.period else None)].append(i)

    def get(self, key: str, period: str | None = None) -> tuple[int, Decimal] | None:
        ids = self.index.get((key, period))
        if not ids:
            return None
        value = _value(self.candidates[ids[0]])
        return (ids[0], value) if value is not None else None

    def all_of(self, key: str) -> list[int]:
        return [i for (k, _p), ids in self.index.items() if k == key for i in ids]


def _finding(
    title: str,
    detail: str,
    indexes: list[int],
    *,
    key: str | None = None,
    severity: Severity = Severity.CRITICAL,
    kind: ExceptionKind = ExceptionKind.VALIDATION_FAILURE,
    data: dict[str, object] | None = None,
) -> Finding:
    return Finding(kind, severity, title, detail, key, indexes, data or {})


def _close(a: Decimal, b: Decimal, tolerance: Decimal) -> bool:
    return abs(a - b) <= tolerance


# --------------------------------------------------------------------------- anchor book


def _anchor_checks(facts: _Facts) -> list[Finding]:
    findings: list[Finding] = []
    cands = facts.candidates
    rows = [i for i in facts.all_of("anchor.investor_shares")]
    total = next(
        (
            i
            for i in facts.all_of("anchor.total_shares")
            if "TOTAL" in str(cands[i].details.get("source", ""))
        ),
        None,
    )
    if rows and total is not None:
        total_value = _value(cands[total])
        row_sum = sum((_value(cands[i]) or ZERO) for i in rows)
        if total_value is not None and row_sum != total_value:
            findings.append(
                _finding(
                    "Anchor allotments do not add up to the printed total",
                    f"{len(rows)} investor rows total {row_sum:,} shares; the letter's TOTAL row says {total_value:,}.",
                    [*rows[:1], total],
                    key="anchor.investor_shares",
                    data={"row_sum": str(row_sum), "printed_total": str(total_value)},
                )
            )
    amounts = facts.all_of("anchor.investor_amount")
    letter_total = facts.get("anchor.letter_total_amount")
    if amounts and letter_total is not None:
        amount_sum = sum((_value(cands[i]) or ZERO) for i in amounts)
        if amount_sum != letter_total[1]:
            findings.append(
                _finding(
                    "Anchor amounts do not add up to the printed total",
                    f"Rows total INR {amount_sum} crore; the TOTAL row says INR {letter_total[1]} crore.",
                    [amounts[0], letter_total[0]],
                    key="anchor.investor_amount",
                )
            )
    price = facts.get("anchor.allocation_price")
    if price is not None:
        by_entity = {cands[i].entity: i for i in rows}
        for i in amounts:
            entity = cands[i].entity
            share_index = by_entity.get(entity)
            if share_index is None:
                continue
            shares, amount = _value(cands[share_index]), _value(cands[i])
            if shares is None or amount is None:
                continue
            expected, _u = normalize(shares * price[1], Unit.INR)
            if amount != expected:
                findings.append(
                    _finding(
                        f"{entity}: amount is not shares x allocation price",
                        f"{shares:,} shares x INR {price[1]} = INR {expected} crore; the letter prints INR {amount} crore.",
                        [share_index, i],
                        key="anchor.investor_amount",
                    )
                )
    pcts = facts.all_of("anchor.investor_pct")
    if pcts:
        pct_sum = sum((_value(cands[i]) or ZERO) for i in pcts)
        allowed = Decimal("0.005") * len(pcts)  # each printed to 2 decimals
        if abs(pct_sum - Decimal(100)) > allowed:
            findings.append(
                _finding(
                    "Anchor percentages do not add up to 100%",
                    f"The {len(pcts)} printed percentages sum to {pct_sum}.",
                    pcts[:1],
                    key="anchor.investor_pct",
                )
            )
    for name in {
        cands[i].entity for i in facts.all_of("anchor.category_shares") if cands[i].entity
    }:
        members = [
            i
            for i in facts.all_of("anchor.category_member_shares")
            if cands[i].details.get("category") == name
        ]
        totals = [i for i in facts.all_of("anchor.category_shares") if cands[i].entity == name]
        if not members or not totals:
            continue
        member_sum = sum((_value(cands[i]) or ZERO) for i in members)
        for t in totals:
            printed = _value(cands[t])
            if printed is not None and printed != member_sum:
                findings.append(
                    _finding(
                        f"{name}: scheme rows do not add up",
                        f"{len(members)} rows total {member_sum:,}; the letter states {printed:,}.",
                        [members[0], t],
                        key="anchor.category_shares",
                    )
                )
    return findings


# --------------------------------------------------------------------------- offer structure


def _offer_checks(facts: _Facts) -> list[Finding]:
    findings: list[Finding] = []
    get = facts.get
    categories = [
        get(k)
        for k in (
            "issue.qib_shares",
            "issue.nib_shares",
            "issue.retail_shares",
            "issue.employee_reservation_shares",
        )
    ]
    net = get("issue.net_offer_shares")
    if net is not None and all(c is not None for c in categories):
        present = [c for c in categories if c is not None]
        if sum((v for _i, v in present), ZERO) != net[1]:
            findings.append(
                _finding(
                    "Offer categories do not add up to the net offer",
                    f"QIB + NIB + retail + employee = {sum((v for _i, v in present), ZERO):,}; the net offer is {net[1]:,}.",
                    [i for i, _v in present] + [net[0]],
                    key="issue.net_offer_shares",
                )
            )
    large, small, nib = (
        get("issue.nib_large_shares"),
        get("issue.nib_small_shares"),
        get("issue.nib_shares"),
    )
    if large and small and nib and large[1] + small[1] != nib[1]:
        findings.append(
            _finding(
                "Non-institutional sub-categories do not add up",
                f"{large[1]:,} + {small[1]:,} != {nib[1]:,}.",
                [large[0], small[0], nib[0]],
                key="issue.nib_shares",
            )
        )
    total, anchor = get("issue.total_shares"), get("issue.anchor_shares")
    if net and anchor and total and net[1] + anchor[1] != total[1]:
        findings.append(
            _finding(
                "Net offer plus anchor portion is not the total offer",
                f"{net[1]:,} + {anchor[1]:,} != {total[1]:,}.",
                [net[0], anchor[0], total[0]],
                key="issue.total_shares",
            )
        )
    ofs, fresh = get("issue.ofs_shares"), get("issue.fresh_issue_shares")
    if total and ofs and fresh and ofs[1] + fresh[1] != total[1]:
        findings.append(
            _finding(
                "Fresh issue plus offer for sale is not the total offer",
                f"{fresh[1]:,} + {ofs[1]:,} != {total[1]:,}.",
                [fresh[0], ofs[0], total[0]],
                key="issue.total_shares",
            )
        )
    # Share ledger: an offer for sale moves existing shares; only a fresh issue adds new ones.
    pre, post = get("capital.pre_offer_shares"), get("capital.post_offer_shares")
    if pre and post and fresh and pre[1] + fresh[1] != post[1]:
        findings.append(
            _finding(
                "Share ledger does not balance: pre-offer shares plus fresh issue is not post-offer",
                f"{pre[1]:,} + {fresh[1]:,} = {pre[1] + fresh[1]:,}; the post-offer share count is {post[1]:,}. "
                "Check whether the counts use the same denominator (fully diluted, or before a split or bonus).",
                [pre[0], fresh[0], post[0]],
                key="capital.post_offer_shares",
                data={"pre": str(pre[1]), "fresh": str(fresh[1]), "post": str(post[1])},
            )
        )
    elif pre and post and fresh is None and post[1] < pre[1]:
        findings.append(
            _finding(
                "Post-offer share count is below the pre-offer count",
                f"Pre-offer {pre[1]:,}, post-offer {post[1]:,}: an IPO cannot reduce the share count.",
                [pre[0], post[0]],
                key="capital.post_offer_shares",
            )
        )
    sellers = facts.all_of("issue.selling_shareholder_shares")
    if sellers and ofs:
        by_doc: dict[str, Decimal] = defaultdict(lambda: ZERO)
        first: dict[str, int] = {}
        for i in sellers:
            candidate = facts.candidates[i]
            doc = candidate.document_ref or candidate.source_type.value
            by_doc[doc] += _value(candidate) or ZERO
            first.setdefault(doc, i)
        most = max(by_doc.values())
        # A document whose sellers add up to the whole offer for sale holds the complete list.
        # If it also has a shorter summary (the RHP cover), another document listing exactly
        # that summary (an advertisement) is a summary too, not a misread table.
        summary: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for i in sellers:
            candidate = facts.candidates[i]
            if not candidate.details.get("complete_list"):
                summary[candidate.document_ref or candidate.source_type.value] += (
                    _value(candidate) or ZERO
                )
        complete = next((d for d, total in by_doc.items() if total == ofs[1]), None)
        for doc, seller_total in by_doc.items():
            if complete is not None and doc != complete and seller_total == summary[complete]:
                findings.append(
                    _finding(
                        "A document lists only some of the selling shareholders",
                        f"{doc} lists the same sellers as the summary in {complete} "
                        f"({seller_total:,} of {ofs[1]:,} shares); the complete list there "
                        "accounts for the whole offer for sale.",
                        [first[doc], first[complete]],
                        key="issue.selling_shareholder_shares",
                        severity=Severity.INFORMATIONAL,
                        kind=ExceptionKind.UNSUPPORTED_VALUE,
                    )
                )
            elif seller_total > ofs[1]:
                findings.append(
                    _finding(
                        "Selling shareholders offer more shares than the offer for sale",
                        f"In {doc} the listed sellers offer {seller_total:,} shares; the offer for sale is {ofs[1]:,}.",
                        [first[doc], ofs[0]],
                        key="issue.selling_shareholder_shares",
                    )
                )
            elif seller_total < most:
                findings.append(
                    _finding(
                        "A document lists fewer selling shareholders than another",
                        f"{doc} lists sellers totalling {seller_total:,} shares; another document lists {most:,}. "
                        "Some table rows were probably not read: compare against the page image.",
                        [first[doc], ofs[0]],
                        key="issue.selling_shareholder_shares",
                        severity=Severity.CONDITIONAL,
                        kind=ExceptionKind.LOW_CONFIDENCE,
                    )
                )
            elif seller_total < ofs[1]:
                findings.append(
                    _finding(
                        "Listed selling shareholders account for part of the offer for sale",
                        f"In {doc} the listed sellers offer {seller_total:,} of {ofs[1]:,} shares "
                        f"({ofs[1] - seller_total:,} not listed). Some sellers in the complete list were "
                        "probably not read: compare against the page image.",
                        [first[doc], ofs[0]],
                        key="issue.selling_shareholder_shares",
                        severity=Severity.INFORMATIONAL,
                        kind=ExceptionKind.UNSUPPORTED_VALUE,
                    )
                )
    low, high = get("issue.price_band_low"), get("issue.price_band_high")
    face, lot = get("issue.face_value"), get("issue.lot_size")
    if low and high and low[1] >= high[1]:
        findings.append(
            _finding(
                "Price band floor is not below the cap",
                f"{low[1]} to {high[1]}.",
                [low[0], high[0]],
                key="issue.price_band_low",
                severity=Severity.BLOCKING,
            )
        )
    if low and face and face[1] > low[1]:
        findings.append(
            _finding(
                "Face value is above the price band floor",
                f"Face value {face[1]}, floor {low[1]}.",
                [face[0], low[0]],
                key="issue.face_value",
            )
        )
    if high and lot and lot[1] * high[1] > Decimal(200000):
        findings.append(
            _finding(
                "Minimum bid lot exceeds INR 2 lakh at the cap price",
                f"{lot[1]} shares x {high[1]} = {lot[1] * high[1]}; a retail bid may not exceed INR 2,00,000.",
                [lot[0], high[0]],
                key="issue.lot_size",
                severity=Severity.CONDITIONAL,
            )
        )
    return findings


def _published_size_checks(facts: _Facts) -> list[Finding]:
    """Offer size and market capitalisation as published against shares x price."""
    findings: list[Finding] = []
    get = facts.get
    ofs, emp, disc = (
        get("issue.ofs_shares"),
        get("issue.employee_reservation_shares"),
        get("issue.employee_discount"),
    )
    post = get("capital.post_offer_shares")
    for band, size_key, cap_key in (
        ("issue.price_band_high", "issue.offer_size_cap", "issue.post_offer_market_cap_cap"),
        ("issue.price_band_low", "issue.offer_size_floor", "issue.post_offer_market_cap_floor"),
    ):
        price, size, cap = get(band), get(size_key), get(cap_key)
        if price and ofs and size:
            employee_value = (emp[1] * disc[1]) if emp and disc else ZERO
            expected, _u = normalize(ofs[1] * price[1] - employee_value, Unit.INR)
            tol = _tolerance(facts.candidates[size[0]])
            if not _close(expected, size[1], tol):
                findings.append(
                    _finding(
                        "Published offer size differs from shares x price",
                        f"{ofs[1]:,} shares at {price[1]} (less employee discount) = INR {expected} crore; published INR {size[1]} crore.",
                        [size[0], price[0], ofs[0]],
                        key=size_key,
                    )
                )
        if price and post and cap:
            expected, _u = normalize(post[1] * price[1], Unit.INR)
            if not _close(expected, cap[1], _tolerance(facts.candidates[cap[0]])):
                findings.append(
                    _finding(
                        "Published market capitalisation differs from post-offer shares x price",
                        f"{post[1]:,} shares x {price[1]} = INR {expected} crore; published INR {cap[1]} crore.",
                        [cap[0], price[0], post[0]],
                        key=cap_key,
                    )
                )
    return findings


# --------------------------------------------------------------------------- statements


def _statement_checks(facts: _Facts) -> list[Finding]:
    findings: list[Finding] = []
    cands = facts.candidates
    periods = {
        c.period.label
        for c in cands
        if c.field_key.startswith(("fin.", "kpi.")) and c.period and c.period.kind != "AS_AT"
    }
    for label in sorted(periods):
        rev, other, total = (
            facts.get(k, label)
            for k in ("fin.revenue_from_operations", "fin.other_income", "fin.total_income")
        )
        if (
            rev
            and other
            and total
            and not _close(rev[1] + other[1], total[1], _tolerance(cands[total[0]]) * 2)
        ):
            findings.append(
                _finding(
                    f"{label}: revenue + other income is not total income",
                    f"{rev[1]} + {other[1]} = {rev[1] + other[1]} crore; total income is {total[1]} crore.",
                    [rev[0], other[0], total[0]],
                    key="fin.total_income",
                )
            )
        tot_inc, tot_exp, pbt_pre = (
            facts.get(k, label)
            for k in ("fin.total_income", "fin.total_expenses", "fin.pbt_before_exceptional")
        )
        if (
            tot_inc
            and tot_exp
            and pbt_pre
            and not _close(tot_inc[1] - tot_exp[1], pbt_pre[1], _tolerance(cands[pbt_pre[0]]) * 2)
        ):
            findings.append(
                _finding(
                    f"{label}: total income - total expenses is not profit before exceptional items",
                    f"{tot_inc[1]} - {tot_exp[1]} != {pbt_pre[1]} crore.",
                    [tot_inc[0], tot_exp[0], pbt_pre[0]],
                    key="fin.pbt_before_exceptional",
                )
            )
        pbt, exc = facts.get("fin.pbt", label), facts.get("fin.exceptional_items", label)
        if (
            pbt_pre
            and exc
            and pbt
            and not _close(pbt_pre[1] - exc[1], pbt[1], _tolerance(cands[pbt[0]]) * 2)
        ):
            findings.append(
                _finding(
                    f"{label}: profit before tax does not follow from exceptional items",
                    f"{pbt_pre[1]} - {exc[1]} != {pbt[1]} crore.",
                    [pbt_pre[0], exc[0], pbt[0]],
                    key="fin.pbt",
                )
            )
        basic, diluted = facts.get("fin.eps_basic", label), facts.get("fin.eps_diluted", label)
        if basic and diluted:
            if diluted[1] > basic[1] and basic[1] > 0:
                findings.append(
                    _finding(
                        f"{label}: diluted EPS is above basic EPS",
                        f"Diluted {diluted[1]}, basic {basic[1]}.",
                        [basic[0], diluted[0]],
                        key="fin.eps_diluted",
                        severity=Severity.CONDITIONAL,
                    )
                )
            elif diluted[1] > 0 and basic[1] / diluted[1] > Decimal("1.5"):
                findings.append(
                    _finding(
                        f"{label}: basic and diluted EPS are far apart",
                        f"Basic {basic[1]} against diluted {diluted[1]}: a ratio of {basic[1] / diluted[1]:.1f}. "
                        "Per-share figures can differ by this much after a share split or bonus; confirm the source.",
                        [basic[0], diluted[0]],
                        key="fin.eps_basic",
                        severity=Severity.INFORMATIONAL,
                        kind=ExceptionKind.UNSUPPORTED_VALUE,
                    )
                )
        # Reported margins and EBITDA against the statement lines they are defined from.
        ebitda, margin = facts.get("kpi.ebitda", label), facts.get("kpi.ebitda_margin", label)
        if ebitda and margin and rev and rev[1] != 0:
            computed = ebitda[1] / rev[1] * 100
            if abs(computed - margin[1]) > Decimal("0.006"):
                findings.append(
                    _finding(
                        f"{label}: reported EBITDA margin differs from EBITDA / revenue",
                        f"Reported {margin[1]}%, EBITDA / revenue = {computed:.3f}%.",
                        [ebitda[0], margin[0], rev[0]],
                        key="kpi.ebitda_margin",
                        severity=Severity.CONDITIONAL,
                    )
                )
        pat, pat_margin, inc = (
            facts.get("fin.pat", label),
            facts.get("kpi.pat_margin", label),
            facts.get("fin.total_income", label),
        )
        if (
            pat
            and pat_margin
            and inc
            and inc[1] != 0
            and abs(pat[1] / inc[1] * 100 - pat_margin[1]) > Decimal("0.006")
        ):
            findings.append(
                _finding(
                    f"{label}: reported PAT margin differs from PAT / total income",
                    f"Reported {pat_margin[1]}%, PAT / total income = {pat[1] / inc[1] * 100:.3f}%.",
                    [pat[0], pat_margin[0], inc[0]],
                    key="kpi.pat_margin",
                    severity=Severity.CONDITIONAL,
                )
            )
    for label in sorted(
        {c.period.label for c in cands if c.field_key == "fin.total_assets" and c.period}
    ):
        assets, equity, liabilities = (
            facts.get(k, label)
            for k in ("fin.total_assets", "fin.total_equity", "fin.total_liabilities")
        )
        if (
            assets
            and equity
            and liabilities
            and not _close(assets[1], equity[1] + liabilities[1], _tolerance(cands[assets[0]]) * 3)
        ):
            findings.append(
                _finding(
                    f"{label}: balance sheet does not balance",
                    f"Assets {assets[1]} != equity {equity[1]} + liabilities {liabilities[1]} crore.",
                    [assets[0], equity[0], liabilities[0]],
                    key="fin.total_assets",
                    severity=Severity.BLOCKING,
                )
            )
    return findings


def _holding_checks(facts: _Facts) -> list[Finding]:
    findings: list[Finding] = []
    shares, pct, base = (
        facts.get("holding.promoter_pre_shares"),
        facts.get("holding.promoter_pre_pct"),
        facts.get("capital.pre_offer_shares"),
    )
    if shares and pct and base and base[1] != 0:
        computed = shares[1] / base[1] * 100
        if abs(computed - pct[1]) > Decimal("0.005"):
            findings.append(
                _finding(
                    "Promoter holding percentage differs from shares / total shares",
                    f"The shareholding table prints {pct[1]}% (a SCRR-basis denominator); promoter shares / pre-offer shares = {computed:.3f}%.",
                    [shares[0], pct[0], base[0]],
                    key="holding.promoter_pre_pct",
                    severity=Severity.INFORMATIONAL,
                    data={"printed": str(pct[1]), "from_shares": f"{computed:.3f}"},
                )
            )
    return findings


def run_checks(candidates: list[Candidate]) -> list[Finding]:
    """Every consistency check that has the facts it needs. Missing inputs skip a check."""
    facts = _Facts(candidates)
    return [
        *_anchor_checks(facts),
        *_offer_checks(facts),
        *_published_size_checks(facts),
        *_statement_checks(facts),
        *_holding_checks(facts),
    ]
