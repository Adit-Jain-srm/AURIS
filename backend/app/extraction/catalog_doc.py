"""Render the field catalogue as Markdown: the hand-off document for the engines.

    python -m app.extraction.catalog_doc > app/extraction/FIELD_CATALOGUE.md

A test keeps the committed file in step with the code, so it cannot go stale.
"""

from __future__ import annotations

from app.extraction.catalog import all_specs
from app.models import DocumentType

_GROUPS = (
    ("issuer", "Issuer"),
    ("issue", "The offer"),
    ("capital", "Capital and holdings"),
    ("lockin", "Lock-in"),
    ("governance", "Board of directors"),
    ("risk", "Risk factors"),
    ("business", "Strengths and strategies"),
    ("financial", "Restated financials"),
    ("contingent", "Contingent liabilities and commitments"),
    ("valuation", "Valuation, ratios and peers"),
    ("anchor", "Anchor investors"),
    ("rating", "Credit rating"),
    ("market", "Market data"),
    ("exposure", "Bank exposure"),
    ("policy", "Policy rules (draft; never active until validated)"),
)
_SOURCE_NAMES = {d.value: d.value.replace("_", " ") for d in DocumentType}


def render() -> str:
    specs = all_specs()
    lines = [
        "# Field catalogue",
        "",
        "Every fact the extraction layer produces. The financial and policy engines read these keys, "
        "in these units. Generated from `app/extraction/catalog.py`; do not edit by hand.",
        "",
        "**Conventions**",
        "",
        "- Money is stored in **INR crore** (the document's own unit is kept alongside, as `original_unit`).",
        "- A *flow* field needs a period (`FY2026`, or a stub such as `3M_to_2026-06-30`); a *point* field "
        "is *as at* a date (`AS_AT_2026-03-31`). Period lengths are never mixed.",
        "- `Sources` lists the authority tiers, most authoritative first. Documents in the same tier "
        "are equally authoritative: if they disagree, a person decides.",
        "- A fact with `validation_status = needs_review` is not agreed and must not feed a calculation "
        "or a policy decision until a reviewer confirms it. Draft policy rules are always `needs_review`.",
        "- `entity` scoped fields have one value per peer, investor or shareholder; `list` fields have "
        "one value per item.",
        "- `Output` is where the value goes in the deliverables (IPO Working summary, IC Note section, "
        "audit). The mapping is proposed: it has not been checked against an approved sample template.",
        "",
        f"{len(specs)} fields, {sum(s.mandatory for s in specs)} mandatory.",
        "",
    ]
    for group, title in _GROUPS:
        members = [s for s in specs if s.group == group]
        if not members:
            continue
        lines += [
            f"## {title}",
            "",
            "| Key | Meaning | Unit | Period | Sources | Mandatory | Output |",
            "|---|---|---|---|---|---|---|",
        ]
        for s in members:
            tiers = " > ".join(" / ".join(_SOURCE_NAMES[d.value] for d in tier) for tier in s.tiers)
            shape = [
                x for x in ("entity" if s.entity_scoped else "", "list" if s.multi else "") if x
            ]
            meaning = s.label + (f" ({', '.join(shape)})" if shape else "")
            period = {"none": "-", "flow": "FY / stub", "point": "as at"}[s.periodic]
            required = f"yes ({s.if_missing.value} if missing)" if s.mandatory else "-"
            lines.append(
                f"| `{s.key}` | {meaning} | {s.unit.value} | {period} | {tiers} | {required} "
                f"| {s.section or '-'} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    print(render(), end="")
