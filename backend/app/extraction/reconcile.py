"""From competing readings to one fact per question, without ever guessing.

Every extractor reports what *its* document says. This module groups the readings of the same
fact (same field, period, entity), applies the source hierarchy, and decides:

* they agree        -> one canonical fact, citing all the sources that back it;
* they disagree     -> the most authoritative reading is shown, marked NEEDS_REVIEW, and an
                       exception records every competing value. Nothing is silently chosen;
* only blanks [●]   -> no value, and a PLACEHOLDER exception: another source is needed;
* nothing           -> a missing-field exception if the field is mandatory.

It also raises exceptions for low-confidence OCR, impossible chronology and stale snapshots.
Agreement is judged at the precision the documents printed: 25.4 and 25.43 agree, 25.41 and
25.43 do not.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from app.extraction.catalog import FieldSpec, all_specs, get_spec
from app.extraction.findings import Finding
from app.extraction.types import Candidate
from app.extraction.units import normalize
from app.models import DocumentType, ExceptionKind, Severity, ValidationStatus

LOW_CONFIDENCE = 0.90
DEFAULT_SNAPSHOT_MAX_AGE = timedelta(hours=24)
# Abbreviations are spelled out so "Ltd." and "Limited" match. Suffixes are never dropped:
# "Northwind Holdings Private Limited" and "Northwind Holdings Pte. Ltd." are different companies.
_ABBREVIATIONS = {"ltd": "limited", "pvt": "private", "co": "company", "corp": "corporation"}


@dataclass
class CanonicalFact:
    """The chosen reading of a fact, and the readings it was chosen from."""

    key: str
    candidate: int  # index of the chosen candidate
    supporting: list[int]  # other candidates that agree
    competing: list[int]  # candidates that disagree
    status: ValidationStatus
    tier: int | None
    note: str = ""


@dataclass
class ReconcileResult:
    facts: list[CanonicalFact] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


# --------------------------------------------------------------------------- comparison


def _norm_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text).casefold().replace("&", " and ")
    cleaned = re.sub(r"[^\w\s]", " ", decomposed)
    return " ".join(_ABBREVIATIONS.get(w, w) for w in cleaned.split())


def _entity_key(entity: str | None) -> str:
    return _norm_text(entity) if entity else ""


def _tolerance(c: Candidate) -> Decimal:
    if c.decimals is None:
        return Decimal(0)
    half_last_digit = Decimal(5) * Decimal(10) ** (-c.decimals - 1)
    return normalize(half_last_digit, c.unit)[0]


def agree(a: Candidate, b: Candidate) -> bool:
    if _period_metadata_conflicts(a, b):
        return False
    va, vb = a.normalized()[0], b.normalized()[0]
    if isinstance(va, Decimal) and isinstance(vb, Decimal):
        return abs(va - vb) <= max(_tolerance(a), _tolerance(b))
    if isinstance(va, str) and isinstance(vb, str):
        return _norm_text(va) == _norm_text(vb)
    return bool(va == vb)


def _period_metadata_conflicts(a: Candidate, b: Candidate) -> bool:
    """Unknown starts are compatible. Never assume two different explicit starts agree."""
    if get_spec(a.field_key).periodic not in {"flow", "point"}:
        return False
    left, right = a.period, b.period
    if left is None or right is None:
        return left != right
    return (left.kind, left.end, left.months) != (right.kind, right.end, right.months) or (
        left.start is not None and right.start is not None and left.start != right.start
    )


def _period_details(candidate: Candidate, index: int) -> dict[str, object]:
    """JSON-safe period and source metadata identifying one candidate in a conflict."""
    period = candidate.period
    return {
        "candidate_index": index,
        "evidence_id": candidate.evidence.existing_id,
        "evidence_page": candidate.evidence.page,
        "source_type": candidate.source_type.value,
        "document_ref": candidate.document_ref,
        "kind": period.kind if period else None,
        "start": period.start.isoformat() if period and period.start else None,
        "end": period.end.isoformat() if period else None,
        "months": period.months if period else None,
    }


def _describe(c: Candidate) -> str:
    value, unit = c.normalized()
    shown = c.raw if c.raw else str(value)
    where = f"{c.source_type.value} p.{c.evidence.page}"
    if isinstance(value, Decimal) and unit != c.unit:
        return f"{shown} {c.unit.value} ({value} {unit.value}) [{where}]"
    return f"{shown} [{where}]"


# --------------------------------------------------------------------------- grouping


def _group_key(c: Candidate) -> tuple[str, str, str, str]:
    entity = _entity_key(c.entity)
    if get_spec(c.field_key).per_document:
        entity = f"{entity}@{c.document_ref}"  # each document's own fact, never compared across
    return (c.field_key, c.period.label if c.period else "", entity, c.basis or "")


def reconcile(
    candidates: list[Candidate],
    *,
    uploaded_types: set[DocumentType] | None = None,
    as_of: datetime | None = None,
    max_snapshot_age: timedelta = DEFAULT_SNAPSHOT_MAX_AGE,
) -> ReconcileResult:
    """Choose one reading per fact and list everything a person must look at."""
    result = ReconcileResult()
    groups: dict[tuple[str, str, str, str], list[int]] = defaultdict(list)
    for index, candidate in enumerate(candidates):
        groups[_group_key(candidate)].append(index)

    multi_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for key, indexes in groups.items():
        spec = get_spec(key[0])
        if spec.multi:
            multi_groups[(key[0], key[2])].extend(indexes)
            continue
        _reconcile_group(candidates, spec, indexes, result)
    for (field_key, _entity), indexes in multi_groups.items():
        _reconcile_multi(candidates, get_spec(field_key), indexes, result)

    _missing(candidates, result, uploaded_types)
    _confidence(candidates, result)
    _chronology(candidates, result)
    _staleness(candidates, result, as_of, max_snapshot_age)
    return result


def _reconcile_group(
    candidates: list[Candidate], spec: FieldSpec, indexes: list[int], result: ReconcileResult
) -> None:
    valid = [
        i
        for i in indexes
        if candidates[i].status in {ValidationStatus.VALID, ValidationStatus.NEEDS_REVIEW}
    ]
    blanks = [i for i in indexes if candidates[i].status == ValidationStatus.PLACEHOLDER]
    if not valid:
        if blanks:
            sample = candidates[blanks[0]]
            result.findings.append(
                Finding(
                    ExceptionKind.PLACEHOLDER,
                    spec.if_missing if spec.mandatory else Severity.INFORMATIONAL,
                    f"{spec.label}: the document leaves this blank",
                    f"The {sample.source_type.value} prints a blank ([●]) because the value is not fixed yet "
                    "and no other uploaded source states it.",
                    spec.key,
                    blanks,
                    {"period": sample.period.label if sample.period else None},
                )
            )
        return

    def tier(i: int) -> int:
        return spec.priority_of(candidates[i].source_type) or 99

    best_tier = min(tier(i) for i in valid)
    leaders = sorted(
        (i for i in valid if tier(i) == best_tier), key=lambda i: (candidates[i].evidence.page, i)
    )
    chosen = leaders[0]
    needs_review = candidates[chosen].status == ValidationStatus.NEEDS_REVIEW
    # A leader with an unknown start must not bridge two incompatible dates.
    starts = {
        p.start for i in valid if (p := candidates[i].period) is not None and p.start is not None
    }
    lead_period = candidates[chosen].period
    ambiguous_lead = (
        spec.periodic in {"flow", "point"}
        and len(starts) > 1
        and (lead_period is None or lead_period.start is None)
    )
    period_conflicts = [
        i
        for i in valid
        if i != chosen
        and (
            _period_metadata_conflicts(candidates[chosen], candidates[i])
            or (ambiguous_lead and (p := candidates[i].period) is not None and p.start is not None)
        )
    ]
    supporting = [
        i
        for i in valid
        if i != chosen and i not in period_conflicts and agree(candidates[chosen], candidates[i])
    ]
    competing = [i for i in valid if i != chosen and i not in supporting]
    status = (
        ValidationStatus.NEEDS_REVIEW if (competing or needs_review) else ValidationStatus.VALID
    )
    note = ""
    if competing:
        same_tier = any(tier(i) == best_tier for i in competing)
        values = "; ".join(_describe(candidates[i]) for i in [chosen, *competing])
        lead = candidates[chosen]
        title = f"{spec.label}: sources disagree"
        if period_conflicts:
            title += (
                " on reporting-period start dates"
                if len(starts) > 1
                else " on reporting-period metadata"
            )
        if lead.entity:
            title += f" ({lead.entity})"
        if lead.period is not None:
            title += f" for {lead.period.label}"
        note = (
            "reporting-period metadata differs"
            if period_conflicts
            else (
                "equal-authority sources disagree"
                if same_tier
                else "a lower-authority source disagrees"
            )
        )
        period_data = (
            [_period_details(candidates[i], i) for i in [chosen, *period_conflicts]]
            if period_conflicts
            else []
        )
        period_starts = sorted(d.isoformat() for d in starts)
        period_text = (
            " Period metadata by candidate (kind/start/end/months): "
            + "; ".join(
                f"{item['candidate_index']}="
                f"({item['kind']}, {item['start']}, {item['end']}, {item['months']})"
                for item in period_data
            )
            + "."
            if period_conflicts
            else ""
        )
        result.findings.append(
            Finding(
                ExceptionKind.SOURCE_CONFLICT,
                Severity.CRITICAL if spec.mandatory else Severity.CONDITIONAL,
                title,
                f"{values}.{period_text} Shown: {_describe(candidates[chosen])} "
                "(the most authoritative reading); "
                "a reviewer must confirm which is right.",
                spec.key,
                [chosen, *competing],
                {
                    "same_tier": same_tier,
                    "period_metadata_conflict": bool(period_conflicts),
                    "period_metadata": period_data,
                    "period_starts": period_starts,
                },
            )
        )
    result.facts.append(
        CanonicalFact(spec.key, chosen, supporting, competing, status, best_tier, note)
    )


def _reconcile_multi(
    candidates: list[Candidate], spec: FieldSpec, indexes: list[int], result: ReconcileResult
) -> None:
    """A list-valued field (lead managers): compare each source's list as a set."""
    by_source: dict[DocumentType, dict[str, int]] = defaultdict(dict)
    for i in indexes:
        c = candidates[i]
        if c.status in {ValidationStatus.VALID, ValidationStatus.NEEDS_REVIEW} and isinstance(
            c.value, str
        ):
            by_source[c.source_type].setdefault(_norm_text(c.value), i)
    if not by_source:
        return

    def tier(doc: DocumentType) -> int:
        return spec.priority_of(doc) or 99

    best_doc = min(by_source, key=lambda d: (tier(d), d.value))
    best = by_source[best_doc]
    disagreeing: list[int] = []
    for doc, items in by_source.items():
        if doc != best_doc and set(items) != set(best):
            disagreeing.extend(items.values())
    for name_key, i in best.items():
        others = [
            by_source[d][name_key] for d in by_source if d != best_doc and name_key in by_source[d]
        ]
        result.facts.append(
            CanonicalFact(
                spec.key,
                i,
                others,
                [],
                ValidationStatus.NEEDS_REVIEW if disagreeing else ValidationStatus.VALID,
                tier(best_doc),
            )
        )
    if disagreeing:
        lists = "; ".join(
            f"{d.value}: {sorted(str(candidates[i].value) for i in items.values())}"
            for d, items in by_source.items()
        )
        result.findings.append(
            Finding(
                ExceptionKind.SOURCE_CONFLICT,
                Severity.CONDITIONAL,
                f"{spec.label}: sources list different names",
                lists,
                spec.key,
                list(best.values()) + disagreeing,
            )
        )


