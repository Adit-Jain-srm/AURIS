"""Verification beyond the values themselves: can the documents and the readings be relied on?

`validate` checks that values can all be true together and `reconcile` chooses between sources.
This module checks the things around them:

* document authority and validity (before reconciliation): which version of a document is
  current, whether the document type was confirmed by a person, whether synthetic test material
  is mixed with real documents, whether a document is dated after the appraisal;
* redaction (after): a value read from inside, or touching, a blacked-out region;
* freshness: a credit rating or an exposure statement too old for the appraisal date;
* accounting basis: statements on more than one basis (consolidated / standalone) in one run;
* model readings: a value shown because the Vision-LLM fallback read it needs a person's check.

Nothing here changes a value. A superseded document's readings are kept (status SUPERSEDED),
so a reviewer can still see them, but they no longer compete with the current version.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.extraction.catalog import get_spec
from app.extraction.findings import Finding
from app.extraction.reconcile import CanonicalFact
from app.extraction.types import Candidate
from app.models import (
    Document,
    DocumentPage,
    DocumentType,
    ExceptionKind,
    ExtractionMethod,
    Severity,
    ValidationStatus,
)

# One current version per run. (Price-band advertisements and market snapshots legitimately
# come in several copies, each a separate source.)
SINGLE_VERSION_TYPES = {
    DocumentType.RHP,
    DocumentType.ANCHOR_LETTER,
    DocumentType.RATING_RATIONALE,
    DocumentType.INVESTMENT_POLICY,
    DocumentType.CME_EXPOSURE,
}
# The date a document speaks as of, when the registry has none: read from the document.
_DATE_FIELD = {
    DocumentType.RHP: "issue.rhp_date",
    DocumentType.ANCHOR_LETTER: "anchor.date",
    DocumentType.RATING_RATIONALE: "rating.date",
    DocumentType.CME_EXPOSURE: "exposure.as_of",
}

BBox = tuple[float, float, float, float]


def _overlaps(a: Sequence[float], b: Sequence[float], margin: float = 2.0) -> bool:
    return not (
        a[2] + margin < b[0] or b[2] + margin < a[0] or a[3] + margin < b[1] or b[3] + margin < a[1]
    )


def _document_date(
    document: Document, candidates: list[Candidate], owned: list[int]
) -> date | None:
    if document.document_date is not None:
        return document.document_date
    key = _DATE_FIELD.get(document.doc_type)
    for i in owned:
        c = candidates[i]
        if c.field_key == key and isinstance(c.value, date) and not isinstance(c.value, datetime):
            return c.value
    return None


# --------------------------------------------------------------------------- documents


def assess_documents(
    documents: Sequence[Document],
    candidates: list[Candidate],
    owner: Sequence[Document],
    settings: Settings,
) -> list[Finding]:
    """Document-level checks, run before reconciliation.

    Marks the readings of superseded document versions as SUPERSEDED (in place) so they are
    stored but never chosen, and returns the findings a reviewer must see.
    """
    findings: list[Finding] = []
    owned: dict[uuid.UUID, list[int]] = defaultdict(list)
    for i, document in enumerate(owner):
        owned[document.id].append(i)

    # Synthetic test material must never be mixed with real documents.
    synthetic = [d for d in documents if d.is_synthetic]
    real = [d for d in documents if not d.is_synthetic]
    if synthetic and real:
        findings.append(
            Finding(
                ExceptionKind.DOCUMENT_VALIDITY,
                Severity.BLOCKING,
                "Synthetic test documents are mixed with real ones",
                "Synthetic: "
                + ", ".join(sorted(d.filename for d in synthetic))
                + ". Real: "
                + ", ".join(sorted(d.filename for d in real))
                + ". Results from this run must not be presented as either; start a run with one kind only.",
                None,
                [],
                {"synthetic": [str(d.id) for d in synthetic], "real": [str(d.id) for d in real]},
            )
        )

    # A type guessed from keywords is only a suggestion until a person confirms it.
    for document in documents:
        if document.classification_method != "manual":
            findings.append(
                Finding(
                    ExceptionKind.DOCUMENT_VALIDITY,
                    Severity.CONDITIONAL,
                    f"{document.filename}: document type not confirmed",
                    f"The type '{document.doc_type.value}' was suggested automatically "
                    f"({document.classification_reason or 'keyword match'}); its facts were read with "
                    "that extractor. Confirm the type before relying on them.",
                    None,
                    owned.get(document.id, [])[:1],
                    {"document_id": str(document.id)},
                )
            )

    # A document dated after the appraisal cannot have been available for it.
    as_of = settings.appraisal_as_of
    for document in documents:
        when = _document_date(document, candidates, owned.get(document.id, []))
        if as_of is not None and when is not None and when > as_of.date():
            findings.append(
                Finding(
                    ExceptionKind.CHRONOLOGY,
                    Severity.CRITICAL,
                    f"{document.filename} is dated after the appraisal",
                    f"Document date {when}, appraisal time {as_of:%d %b %Y %H:%M}.",
                    None,
                    owned.get(document.id, [])[:1],
                    {"document_id": str(document.id), "document_date": when.isoformat()},
                )
            )

    # One current version per single-version type: the latest-dated one.
    by_type: dict[DocumentType, list[Document]] = defaultdict(list)
    for document in documents:
        if document.doc_type in SINGLE_VERSION_TYPES:
            by_type[document.doc_type].append(document)
    for doc_type, versions in by_type.items():
        if len(versions) < 2:
            continue
        dated = [(d, _document_date(d, candidates, owned.get(d.id, []))) for d in versions]
        known = [(d, when) for d, when in dated if when is not None]
        latest = max((when for _d, when in known), default=None)
        current = [d for d, when in known if when == latest]
        names = ", ".join(
            f"{d.filename} ({when.isoformat() if when else 'undated'})" for d, when in dated
        )
        if len(known) != len(dated) or len(current) != 1:
            findings.append(
                Finding(
                    ExceptionKind.DOCUMENT_VALIDITY,
                    Severity.CRITICAL,
                    f"{len(versions)} {doc_type.value} documents and no date says which is current",
                    f"{names}. Their readings are all kept and compared; a reviewer must say which "
                    "version is authoritative (or remove the others from the run).",
                    None,
                    [i for d in versions for i in owned.get(d.id, [])[:1]],
                    {"documents": [str(d.id) for d in versions]},
                )
            )
            continue
        keep = current[0]
        for document in versions:
            if document.id == keep.id:
                continue
            for i in owned.get(document.id, []):
                candidates[i].status = ValidationStatus.SUPERSEDED
                candidates[i].details["superseded_by"] = keep.filename
        findings.append(
            Finding(
                ExceptionKind.DOCUMENT_VALIDITY,
                Severity.INFORMATIONAL,
                f"Older {doc_type.value} superseded by {keep.filename}",
                f"{names}. Only the latest-dated version is used; the older readings are kept for "
                "comparison and marked superseded.",
                None,
                [],
                {
                    "current": str(keep.id),
                    "superseded": [str(d.id) for d in versions if d.id != keep.id],
                },
            )
        )
    return findings


# --------------------------------------------------------------------------- readings


def _redactions(
    session: Session, owner: Sequence[Document]
) -> dict[tuple[uuid.UUID, int], list[list[float]]]:
    ids = {d.id for d in owner}
    if not ids:
        return {}
    rows = session.execute(
        select(DocumentPage.document_id, DocumentPage.page_number, DocumentPage.redacted_regions)
        .where(DocumentPage.document_id.in_(ids))
        .where(DocumentPage.redacted_regions.is_not(None))
    )
    return {(doc_id, page): regions for doc_id, page, regions in rows if regions}


def _redaction_findings(
    session: Session, candidates: list[Candidate], owner: Sequence[Document]
) -> list[Finding]:
    findings: list[Finding] = []
    regions = _redactions(session, owner)
    flagged: set[tuple[uuid.UUID, int]] = set()
    for i, c in enumerate(candidates):
        if c.status == ValidationStatus.SUPERSEDED:
            continue
        key = (owner[i].id, c.evidence.page)
        boxes = regions.get(key)
        if not boxes or not any(_overlaps(c.evidence.bbox, box) for box in boxes):
            continue
        spec = get_spec(c.field_key)
        findings.append(
            Finding(
                ExceptionKind.REDACTED_VALUE,
                Severity.CRITICAL if spec.mandatory else Severity.CONDITIONAL,
                f"{spec.label}: read at a redacted region",
                f"'{c.raw}' on {owner[i].filename} p.{c.evidence.page} touches a blacked-out area; "
                "part of the value may be hidden. Check it against the page image or another source.",
                c.field_key,
                [i],
                {"page": c.evidence.page},
            )
        )
        flagged.add(key)
    # Every redacted page is reported once, so what cannot be read is never silently absent.
    documents = {d.id: d for d in owner}
    for (doc_id, page), boxes in sorted(regions.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        findings.append(
            Finding(
                ExceptionKind.REDACTED_VALUE,
                Severity.INFORMATIONAL,
                f"{documents[doc_id].filename} p.{page}: {len(boxes)} redacted region(s)",
                "Anything under a redaction cannot be read and is not extracted"
                + (
                    "; a value was read next to one (see the related exception)."
                    if (doc_id, page) in flagged
                    else "."
                ),
                None,
                [],
                {"document_id": str(doc_id), "page": page, "regions": boxes},
            )
        )
    return findings


def _first_fact_date(
    candidates: list[Candidate], facts: Sequence[CanonicalFact], key: str
) -> tuple[int, date] | None:
    for fact in facts:
        c = candidates[fact.candidate]
        if c.field_key == key and isinstance(c.value, date) and not isinstance(c.value, datetime):
            return fact.candidate, c.value
    return None


def _freshness_findings(
    settings: Settings, candidates: list[Candidate], facts: Sequence[CanonicalFact]
) -> list[Finding]:
    findings: list[Finding] = []
    opens = _first_fact_date(candidates, facts, "issue.date_open")
    if settings.appraisal_as_of is not None:
        reference, reference_label = settings.appraisal_as_of.date(), "the appraisal date"
    elif opens is not None:
        reference, reference_label = opens[1], "the bid opening date"
    else:
        return findings
    for key, limit, what in (
        ("rating.date", settings.rating_max_age_days, "credit rating"),
        ("exposure.as_of", settings.exposure_max_age_days, "exposure statement"),
    ):
        found = _first_fact_date(candidates, facts, key)
        if found is None:
            continue
        index, when = found
        age = reference - when
        if age > timedelta(days=limit):
            findings.append(
                Finding(
                    ExceptionKind.STALE_DATA,
                    Severity.CONDITIONAL,
                    f"The {what} may be out of date",
                    f"It is dated {when:%d %b %Y}, {age.days} days before {reference_label} "
                    f"({reference:%d %b %Y}); the limit is {limit} days. Obtain a current one or confirm it still applies.",
                    key,
                    [index],
                    {"age_days": age.days, "limit_days": limit},
                )
            )
    return findings


def _basis_findings(candidates: list[Candidate], facts: Sequence[CanonicalFact]) -> list[Finding]:
    """Financial statements on more than one accounting basis cannot feed one set of ratios."""
    bases: dict[str, list[int]] = defaultdict(list)
    for fact in facts:
        c = candidates[fact.candidate]
        if c.field_key.startswith("fin.") and c.basis:
            bases[c.basis].append(fact.candidate)
    if len(bases) < 2:
        return []
    summary = "; ".join(f"{basis}: {len(ids)} figures" for basis, ids in sorted(bases.items()))
    return [
        Finding(
            ExceptionKind.BASIS_MISMATCH,
            Severity.CRITICAL,
            "Financial figures are on more than one accounting basis",
            f"{summary}. Figures on different bases are never compared or combined; the financial "
            "engine must be told which basis to use.",
            None,
            [ids[0] for ids in bases.values()],
            {"bases": sorted(bases)},
        )
    ]


def _model_reading_findings(
    candidates: list[Candidate], facts: Sequence[CanonicalFact]
) -> list[Finding]:
    """A fact whose shown value came from the Vision-LLM fallback needs a person to confirm it."""
    findings: list[Finding] = []
    for fact in facts:
        c = candidates[fact.candidate]
        if c.evidence.method != ExtractionMethod.VISION_LLM:
            continue
        spec = get_spec(c.field_key)
        grounding = str(c.details.get("grounding", ""))
        findings.append(
            Finding(
                ExceptionKind.MODEL_READING,
                Severity.CRITICAL if spec.mandatory else Severity.CONDITIONAL,
                f"{spec.label}: read by the vision model, not by the rule-based extractor",
                f"{c.raw!r} on page {c.evidence.page} of {c.document_ref or 'the document'} was "
                f"read by {c.extractor}. {grounding.capitalize() or 'Check it'}. Confirm it "
                "against the page before it is used.",
                c.field_key,
                [fact.candidate],
                {"provider": c.details.get("provider"), "grounding": grounding},
            )
        )
    return findings


def verify(
    session: Session,
    settings: Settings,
    candidates: list[Candidate],
    owner: Sequence[Document],
    facts: Sequence[CanonicalFact],
) -> list[Finding]:
    """Checks on the readings, run after reconciliation."""
    return [
        *_redaction_findings(session, candidates, owner),
        *_freshness_findings(settings, candidates, facts),
        *_basis_findings(candidates, facts),
        *_model_reading_findings(candidates, facts),
    ]
