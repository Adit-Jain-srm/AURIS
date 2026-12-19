"""The Investment Policy extract (scanned): clauses read into DRAFT rule candidates.

Nothing here is a rule yet. Each candidate carries the exact clause words, the page and the
location, and is marked as needing validation by an authorised person before any rule engine
may use it ("never convert an uncertain clause into an active rule without sign-off").

The policy has separate rules for Mainboard and SME issues, so the text is split at the SME
heading and each clause is read only from the section that owns it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.context import DocumentContext
from app.extraction.extractors.common import Finder, Hit
from app.extraction.types import Candidate
from app.extraction.units import Unit
from app.models import DocumentType, ValidationStatus

_Q = r"[“”\"'’]?"
_NUM = r"\d+(?:\.\d+)?"

_MAIN_START = re.compile(
    r"\bvi\.\s+Equity\s*[-–]\s*IPO/FPO/OFS/QIB|\bSection\s+A\s*[-–:]\s*Main\s*Board\s+issues", re.I
)
_SME_START = re.compile(
    r"\bvii\.\s+Equity\s+Primary\s+Issuance|\bSection\s+B\s*[-–:]\s*SME\s+issues", re.I
)
_SME_END = re.compile(
    r"Portfolio\s+wise\s+Risk\s+Limits|\bSection\s+C\s*[-–:]\s*Portfolio\s+risk\s+limits", re.I
)


@dataclass(frozen=True)
class _Rule:
    key: str
    unit: Unit
    patterns: tuple[re.Pattern[str], ...]
    group: str
    scope: str  # "mainboard" | "sme" | "any"
    clause: str  # short name of what the clause is


def _r(key: str, unit: Unit, pattern: str, group: str, scope: str, clause: str) -> _Rule:
    return _Rule(key, unit, (re.compile(pattern, re.I | re.S),), group, scope, clause)


_RULES: tuple[_Rule, ...] = (
    _r(
        "policy.mainboard.rating_min",
        Unit.TEXT,
        rf"long-?term\s+rating\s+should\s+be\s+minimum\s+{_Q}(?P<v>(?:AAA|AA|A|BBB|BB|B)[+-]?){_Q}\s+with\s+(?P<o>stable|positive)\s+outlook",
        "v",
        "mainboard",
        "issuer rating",
    ),
    _r(
        "policy.mainboard.rating_outlook",
        Unit.TEXT,
        rf"long-?term\s+rating\s+should\s+be\s+minimum\s+{_Q}(?:AAA|AA|A|BBB|BB|B)[+-]?{_Q}\s+with\s+(?P<v>stable|positive)\s+outlook",
        "v",
        "mainboard",
        "issuer rating outlook",
    ),
    _r(
        "policy.mainboard.post_issue_mcap_min",
        Unit.INR_CRORE,
        r"post-?\s*Issue\s+(?:Market\s+)?Minimum\s+Rs\.?\s*(?P<v>\d[\d,]*)\s*crores?",
        "v",
        "mainboard",
        "post-issue market capitalisation",
    ),
    _r(
        "policy.mainboard.profit_years",
        Unit.COUNT,
        r"profitable\s+from\s+last\s+(?P<v>\d+)\s+years",
        "v",
        "mainboard",
        "profitability",
    ),
    _r(
        "policy.mainboard.profit_years_tech",
        Unit.COUNT,
        r"tech\s+led\s+companies\s+with\s+profitability\s+of\s+at\s*least\s+(?P<v>\d+)\s+years",
        "v",
        "mainboard",
        "profitability (tech-led)",
    ),
    _r(
        "policy.mainboard.free_float_min_pct",
        Unit.PERCENT,
        rf"at\s+least\s+(?P<v>{_NUM})\s*%\s+free\s+float\s+post\s+IPO",
        "v",
        "mainboard",
        "free float",
    ),
    _r(
        "policy.mainboard.bank_holding_max_pct",
        Unit.PERCENT,
        rf"holding\s+of\s+the\s+bank\s+should\s+be\s+less\s+than\s+(?P<v>{_NUM})\s*%",
        "v",
        "mainboard",
        "bank holding",
    ),
    _r(
        "policy.mainboard.concentration_max",
        Unit.INR_CRORE,
        r"concentration\s+to\s+any\s+industry\s+or\s+group\s+should\s+not\s+be\s+more\s+than\s+Rs\.?\s*(?P<v>\d[\d,]*)\s+Crores?\s+in\s+terms\s+of\s+allotment",
        "v",
        "mainboard",
        "industry/group concentration",
    ),
    _r(
        "policy.mainboard.track_record_years",
        Unit.COUNT,
        r"good\s+track\s+record\s+of\s+at\s*least\s+(?P<v>\d+)\s+years",
        "v",
        "mainboard",
        "track record",
    ),
    _r(
        "policy.mainboard.default_lookback_years",
        Unit.COUNT,
        r"defaulted\s+on\s+its\s+obligations\s+during\s+(?:the\s+)?last\s+(?P<v>\d+)\s+years",
        "v",
        "mainboard",
        "no default",
    ),
    _r(
        "policy.mainboard.limit_total_pct_networth",
        Unit.PERCENT,
        rf"Maximum\s+subscription\s+limit\s+of\s+(?P<v>{_NUM})\s*%\s+of\s+Bank'?s\s+Net\s*Worth",
        "v",
        "mainboard",
        "total IPO limit",
    ),
    _r(
        "policy.mainboard.limit_single_pct_networth",
        Unit.PERCENT,
        rf"out\s+of\s+which\s+a\s+maximum\s+subscription\s+limit\s+of\s+(?P<v>{_NUM})\s*%\s+of\s+Net\s*Worth\s+for\s+any\s+Single",
        "v",
        "mainboard",
        "single IPO limit",
    ),
    _r(
        "policy.sme.profit_years",
        Unit.COUNT,
        r"profitable\s+from\s+last\s+(?P<v>\d+)\s+years",
        "v",
        "sme",
        "SME profitability",
    ),
    _r(
        "policy.sme.free_float_min_pct",
        Unit.PERCENT,
        rf"at\s+least\s+(?P<v>{_NUM})\s*%\s+free\s+float\s+post\s+IPO",
        "v",
        "sme",
        "SME free float",
    ),
    _r(
        "policy.sme.bank_holding_max_pct",
        Unit.PERCENT,
        rf"holding\s+of\s+the\s+bank\s+should\s+be\s+less\s+than\s+(?P<v>{_NUM})\s*%",
        "v",
        "sme",
        "SME bank holding",
    ),
    _r(
        "policy.sme.limit_pct_networth",
        Unit.PERCENT,
        rf"Maximum\s+subscription\s+limit\s+of\s+(?P<v>{_NUM})\s*%\s+of\s+Bank'?s\s+Net\s*Worth",
        "v",
        "sme",
        "SME IPO limit",
    ),
    _r(
        "policy.regulatory.single_entity_pct",
        Unit.PERCENT,
        rf"any\s+entity\s+individually,?\s+shall\s+not\s+exceed\s+(?P<v>{_NUM})\s+per\s+cent",
        "v",
        "any",
        "regulatory cap per entity",
    ),
    _r(
        "policy.regulatory.aggregate_pct",
        Unit.PERCENT,
        rf"aggregate\s+equity\s+investments\s+made\s+in\s+all\s+entities.*?shall\s+not\s+exceed\s+(?P<v>{_NUM})\s+per\s+cent",
        "v",
        "any",
        "regulatory cap, all entities",
    ),
)

# A second accepted wording for each clause, written for this project and not taken from any
# bank document. The synthetic packet and the tests use it, so no sentence of the bank's policy
# is copied into this repository's documents or tests. The patterns above read the bank's own
# wording; they are exercised only against the real packet, locally, and never in CI.
_ALT: dict[tuple[str, str], str] = {
    ("policy.mainboard.rating_min", "mainboard"): (
        r"long-?term\s+credit\s+rating\s+of\s+(?P<v>(?:AAA|AA|A|BBB|BB|B)[+-]?)\s+or\s+better,?"
        r"\s+with\s+a\s+(?:stable|positive)\s+outlook"
    ),
    ("policy.mainboard.rating_outlook", "mainboard"): (
        r"long-?term\s+credit\s+rating\s+of\s+(?:AAA|AA|A|BBB|BB|B)[+-]?\s+or\s+better,?"
        r"\s+with\s+a\s+(?P<v>stable|positive)\s+outlook"
    ),
    ("policy.mainboard.post_issue_mcap_min", "mainboard"): (
        r"post-?\s*issue\s+market\s+capitali[sz]ation\s+must\s+be\s+at\s+least"
        r"\s+Rs\.?\s*(?P<v>\d[\d,]*)\s*crores?"
    ),
    ("policy.mainboard.profit_years", "mainboard"): (
        r"reported\s+a\s+profit\s+in\s+each\s+of\s+the\s+last\s+(?P<v>\d+)\s+years"
    ),
    ("policy.mainboard.profit_years_tech", "mainboard"): (
        r"technology-?\s*led\s+companies\s+need\s+only\s+(?P<v>\d+)\s+years"
    ),
    ("policy.mainboard.free_float_min_pct", "mainboard"): (
        rf"free\s+float\s+after\s+listing\s+must\s+be\s+no\s+lower\s+than\s+(?P<v>{_NUM})\s*%"
    ),
    ("policy.mainboard.bank_holding_max_pct", "mainboard"): (
        rf"bank'?s\s+post-?listing\s+stake\s+must\s+stay\s+under\s+(?P<v>{_NUM})\s*%"
    ),
    ("policy.mainboard.concentration_max", "mainboard"): (
        r"allotments?\s+to\s+a\s+single\s+industry\s+or\s+group\s+may\s+not\s+exceed"
        r"\s+Rs\.?\s*(?P<v>\d[\d,]*)\s+crores?"
    ),
    ("policy.mainboard.limit_total_pct_networth", "mainboard"): (
        rf"total\s+IPO\s+subscriptions\s+may\s+not\s+exceed\s+(?P<v>{_NUM})\s*%"
        r"\s+of\s+(?:the\s+)?Bank'?s\s+net\s*worth"
    ),
    ("policy.mainboard.limit_single_pct_networth", "mainboard"): (
        rf"no\s+single\s+IPO\s+may\s+take\s+more\s+than\s+(?P<v>{_NUM})\s*%\s+of\s+net\s*worth"
    ),
    ("policy.sme.profit_years", "sme"): (
        r"reported\s+a\s+profit\s+in\s+each\s+of\s+the\s+last\s+(?P<v>\d+)\s+years"
    ),
    ("policy.sme.free_float_min_pct", "sme"): (
        rf"free\s+float\s+after\s+listing\s+must\s+be\s+no\s+lower\s+than\s+(?P<v>{_NUM})\s*%"
    ),
    ("policy.sme.bank_holding_max_pct", "sme"): (
        rf"bank'?s\s+post-?listing\s+stake\s+must\s+stay\s+under\s+(?P<v>{_NUM})\s*%"
    ),
    ("policy.sme.limit_pct_networth", "sme"): (
        rf"SME\s+IPO\s+subscriptions\s+may\s+not\s+exceed\s+(?P<v>{_NUM})\s*%"
        r"\s+of\s+(?:the\s+)?Bank'?s\s+net\s*worth"
    ),
}


def _with_alternative(rule: _Rule) -> _Rule:
    alternative = _ALT.get((rule.key, rule.scope))
    if alternative is None:
        return rule
    return _Rule(
        rule.key,
        rule.unit,
        (*rule.patterns, re.compile(alternative, re.I | re.S)),
        rule.group,
        rule.scope,
        rule.clause,
    )


_RULES = tuple(_with_alternative(rule) for rule in _RULES)

_STOP_LOSS = re.compile(
    rf"Equity-?\s*IPO\s+Mainline\s*/\s*SME\s+Equity\s+Stop\s+Loss\s+(?P<pct>{_NUM})\s*%\s+from\s+(?P<basis>Acquisition\s+Price)",
    re.I,
)
_STOP_LOSS_ALT = re.compile(
    rf"stop\s+loss\s+of\s+(?P<pct>{_NUM})\s*%\s+below\s+the\s+(?P<basis>acquisition\s+price)", re.I
)
_STOP_LOSS_DEF = re.compile(
    r"Stop\s+loss\s+shall\s+be\s+computed\s+by\s+comparing\s+the\s+current\s+market\s+price\s+with\s+the\s+book\s+value",
    re.I,
)


class PolicyExtractor:
    name = "policy-0.1.0"
    doc_types = (DocumentType.INVESTMENT_POLICY,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.INVESTMENT_POLICY)
        finder = Finder(ctx)
        windows = self._windows(finder, ctx.page_count)
        for rule in _RULES:
            pages = windows.get(rule.scope)
            scoped = Finder(ctx, pages=pages) if pages is not None else finder
            hit = next((h for p in rule.patterns if (h := scoped.first(p)) is not None), None)
            if hit is None:
                em.not_found(rule.key, f"clause not found for {rule.clause} ({rule.scope})")
                continue
            self._emit(em, rule, hit)
        self._stop_loss(em, finder)
        return em.output()

    @staticmethod
    def _windows(finder: Finder, page_count: int) -> dict[str, list[int]]:
        """Page ranges of the Mainboard and SME equity sections, from their headings."""
        main = finder.first(_MAIN_START)
        sme = finder.first(_SME_START)
        end = finder.first(_SME_END)
        windows: dict[str, list[int]] = {}
        if main and sme:
            windows["mainboard"] = list(range(main.page, sme.page + 1))
        elif main:
            windows["mainboard"] = list(range(main.page, page_count + 1))
        if sme:
            windows["sme"] = list(range(sme.page, (end.page if end else page_count) + 1))
        return windows

    @staticmethod
    def _emit(em: Emitter, rule: _Rule, hit: Hit) -> None:
        value = hit.group(rule.group)
        details = {
            "scope": rule.scope,
            "clause": rule.clause,
            "clause_text": " ".join(hit.match.group(0).split()),
            "draft": True,
            "requires_authorised_validation": True,
        }
        candidate: Candidate | None
        if rule.unit == Unit.TEXT:
            text = value.upper() if len(value) <= 4 else value.capitalize()
            candidate = em.text(rule.key, text, hit.ref(rule.group), details=details)
        else:
            candidate = em.number(
                rule.key, hit.number(rule.group), rule.unit, hit.ref(rule.group), details=details
            )
        if candidate is not None:
            candidate.status = ValidationStatus.NEEDS_REVIEW

    @staticmethod
    def _stop_loss(em: Emitter, finder: Finder) -> None:
        hit = finder.first(_STOP_LOSS) or finder.first(_STOP_LOSS_ALT)
        if hit is None:
            em.not_found(
                "policy.stop_loss.pct",
                "no 'Equity-IPO ... Stop Loss N% from Acquisition Price' line",
            )
            return
        definition = finder.first(_STOP_LOSS_DEF)
        details = {
            "clause": "equity IPO stop loss",
            "clause_text": " ".join(hit.match.group(0).split()),
            "draft": True,
            "requires_authorised_validation": True,
            "monitoring_note": (
                " ".join(definition.match.group(0).split()) if definition else None
            ),
        }
        pct = em.number(
            "policy.stop_loss.pct", hit.number("pct"), Unit.PERCENT, hit.ref("pct"), details=details
        )
        basis = em.text(
            "policy.stop_loss.basis", hit.group("basis").title(), hit.ref("basis"), details=details
        )
        for candidate in (pct, basis):
            if candidate is not None:
                candidate.status = ValidationStatus.NEEDS_REVIEW
