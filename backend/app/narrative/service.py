"""Generate, check, store, review and expire AI-generated analysis sections."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    Confidentiality,
    NarrativeSection,
    ReviewAction,
    ReviewEvent,
    Run,
    RunStatus,
    utcnow,
)
from app.narrative import PROMPT_VERSION, SECTION_KEYS
from app.narrative.checks import check_section
from app.narrative.evidence import EvidencePack, build_pack
from app.narrative.provider import (
    NarrativeProvider,
    NarrativeProviderError,
    build_narrative_provider,
)
from app.review.corrections import ReviewConflict, ReviewInvalid, require_actor, require_rationale
from app.review.facts import active_fields
from app.review.lineage import current_metrics
from app.review.propagation import invalidate_sign_offs

DRAFT, ACCEPTED, REJECTED, STALE, SUPERSEDED = (
    "draft",
    "accepted",
    "rejected",
    "stale",
    "superseded",
)
_LIVE = (DRAFT, ACCEPTED)
_GENERATABLE = {RunStatus.COMPLETED, RunStatus.INTERRUPTED}


class NarrativeUnavailable(RuntimeError):
    """Narrative generation is switched off or not allowed here (HTTP 409 with the reason)."""


def gate(settings: Settings, provider: NarrativeProvider | None) -> Confidentiality | None:
    """The most confidential document whose facts may be sent, or None when nothing leaves.

    Raises NarrativeUnavailable when no provider is configured or external use is not approved.
    """
    if provider is None:
        raise NarrativeUnavailable(
            "AI-generated analysis is switched off (AURIS_NARRATIVE_PROVIDER=none)"
        )
    if not provider.external:
        return None
    if not settings.narrative_approved:
        raise NarrativeUnavailable(
            "sending verified facts to an external model is not approved (AURIS_NARRATIVE_APPROVED)"
        )
    return Confidentiality(settings.narrative_max_confidentiality)


def check_settings(settings: Settings) -> None:
    """The configuration-level gate, checked before any provider (or SDK) is loaded."""
    if settings.narrative_provider == "none":
        raise NarrativeUnavailable(
            "AI-generated analysis is switched off (AURIS_NARRATIVE_PROVIDER=none)"
        )
    if settings.narrative_provider == "anthropic" and not settings.narrative_approved:
        raise NarrativeUnavailable(
            "sending verified facts to an external model is not approved (AURIS_NARRATIVE_APPROVED)"
        )


def configured_provider(settings: Settings) -> NarrativeProvider:
    check_settings(settings)
    try:
        provider = build_narrative_provider(settings)
    except (NarrativeProviderError, ValueError, OSError) as exc:
        raise NarrativeUnavailable(str(exc)) from exc
    assert provider is not None
    return provider


def evidence_pack(session: Session, settings: Settings, run_id: uuid.UUID) -> EvidencePack:
    """The pack a generation would send now, for a reviewer to inspect first."""
    if settings.narrative_provider == "none":
        return build_pack(session, run_id, None)
    check_settings(settings)
    external = settings.narrative_provider == "anthropic"
    max_level = Confidentiality(settings.narrative_max_confidentiality) if external else None
    return build_pack(session, run_id, max_level)


def current_sections(session: Session, run_id: uuid.UUID) -> list[NarrativeSection]:
    """The latest revision of each section (any status but superseded), in note order."""
    rows = session.scalars(
        select(NarrativeSection)
        .where(NarrativeSection.run_id == run_id, NarrativeSection.status != SUPERSEDED)
        .order_by(NarrativeSection.section_key, NarrativeSection.revision)
    )
    latest = {row.section_key: row for row in rows}
    return [latest[k] for k in SECTION_KEYS if k in latest]


def stale_reason(
    row: NarrativeSection,
    active: set[str],
    metrics: dict[str, str | None],
) -> str | None:
    """Why a section no longer matches what the run relies on, or None."""
    cited = {c for p in row.paragraphs or [] for c in p.get("citations", [])}
    for item_id in sorted(cited):
        source = (row.sources or {}).get(item_id) or {}
        if source.get("type") == "field" and source.get("id") not in active:
            return f"cited fact {source.get('key')} ({item_id}) was corrected or replaced"
        if source.get("type") == "metric" and (
            source.get("key") not in metrics
            or metrics[source["key"]] != source.get("snapshot_hash")
        ):
            return f"cited calculation {source.get('key')} ({item_id}) changed"
    return None


def _live_inputs(session: Session, run_id: uuid.UUID) -> tuple[set[str], dict[str, str | None]]:
    active = {str(f.id) for f in active_fields(session, run_id)}
    metrics = {m.metric_key: m.snapshot_hash for m in current_metrics(session, run_id)}
    return active, metrics


def refresh_staleness(session: Session, run_id: uuid.UUID) -> list[str]:
    """Mark draft or accepted sections stale when what they cite changed. Returns their keys."""
    rows = [r for r in current_sections(session, run_id) if r.status in _LIVE]
    if not rows:
        return []
    active, metrics = _live_inputs(session, run_id)
    expired = []
    for row in rows:
        reason = stale_reason(row, active, metrics)
        if reason:
            row.status, row.stale_reason = STALE, reason
            expired.append(row.section_key)
    session.flush()
    return expired


def pending_review(session: Session, run_id: uuid.UUID) -> list[str]:
    """Sections with current analysis that no reviewer has accepted or rejected yet.

    Read-only: a draft whose sources changed is stale, so it is not counted.
    """
    drafts = [r for r in current_sections(session, run_id) if r.status == DRAFT and r.paragraphs]
    if not drafts:
        return []
    active, metrics = _live_inputs(session, run_id)
    return [r.section_key for r in drafts if stale_reason(r, active, metrics) is None]


def _source(pack: EvidencePack, item_id: str) -> dict[str, Any]:
    """What a citation points at. A calculation also records the pages of its inputs, so the
    note can say which document pages a calculated figure ultimately comes from."""
    item = pack.by_id[item_id]
    source: dict[str, Any] = {**pack.sources[item_id], "citation": item["citation"]}
    if source.get("type") == "metric":
        inputs = [pack.sources[i] for i in item.get("inputs", []) if i in pack.sources]
        source["documents"] = [
            {"document": i.get("document", ""), "page": i.get("page")}
            for i in inputs
            if i.get("type") == "field"
        ]
    return source


def generate(
    session: Session,
    settings: Settings,
    run: Run,
    actor: str,
    provider: NarrativeProvider | None = None,
) -> list[NarrativeSection]:
    """Write a new draft revision of every section. Older revisions are kept, superseded."""
    actor = require_actor(actor)
    if run.status not in _GENERATABLE:
        raise ReviewConflict(f"run is {run.status.value}; analysis needs a completed run")
    provider = provider if provider is not None else configured_provider(settings)
    max_level = gate(settings, provider)
    pack = build_pack(session, run.id, max_level)
    if not pack.items:
        raise ReviewInvalid("no verified facts or calculations to write about yet")
    try:
        answer = provider.write(pack.public(), pack.inputs_hash)
    except NarrativeProviderError as exc:
        raise NarrativeUnavailable(f"{provider.name}: {exc}") from exc
    by_key = {s.key: s.model_dump() for s in answer.sections if s.key in SECTION_KEYS}
    items = pack.by_id
    previous = {r.section_key: r for r in current_sections(session, run.id)}
    revisions: dict[str, int] = {}
    for row in session.scalars(select(NarrativeSection).where(NarrativeSection.run_id == run.id)):
        revisions[row.section_key] = max(revisions.get(row.section_key, 0), row.revision)
    created = []
    for key in SECTION_KEYS:
        checked = check_section(by_key.get(key, {}), items)
        if key in previous:
            previous[key].status = SUPERSEDED
        cited = {c for p in checked.paragraphs + checked.risk_flags for c in p["citations"]}
        paragraphs = checked.paragraphs + [{**f, "risk_flag": True} for f in checked.risk_flags]
        row = NarrativeSection(
            run_id=run.id,
            section_key=key,
            revision=revisions.get(key, 0) + 1,
            status=DRAFT,
            provider=provider.name,
            model=answer.served_by if provider.external else provider.model,
            prompt_version=PROMPT_VERSION,
            inputs_hash=pack.inputs_hash,
            paragraphs=paragraphs,
            rejected=checked.rejected,
            sources={c: _source(pack, c) for c in sorted(cited)},
            requested_by=actor,
        )
        session.add(row)
        created.append(row)
    # Withdrawing every new section must never reactivate a prior release.
    invalidate_sign_offs(session, run.id, f"analysis generated by {actor}")
    return created


def decide(
    session: Session,
    run: Run,
    section_key: str,
    section_id: uuid.UUID,
    actor: str,
    rationale: str,
    *,
    accept: bool,
) -> NarrativeSection:
    """A reviewer accepts or rejects the current revision of one section, with a rationale."""
    actor, rationale = require_actor(actor), require_rationale(rationale)
    if section_key not in SECTION_KEYS:
        raise LookupError(f"unknown analysis section {section_key}")
    refresh_staleness(session, run.id)
    row = next((r for r in current_sections(session, run.id) if r.section_key == section_key), None)
    if row is None:
        raise LookupError(f"no analysis has been generated for {section_key}")
    if row.id != section_id:
        raise ReviewConflict("This section has been regenerated. Review the new revision first.")
    if row.status == STALE:
        raise ReviewConflict(f"the analysis is stale ({row.stale_reason}); generate it again")
    if accept and row.status != DRAFT:
        raise ReviewConflict(f"only a draft can be accepted; this one is {row.status}")
    if not accept and row.status not in _LIVE:
        raise ReviewConflict(f"this analysis is already {row.status}")
    if accept and not row.paragraphs:
        raise ReviewConflict("there is nothing to accept: every paragraph failed the checks")
    before = {"status": row.status, "revision": row.revision}
    row.status = ACCEPTED if accept else REJECTED
    row.reviewed_by, row.review_rationale, row.reviewed_at = actor, rationale, utcnow()
    event = ReviewEvent(
        run_id=run.id,
        actor=actor,
        action=ReviewAction.APPROVE if accept else ReviewAction.REJECT,
        target_type="narrative_section",
        target_id=str(row.id),
        before=before,
        after={"status": row.status, "revision": row.revision, "section": section_key},
        rationale=rationale,
    )
    session.add(event)
    invalidate_sign_offs(session, run.id, f"analysis {row.status} by {actor}")
    return row


def to_dict(row: NarrativeSection) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "section_key": row.section_key,
        "revision": row.revision,
        "status": row.status,
        "provider": row.provider,
        "model": row.model,
        "prompt_version": row.prompt_version,
        "inputs_hash": row.inputs_hash,
        "paragraphs": row.paragraphs,
        "rejected": row.rejected,
        "sources": row.sources,
        "requested_by": row.requested_by,
        "reviewed_by": row.reviewed_by,
        "review_rationale": row.review_rationale,
        "reviewed_at": row.reviewed_at,
        "stale_reason": row.stale_reason,
        "created_at": row.created_at,
    }
