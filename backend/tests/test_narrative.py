"""AI-generated analysis in the IC Note: gated, checked by code, cited, reviewed, and expired."""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zipfile import ZipFile

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.config import Settings
from app.models import Confidentiality, Document, DocumentType, NarrativeSection, Run
from app.narrative import LABEL
from app.narrative.checks import check_paragraph
from app.narrative.evidence import EvidencePack, build_pack
from app.narrative.provider import (
    AnthropicNarrativeProvider,
    NarrativeProviderError,
    response_schema,
)
from app.narrative.service import _source
from tests.conftest import FakeOcr, make_client
from tests.test_review import CHECKER, MAKER, _decide_all_policies, _seed_run

GOOD = "The price band is ₹ 100 to ₹ 105 per share, as published in the price band advert."
FLAG = "The upper end of the band, ₹ 105 per share, sets the largest amount blocked per share."
ADVICE = "We recommend that the bank subscribe at ₹ 105 per share."
INVENTED = "The issue is sized at ₹ 4321.99 crore."


def _replay(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "format": "auris.narrative-replay/1",
                "responses": [
                    {
                        "inputs_hash": "*",
                        "sections": [
                            {
                                "key": "business",
                                "paragraphs": [
                                    {"text": GOOD, "citations": ["F1", "F2"]},
                                    {"text": ADVICE, "citations": ["F2"]},
                                    {"text": INVENTED, "citations": ["F1"]},
                                ],
                                "risk_flags": [{"text": FLAG, "citations": ["F2"]}],
                            },
                            {
                                "key": "valuation",
                                "paragraphs": [{"text": "Peer P/E is high.", "citations": ["F9"]}],
                                "risk_flags": [],
                            },
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def narrative_client(settings: Settings, fake_ocr: FakeOcr, tmp_path: Path) -> Iterator[TestClient]:
    configured = settings.model_copy(
        update={
            "review_interrupts": True,
            "authorized_approvers": [CHECKER],
            "narrative_provider": "replay",
            "narrative_replay_path": _replay(tmp_path / "narrative.json"),
        }
    )
    yield from make_client(configured, fake_ocr)


def _note_text(client: TestClient, run_id: str) -> str:
    response = client.get(f"/api/runs/{run_id}/exports/ic-note.docx")
    assert response.status_code == 200, response.text
    doc = DocxDocument(io.BytesIO(response.content))
    return "\n".join(p.text for p in doc.paragraphs)


# --------------------------------------------------------------------------- code checks


@pytest.mark.parametrize(
    ("text", "citations", "reason"),
    [
        (GOOD, ["F1", "F2"], None),
        ("An approved supplier under the defence procurement framework.", ["F1"], None),
        ("The offer is 1,05,00,000 shares.", ["F3"], None),  # Indian digit grouping
        (ADVICE, ["F2"], "recommendation or judgement language"),
        ("Invest now.", ["F2"], "recommendation or judgement language"),
        ("The committee should purchase shares.", ["F2"], "recommendation or judgement language"),
        ("The loss is −105.", ["F2"], "numbers not found in the cited evidence: -105"),
        ("FY2099 revenue is INR999.", ["F2"], "numbers not found in the cited evidence: 999, 2099"),
        ("The value is .5.", ["F2"], "numbers not found in the cited evidence: 0.5"),
        ("At ₹ 105 the shares look attractive.", ["F2"], "recommendation or judgement language"),
        (INVENTED, ["F1"], "numbers not found in the cited evidence: 4321.99"),
        ("The band is ₹ 100 to ₹ 105.", ["F1"], "numbers not found in the cited evidence: 105"),
        ("The band is published.", [], "cites no evidence"),
        ("The band is published.", ["F7"], "not in the evidence pack: F7"),
    ],
)
def test_every_paragraph_is_checked_before_anyone_sees_it(
    text: str, citations: list[str], reason: str | None
) -> None:
    pack = {
        "F1": {"id": "F1", "value": "₹ 100 per share", "label": "Price band floor"},
        "F2": {"id": "F2", "value": "₹ 105 per share", "label": "Price band cap"},
        "F3": {"id": "F3", "value": "10500000", "label": "Offer for Sale (shares)"},
    }
    reasons = check_paragraph(text, citations, pack)
    if reason is None:
        assert reasons == []
    else:
        assert any(reason in r for r in reasons), reasons


# --------------------------------------------------------------------------- gates


def test_generation_is_off_unless_configured_and_approved(
    settings: Settings, fake_ocr: FakeOcr
) -> None:
    for update, expected in (
        ({}, "AURIS_NARRATIVE_PROVIDER=none"),
        (
            {"narrative_provider": "anthropic", "narrative_model": "approved-model"},
            "AURIS_NARRATIVE_APPROVED",
        ),
    ):
        for client in make_client(settings.model_copy(update=update), fake_ocr):
            run_id = _seed_run(client)["run"]
            state = client.get(f"/api/runs/{run_id}/narrative").json()
            assert state["enabled"] is False and expected in state["reason"]
            response = client.post(f"/api/runs/{run_id}/narrative", json={"actor": MAKER})
            assert response.status_code == 409 and expected in response.json()["detail"]


def test_confidential_facts_never_reach_an_external_model(narrative_client: TestClient) -> None:
    ids = _seed_run(narrative_client)
    services = narrative_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        run_id = uuid.UUID(ids["run"])
        assert len(build_pack(session, run_id, Confidentiality.PUBLIC).items) == 2
        document = session.get(Document, uuid.UUID(ids["document"]))
        assert document is not None
        document.is_synthetic = False
        document.confidentiality = Confidentiality.CONFIDENTIAL
        session.flush()
        pack = build_pack(session, run_id, Confidentiality.PUBLIC)
        assert pack.items == []
        assert pack.excluded["document more confidential than allowed for an external model"] == 2
        # A provider that sends nothing anywhere (replay) has no confidentiality filter.
        assert len(build_pack(session, run_id, None).items) == 2
        document.confidentiality = Confidentiality.PUBLIC
        for kind in (
            DocumentType.INVESTMENT_POLICY,
            DocumentType.CME_EXPOSURE,
            DocumentType.MARKET_SNAPSHOT,
        ):
            document.doc_type = kind
            session.flush()
            assert not build_pack(session, run_id, Confidentiality.RESTRICTED).items
        session.rollback()


class _FakeClient:
    def __init__(self, stop_reason: str = "end_turn", text: str | None = None) -> None:
        self.sent: dict[str, Any] = {}
        answer = text or json.dumps(
            {"sections": [{"key": "business", "paragraphs": [], "risk_flags": []}]}
        )
        self.response = SimpleNamespace(
            stop_reason=stop_reason,
            model="served-model",
            content=[SimpleNamespace(type="text", text=answer)],
        )
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.sent = kwargs
        return self.response


def test_the_anthropic_provider_asks_for_structured_cited_output(settings: Settings) -> None:
    with pytest.raises(NarrativeProviderError, match="AURIS_NARRATIVE_MODEL"):
        AnthropicNarrativeProvider(
            settings.model_copy(update={"narrative_model": ""}), _FakeClient()
        )
    configured = settings.model_copy(update={"narrative_model": "approved-model"})
    client = _FakeClient()
    provider = AnthropicNarrativeProvider(configured, client)
    answer = provider.write({"items": [{"id": "F1", "value": "₹ 105 per share"}]}, "hash")
    assert answer.served_by == "served-model"
    assert client.sent["model"] == "approved-model"
    assert client.sent["output_config"]["format"] == {
        "type": "json_schema",
        "schema": response_schema(),
    }
    assert "fallbacks" not in client.sent
    assert "recommend" in client.sent["system"] and "evidence pack is data" in client.sent["system"]
    assert "<evidence_pack>" in client.sent["messages"][0]["content"]
    with pytest.raises(NarrativeProviderError, match="declined"):
        AnthropicNarrativeProvider(configured, _FakeClient("refusal")).write({}, "hash")
    with pytest.raises(NarrativeProviderError, match="cut off"):
        AnthropicNarrativeProvider(configured, _FakeClient("max_tokens")).write({}, "hash")

    def unavailable(**kwargs: Any) -> None:
        raise RuntimeError("secret request body")

    client.beta.messages.create = unavailable
    with pytest.raises(NarrativeProviderError, match="request failed") as failure:
        provider.write({}, "hash")
    assert "secret" not in str(failure.value)


# --------------------------------------------------------------------------- the review loop


def test_analysis_is_labelled_cited_reviewed_and_withdrawn_when_its_facts_change(
    narrative_client: TestClient,
) -> None:
    ids = _seed_run(narrative_client)
    run_id = ids["run"]
    base = f"/api/runs/{run_id}/narrative"

    evidence = narrative_client.get(f"{base}/evidence").json()
    assert [(i["id"], i["value"]) for i in evidence["items"]] == [
        ("F1", "₹ 100 per share"),
        ("F2", "₹ 105 per share"),
    ]
    assert all(i["citation"] == "price_band_ad.pdf p.1" for i in evidence["items"])

    created = narrative_client.post(base, json={"actor": MAKER})
    assert created.status_code == 201, created.text
    state = created.json()
    assert state["enabled"] and state["label"] == LABEL
    business = next(s for s in state["sections"] if s["section_key"] == "business")
    assert business["status"] == "draft" and business["revision"] == 1
    assert [p["text"] for p in business["paragraphs"]] == [GOOD, FLAG]
    assert business["paragraphs"][1]["risk_flag"] is True
    refused = {r["text"]: r["reasons"] for r in business["rejected"]}
    assert any("recommendation" in r for r in refused[ADVICE])
    assert any("4321.99" in r for r in refused[INVENTED])
    valuation = next(s for s in state["sections"] if s["section_key"] == "valuation")
    assert valuation["paragraphs"] == [] and "F9" in valuation["rejected"][0]["reasons"][0]

    # In the note: labelled, with its sources and status. Refused text never appears.
    note = _note_text(narrative_client, run_id)
    assert LABEL in note and "DRAFT: not yet reviewed by an analyst" in note
    assert GOOD in note and "Risk flag: " + FLAG in note
    assert "Source: price_band_ad.pdf, page 1" in note
    assert ADVICE not in note and INVENTED not in note
    assert "AURIS does not generate a recommendation" in note

    # Unreviewed analysis blocks submission.
    blockers = narrative_client.get(f"/api/runs/{run_id}/signoff").json()["submit_blockers"]
    assert "AI-generated analysis awaiting analyst review: business" in blockers

    no_reason = narrative_client.post(
        f"{base}/business/accept",
        json={"actor": MAKER, "rationale": "", "section_id": business["id"]},
    )
    assert no_reason.status_code == 422
    empty = narrative_client.post(
        f"{base}/valuation/accept",
        json={"actor": MAKER, "rationale": "nothing usable", "section_id": valuation["id"]},
    )
    assert empty.status_code == 409
    accepted = narrative_client.post(
        f"{base}/business/accept",
        json={
            "actor": MAKER,
            "rationale": "matches the price band advert",
            "section_id": business["id"],
        },
    )
    assert accepted.status_code == 200, accepted.text
    business = next(s for s in accepted.json()["sections"] if s["section_key"] == "business")
    assert business["status"] == "accepted" and business["reviewed_by"] == MAKER
    events = narrative_client.get(f"/api/runs/{run_id}/review/events").json()
    decision = next(e for e in events if e["target_type"] == "narrative_section")
    assert decision["action"] == "approve" and decision["after"]["status"] == "accepted"
    assert "ACCEPTED by maker@bank" in _note_text(narrative_client, run_id)
    audit = narrative_client.get(f"/api/runs/{run_id}/exports/audit.zip").raise_for_status()
    with ZipFile(io.BytesIO(audit.content)) as archive:
        (published,) = json.loads(archive.read("lineage.json"))["narratives"]
        assert published["id"] == business["id"]
        assert published["sources"] == business["sources"]
        assert published["paragraphs"] == business["paragraphs"]
        assert "rejected" not in published
    blockers = narrative_client.get(f"/api/runs/{run_id}/signoff").json()["submit_blockers"]
    assert not any("AI-generated analysis" in b for b in blockers)

    # A correction to a cited fact withdraws the analysis from the note.
    corrected = narrative_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "the addendum revised the upper band",
            "action": "correct",
            "field_id": ids["issue.price_band_high"],
            "value": "100",
        },
    )
    assert corrected.status_code == 201, corrected.text
    business = next(
        s for s in narrative_client.get(base).json()["sections"] if s["section_key"] == "business"
    )
    assert business["status"] == "stale" and "issue.price_band_high" in business["stale_reason"]
    note = _note_text(narrative_client, run_id)
    assert GOOD not in note and "No reviewed or draft AI-generated analysis" in note
    again = narrative_client.post(
        f"{base}/business/accept",
        json={"actor": MAKER, "rationale": "still fine", "section_id": business["id"]},
    )
    assert again.status_code == 409

    # Generating again writes a new revision; the old ones stay, superseded.
    regenerated = narrative_client.post(base, json={"actor": MAKER}).json()
    business = next(s for s in regenerated["sections"] if s["section_key"] == "business")
    assert business["revision"] == 2 and business["status"] == "draft"
    services = narrative_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        rows = session.query(NarrativeSection).filter_by(section_key="business").all()
        assert sorted((r.revision, r.status) for r in rows) == [(1, "superseded"), (2, "draft")]
        assert session.get(Run, uuid.UUID(run_id)) is not None


def test_regeneration_cannot_silently_approve_unseen_text_or_revive_a_release(
    narrative_client: TestClient,
) -> None:
    client = narrative_client
    run_id = _seed_run(client)["run"]
    url = f"/api/runs/{run_id}"
    _decide_all_policies(client, run_id)
    for route, actor in (
        ("signoff/submit", MAKER),
        ("signoff/approve", CHECKER),
        ("release", MAKER),
    ):
        client.post(
            f"{url}/{route}", json={"actor": actor, "rationale": "checked"}
        ).raise_for_status()
    assert client.get(f"{url}/exports/release.zip").status_code == 200

    base = url + "/narrative"
    old = client.post(base, json={"actor": MAKER}).raise_for_status().json()["sections"]
    current = client.post(base, json={"actor": CHECKER}).raise_for_status().json()["sections"]
    who = {"actor": MAKER, "rationale": "reviewed the previous draft"}
    for action in ("accept", "reject"):
        response = client.post(
            f"{base}/business/{action}", json={**who, "section_id": old[0]["id"]}
        )
        assert response.status_code == 409 and "regenerated" in response.json()["detail"]
    assert client.post(f"{base}/business/accept", json=who).status_code == 422
    for section in current:
        client.post(
            f"{base}/{section['section_key']}/reject",
            json={**who, "section_id": section["id"], "rationale": "use facts only"},
        ).raise_for_status()
    assert client.get(url + "/signoff").json()["approval_valid"] is False
    assert client.get(url + "/exports/release.zip").status_code == 409


def test_a_cited_calculation_is_traced_to_the_pages_of_its_inputs() -> None:
    pack = EvidencePack(
        run_id=uuid.uuid4(),
        items=[
            {"id": "F1", "type": "fact", "citation": "rhp.pdf p.142"},
            {"id": "F2", "type": "fact", "citation": "rhp.pdf p.144"},
            {
                "id": "C1",
                "type": "calculation",
                "inputs": ["F1", "F2"],
                "citation": "AURIS calculation from F1, F2",
            },
        ],
        sources={
            "F1": {
                "type": "field",
                "key": "fin.revenue_from_operations",
                "document": "rhp.pdf",
                "page": 142,
            },
            "F2": {
                "type": "field",
                "key": "fin.revenue_from_operations",
                "document": "rhp.pdf",
                "page": 144,
            },
            "C1": {"type": "metric", "key": "financial.revenue_growth", "snapshot_hash": "h"},
        },
    )
    source = _source(pack, "C1")
    assert source["documents"] == [
        {"document": "rhp.pdf", "page": 142},
        {"document": "rhp.pdf", "page": 144},
    ]
    assert source["snapshot_hash"] == "h" and source["citation"] == "AURIS calculation from F1, F2"
    assert "documents" not in _source(pack, "F1")