# --------------------------------------------------------------------------- gaps


def _expected_periods(candidates: list[Candidate]) -> tuple[set[str], set[str]]:
    """The reporting periods this document set covers, taken from the revenue line itself."""
    flow = {
        c.period.label
        for c in candidates
        if c.field_key == "fin.revenue_from_operations"
        and c.period
        and c.source_type == DocumentType.RHP
    }
    point: set[str] = set()
    for c in candidates:
        if c.field_key == "fin.total_assets" and c.period:
            point.add(c.period.label)
    return flow, point


def _missing(
    candidates: list[Candidate], result: ReconcileResult, uploaded: set[DocumentType] | None
) -> None:
    have: dict[str, set[str]] = defaultdict(set)
    for fact in result.facts:
        c = candidates[fact.candidate]
        have[c.field_key].add(c.period.label if c.period else "")
    flow_periods, point_periods = _expected_periods(candidates)
    for spec in all_specs():
        if not spec.mandatory:
            continue
        sources = {d for tier in spec.tiers for d in tier}
        no_document = uploaded is not None and not (sources & uploaded)
        if spec.periodic == "none" or spec.entity_scoped:
            expected: set[str] = {""}
        elif spec.periodic == "flow":
            expected = flow_periods
        else:
            expected = point_periods
        if not expected and spec.periodic != "none":
            continue  # no statements at all: the fields below report that once, not per period
        for period in sorted(expected - have.get(spec.key, set())):
            if any(
                f.field_key == spec.key
                and f.kind == ExceptionKind.PLACEHOLDER
                and f.data.get("period") == (period or None)
                for f in result.findings
            ):
                continue  # already explained: the only source printed a blank
            why = (
                f"No {', '.join(sorted(d.value for d in sources))} document was uploaded for this run."
                if no_document
                else "It was looked for in every uploaded source that could state it and not found."
            )
            result.findings.append(
                Finding(
                    ExceptionKind.MISSING_FIELD,
                    spec.if_missing,
                    f"{spec.label}: missing" + (f" for {period}" if period else ""),
                    why,
                    spec.key,
                    [],
                    {"period": period or None, "no_document": no_document},
                )
            )


