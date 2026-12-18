"""AI-generated analysis for the IC Note, written from verified data and checked by code.

AI extracts. Code calculates. Humans approve. This package adds one more step that stays inside
those rules: a model may *describe* verified facts and recorded calculations in readable prose,
but it never sees anything unverified, never computes a number, and never recommends. Code then
checks every paragraph before a reviewer sees it (app/narrative/checks.py), and only a reviewer
can accept a section. Investment recommendations and approval are not generated at all.

Flow::

    evidence pack (verified facts + fresh calculations, each with a citation; gated by
    confidentiality)  ->  provider (none | replay | anthropic)  ->  code checks (citations,
    numbers, no recommendation language)  ->  narrative_sections row (draft)  ->  reviewer
    accepts or rejects with a rationale (review_events)  ->  IC Note, labelled
    "AI-generated analysis — subject to analyst review"

A section turns stale when any fact or calculation it cites changes, and drops out of the note.
"""

LABEL = "AI-generated analysis — subject to analyst review"
PROMPT_VERSION = "narrative-1.0"

# (key, IC Note heading, what the section is about). Recommendation is deliberately absent.
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("business", "Business Overview", "the issuer's business, promoters and the offer"),
    ("financial", "Financial Analysis", "restated financial results and reported ratios"),
    ("valuation", "Valuation", "price band, earnings per share, P/E and peer multiples"),
    ("anchor", "Anchor Assessment", "the anchor allocation and its concentration"),
    ("risks", "Key Risks", "risk factors, contingent liabilities and the credit rating"),
)
SECTION_KEYS = tuple(key for key, _, _ in SECTIONS)
