"""Stable evidence identifiers."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from app.models import ExtractionMethod


def stable_evidence_id(
    document_sha256: str,
    page_number: int,
    bbox: Sequence[float],
    method: ExtractionMethod,
    text: str,
) -> str:
    """Deterministic id for a source region.

    Re-extracting the same document gives the same ids, so citations survive
    re-runs. Different text in the same box (e.g. a new OCR model) gives a new id,
    so an evidence record never silently changes.
    """
    region = ",".join(f"{value:.1f}" for value in bbox)
    text_hash = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
    payload = f"{document_sha256}|{page_number}|{method.value}|{region}|{text_hash}"
    return "ev_" + hashlib.sha256(payload.encode()).hexdigest()[:32]
