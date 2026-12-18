"""Code checks on every AI-written paragraph. A paragraph that fails any check is not shown.

1. It cites at least one evidence-pack item, and every citation exists in the pack.
2. Every number in it appears in an item it cites (value, period or label), written the same
   way. The model may not round, convert or compute: "Code calculates."
3. It contains no recommendation or investment-decision language. Recommendations and approval
   are human-only, so the model may describe and flag, never advise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

MAX_PARAGRAPH = 1500
MAX_PARAGRAPHS = 6

# Advice, decisions and valuation judgements are the analyst's and the committee's.
_FORBIDDEN = re.compile(
    r"\b("
    r"recommend\w*|we advise|advisable|advise (?:the|investors?|you)|we suggest|"
    r"suggests? (?:that )?(?:the )?(?:bank|committee|investors?)|"
    r"subscribe|invest|purchase|should (?:apply|bid|consider)|"
    r"approve|reject|fairly (?:priced|valued)|(?:valuation|price) (?:is |looks )?fair|"
    r"apply (?:for|in|to) the (?:issue|ipo)|"
    r"invest(?:ing)? in (?:the )?(?:issue|ipo|company|shares)|buy|sell|hold rating|avoid|"
    r"(?:we|the committee|the bank) (?:should |may )?(?:approve|reject)|"
    r"(?:approve|reject) the (?:investment|proposal|application)|go ahead|green light|"
    r"target price|price target|fair value|upside|downside potential|"
    r"undervalued|overvalued|cheap|expensive|attractive\w*|compelling|bargain|"
    r"good investment|strong buy|must[- ]have|guaranteed|risk[- ]free|will list at|listing gain of"
    r")\b",
    re.IGNORECASE,
)
# Currency and period prefixes may touch the digits (INR105, FY2026). A dash
# between two numbers denotes a range. A leading minus is part of the value.
_NUMBER = re.compile(r"(?:(?<!\d)[−-]\s*)?(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+)")


@dataclass
class Checked:
    paragraphs: list[dict[str, Any]] = field(default_factory=list)
    risk_flags: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)


def _number(text: str) -> Decimal | None:
    try:
        return Decimal("".join(text.split()).replace(",", "").replace("−", "-"))
    except InvalidOperation:
        return None


def _numbers_in(text: str) -> set[Decimal]:
    found = set()
    for match in _NUMBER.findall(text):
        value = _number(match)
        if value is not None:
            found.add(value)
    return found


def _allowed_numbers(items: list[dict[str, Any]]) -> set[Decimal]:
    allowed: set[Decimal] = set()
    for item in items:
        for key in ("value", "number", "period", "label", "entity", "formula"):
            if item.get(key):
                allowed |= _numbers_in(str(item[key]))
    return allowed


def check_paragraph(text: str, citations: list[str], pack: dict[str, dict[str, Any]]) -> list[str]:
    """Why this paragraph may not be shown ([] when it passes every check)."""
    reasons: list[str] = []
    text = (text or "").strip()
    if not text:
        return ["empty paragraph"]
    if len(text) > MAX_PARAGRAPH:
        reasons.append(f"longer than {MAX_PARAGRAPH} characters")
    cited = [c for c in dict.fromkeys(citations or [])]
    if not cited:
        reasons.append("cites no evidence")
    unknown = [c for c in cited if c not in pack]
    if unknown:
        reasons.append("cites items that are not in the evidence pack: " + ", ".join(unknown))
    forbidden = sorted({m.group(0).lower() for m in _FORBIDDEN.finditer(text)})
    if forbidden:
        reasons.append("recommendation or judgement language: " + ", ".join(forbidden))
    allowed = _allowed_numbers([pack[c] for c in cited if c in pack])
    unsupported = sorted(
        (n for n in _numbers_in(text) if n not in allowed), key=lambda n: (len(str(n)), n)
    )
    if unsupported:
        reasons.append(
            "numbers not found in the cited evidence: "
            + ", ".join(format(n, "f") for n in unsupported)
        )
    return reasons


def check_section(raw: dict[str, Any], pack: dict[str, dict[str, Any]]) -> Checked:
    """Split one provider section into shown paragraphs / risk flags and refused ones."""
    out = Checked()
    for kind, target in (("paragraphs", out.paragraphs), ("risk_flags", out.risk_flags)):
        for entry in raw.get(kind) or []:
            text = str(entry.get("text", "")).strip()
            citations = [str(c) for c in entry.get("citations") or []]
            reasons = check_paragraph(text, citations, pack)
            if kind == "paragraphs" and len(out.paragraphs) >= MAX_PARAGRAPHS and not reasons:
                reasons = [f"more than {MAX_PARAGRAPHS} paragraphs"]
            if reasons:
                out.rejected.append({"kind": kind, "text": text, "reasons": reasons})
            else:
                target.append({"text": text, "citations": list(dict.fromkeys(citations))})
    return out
