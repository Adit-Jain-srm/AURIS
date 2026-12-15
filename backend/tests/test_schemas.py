"""The published contract schemas match the code, and the committed fixtures match the schemas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.devtools.schemas import DEFAULT_DIR, published, render
from app.extraction.evaluate import GoldKey

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", sorted(published()))
def test_the_committed_schema_matches_the_code(name: str) -> None:
    path = DEFAULT_DIR / name
    assert path.exists(), f"{name} is not published: run python -m app.devtools.schemas"
    assert path.read_text(encoding="utf-8") == render(published()[name]), (
        f"{name} is stale: run python -m app.devtools.schemas and commit the result"
    )


def test_no_unknown_schema_files_are_left_behind() -> None:
    assert sorted(p.name for p in DEFAULT_DIR.glob("*.json")) == sorted(published())


def _answer_keys() -> list[str]:
    """Committed answer keys (files with `facts`; the ingestion label file has `fields`)."""
    found = []
    for path in sorted((REPO / "fixtures").glob("**/labels/gold_*.json")):
        if "facts" in json.loads(path.read_text(encoding="utf-8")):
            found.append(path.relative_to(REPO).as_posix())
    return found


def test_the_synthetic_packet_key_is_among_the_checked_keys() -> None:
    assert "fixtures/synthetic/packet/labels/gold_packet.json" in _answer_keys()


@pytest.mark.parametrize("key", _answer_keys())
def test_committed_answer_keys_follow_the_gold_key_format(key: str) -> None:
    gold = GoldKey.model_validate(json.loads((REPO / key).read_text(encoding="utf-8")))
    assert gold.facts
    assert "SYNTHETIC" in gold.label.upper()