def _confidence(candidates: list[Candidate], result: ReconcileResult) -> None:
    chosen = {f.candidate for f in result.facts}
    for i in sorted(chosen):
        c = candidates[i]
        if c.confidence is not None and c.confidence < LOW_CONFIDENCE:
            result.findings.append(
                Finding(
                    ExceptionKind.LOW_CONFIDENCE,
                    Severity.CONDITIONAL,
                    f"{get_spec(c.field_key).label}: low OCR confidence",
                    f"{_describe(c)} was read with {c.confidence:.0%} confidence; check it against the page image.",
                    c.field_key,
                    [i],
                    {"confidence": c.confidence},
                )
            )


# --------------------------------------------------------------------------- dates


def _first_date(
    candidates: list[Candidate], result: ReconcileResult, key: str
) -> tuple[int, date] | None:
    for fact in result.facts:
        c = candidates[fact.candidate]
        if c.field_key == key and isinstance(c.value, date) and not isinstance(c.value, datetime):
            return fact.candidate, c.value
    return None


def _chronology(candidates: list[Candidate], result: ReconcileResult) -> None:
    """The documents must tell a possible story: RHP, then anchor, then open, then close."""
    order = (
        "rating.date",
        "issue.rhp_date",
        "issue.date_anchor",
        "issue.date_open",
        "issue.date_close",
    )
    labels = {
        "rating.date": "rating date",
        "issue.rhp_date": "RHP date",
        "issue.date_anchor": "anchor bidding date",
        "issue.date_open": "bid opening date",
        "issue.date_close": "bid closing date",
    }
    found = [(k, _first_date(candidates, result, k)) for k in order]
    present = [(k, v) for k, v in found if v is not None]
    for (k1, v1), (k2, v2) in pairwise(present):
        if v1 is not None and v2 is not None and v1[1] > v2[1]:
            result.findings.append(
                Finding(
                    ExceptionKind.CHRONOLOGY,
                    Severity.CRITICAL,
                    f"Dates out of order: {labels[k1]} is after {labels[k2]}",
                    f"{labels[k1]} {v1[1]} is later than {labels[k2]} {v2[1]}.",
                    k2,
                    [v1[0], v2[0]],
                )
            )
    anchor_letter, anchor_plan = (
        _first_date(candidates, result, "anchor.date"),
        _first_date(candidates, result, "issue.date_anchor"),
    )
    opens = _first_date(candidates, result, "issue.date_open")
    if anchor_letter and opens and anchor_letter[1] > opens[1]:
        result.findings.append(
            Finding(
                ExceptionKind.CHRONOLOGY,
                Severity.CRITICAL,
                "The anchor allotment letter is dated after bidding opened",
                f"Letter {anchor_letter[1]}, bid opening {opens[1]}.",
                "anchor.date",
                [anchor_letter[0], opens[0]],
            )
        )
    if anchor_letter and anchor_plan and anchor_letter[1] != anchor_plan[1]:
        result.findings.append(
            Finding(
                ExceptionKind.CHRONOLOGY,
                Severity.CONDITIONAL,
                "Anchor letter date differs from the anchor bidding date",
                f"Letter {anchor_letter[1]}, anchor bidding date {anchor_plan[1]}.",
                "anchor.date",
                [anchor_letter[0], anchor_plan[0]],
            )
        )


