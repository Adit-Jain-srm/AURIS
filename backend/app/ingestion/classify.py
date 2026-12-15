"""Document-type classification.

A manual choice at upload always wins. Otherwise a transparent keyword score over
the filename and the first pages gives a *suggestion* with its reason, which the
analyst can see and override. It is never treated as verified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.models import DocumentType

# (pattern, weight). Weights favour phrases specific to one document type:
# many IPO documents (ads, letters) mention the "red herring prospectus", so the phrase
# alone is weak evidence; a long page count and a filename match are the strong clues.
_RULES: dict[DocumentType, list[tuple[str, int]]] = {
    DocumentType.RHP: [
        (r"red\s*herring\s*prospectus|\brhp\b", 4),
        (r"risk\s+factors", 1),
        (r"restated\s+(consolidated\s+|standalone\s+)?financial", 2),
        (r"objects\s+of\s+the\s+(offer|issue)", 2),
        (r"basis\s+for\s+(the\s+)?(offer|issue)\s+price", 2),
    ],
    DocumentType.ANCHOR_LETTER: [
        (r"anchor\s*investor", 2),
        (r"anchor\s+investor\s+portion|anchor\s+allocation", 2),
    ],
    DocumentType.PRICE_BAND_AD: [
        (r"price\s*band", 2),
        (r"bid\s*/\s*(offer|issue)\s+(opens|closes)", 2),
        (r"minimum\s+bid\s+lot|\bbid\s+lot\b", 2),
        (r"advertisement|\bad\b", 1),
    ],
    DocumentType.INVESTMENT_POLICY: [
        (r"investment\s*policy", 3),
        (r"stop[\s-]*loss", 1),
        (r"exposure\s+limit", 1),
    ],
    DocumentType.RATING_RATIONALE: [
        (r"rating\s*rationale", 3),
        (r"\b(crisil|icra|care\s+ratings|india\s+ratings|acuite|brickwork)\b", 2),
        (r"\boutlook\b", 1),
    ],
    DocumentType.CME_EXPOSURE: [
        (r"capital\s*market\s*exposure|\bcme\b", 3),
        (r"headroom", 1),
    ],
    DocumentType.MARKET_SNAPSHOT: [
        (r"\bnse\b|national\s+stock\s+exchange|\bbse\b", 1),
        (r"issue\s+information|post[\s-]*anchor|bid\s+details|subscription", 2),
    ],
    DocumentType.TEMPLATE_IC_NOTE: [
        (r"\bic[\s_-]*note\b", 3),
        (r"investment\s+committee", 2),
    ],
    DocumentType.TEMPLATE_IPO_WORKING: [
        (r"ipo[\s_-]*working", 3),
    ],
}

_MIN_SCORE = 2


@dataclass(frozen=True)
class Classification:
    doc_type: DocumentType
    method: str  # "manual" | "heuristic"
    confidence: float | None
    reason: str


def _normalise_filename(filename: str) -> str:
    return re.sub(r"[_\-.]+", " ", filename.lower())


# An offer document (RHP) runs to hundreds of pages; an advertisement or a letter does not.
_LONG_DOCUMENT_PAGES = 150
_SHORT_DOCUMENT_PAGES = 30


def classify_document(
    filename: str,
    text_sample: str,
    manual: DocumentType | None = None,
    page_count: int | None = None,
) -> Classification:
    if manual is not None:
        return Classification(manual, "manual", None, "chosen at upload")

    name = _normalise_filename(filename)
    text = text_sample.lower()
    scores: dict[DocumentType, int] = {}
    hits: dict[DocumentType, list[str]] = {}
    for doc_type, rules in _RULES.items():
        for pattern, weight in rules:
            if re.search(pattern, name):
                scores[doc_type] = scores.get(doc_type, 0) + 2 * weight
                hits.setdefault(doc_type, []).append(f"filename~/{pattern}/")
            elif re.search(pattern, text):
                scores[doc_type] = scores.get(doc_type, 0) + weight
                hits.setdefault(doc_type, []).append(f"text~/{pattern}/")

    if page_count is not None:
        if page_count >= _LONG_DOCUMENT_PAGES:
            scores[DocumentType.RHP] = scores.get(DocumentType.RHP, 0) + 6
            hits.setdefault(DocumentType.RHP, []).append(f"{page_count} pages (long document)")
        elif page_count < _SHORT_DOCUMENT_PAGES and DocumentType.RHP in scores:
            scores[DocumentType.RHP] = max(0, scores[DocumentType.RHP] - 4)

    scores = {doc_type: score for doc_type, score in scores.items() if score > 0}
    if not scores:
        return Classification(DocumentType.OTHER, "heuristic", 0.0, "no type keywords found")

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_type, best = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0
    if best < _MIN_SCORE or best == runner_up:
        return Classification(
            DocumentType.OTHER,
            "heuristic",
            0.0,
            f"ambiguous keywords (top scores: {dict(ranked[:3])}); please choose a type",
        )
    confidence = round(best / (best + runner_up), 2)
    return Classification(best_type, "heuristic", confidence, "; ".join(hits[best_type]))