def _staleness(
    candidates: list[Candidate], result: ReconcileResult, as_of: datetime | None, max_age: timedelta
) -> None:
    """Public snapshots change; flag any retrieved too long before the appraisal time."""
    if as_of is None:
        return
    for i, c in enumerate(candidates):
        if c.field_key != "snapshot.retrieved_at" or not isinstance(c.value, datetime):
            continue
        age = as_of - c.value
        if age > max_age:
            result.findings.append(
                Finding(
                    ExceptionKind.STALE_DATA,
                    Severity.CONDITIONAL,
                    f"Stale snapshot: {c.source_type.value} retrieved {c.value:%d %b %Y %H:%M}",
                    f"It was captured {age.total_seconds() / 3600:.0f} hours before the appraisal time "
                    f"({as_of:%d %b %Y %H:%M}); the limit is {max_age.total_seconds() / 3600:.0f} hours.",
                    "snapshot.retrieved_at",
                    [i],
                    {"age_hours": age.total_seconds() / 3600},
                )
            )
        if c.value > as_of:
            result.findings.append(
                Finding(
                    ExceptionKind.CHRONOLOGY,
                    Severity.CRITICAL,
                    "A snapshot is dated after the appraisal time",
                    f"Retrieved {c.value:%d %b %Y %H:%M}, appraisal time {as_of:%d %b %Y %H:%M}.",
                    "snapshot.retrieved_at",
                    [i],
                )
            )
