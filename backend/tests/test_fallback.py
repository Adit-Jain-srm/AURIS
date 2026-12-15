"""The gated Vision-LLM fallback: routing, gates, code checks on model readings, providers.

No test here calls an external model. The Anthropic provider is exercised with a stand-in
client that records the request and returns a canned answer.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.extraction.base import ExtractionOutput, Note
from app.extraction.catalog import get_spec
from app.extraction.context import DocumentContext
from app.extraction.fallback import (
    REPLAY_FORMAT,
    AnthropicProvider,
    Ask,
    PageRequest,
    ReplayProvider,
    VisionFallback,
    VisionPage,
    VisionProviderError,
    VisionReading,
    check_reading,
    fit_for_vision,
    gate,
    response_schema,
    route,
)
from app.extraction.pages import EvidenceRef
from app.extraction.periods import fiscal_year
from app.extraction.types import Candidate
from app.models import (
    Confidentiality,
    Document,
    DocumentType,
    ExtractionMethod,
    ValidationStatus,
)
from tests.conftest import _client

SYNTHETIC = "SYNTHETIC TEST DOCUMENT - NOT TONBO DATA"


def _pdf(lines: list[str], *, scanned: bool = False) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 72.0
    for line in lines:
        page.insert_text((56, y), line, fontsize=11)
        y += 22
    if scanned:  # the same page as a picture with no text layer, like a scan nobody OCR'd
        image = page.get_pixmap(dpi=100).tobytes("png")
        out = pymupdf.open()
        blank = out.new_page(width=595, height=842)
        blank.insert_image(blank.rect, stream=image)
        data = out.tobytes()
        out.close()
    else:
        data = doc.tobytes()
    doc.close()
    return data


RATING_LINES = [
    SYNTHETIC,
    "Credit opinion: Example Optics Limited",
    "Rating agency: Example Ratings Limited",
    "Our view on the bank lines is reaffirmed at EX-BBB+ (Long-term rating)",
    "with the Rating outlook kept at Stable.",
    "Rating date: 14 August 2026",
]
# Built once: a PDF written twice gets a new file ID, so its SHA-256 (which a replay is keyed
# by) would differ.
RATING_PDF = _pdf(RATING_LINES)


def _document(
    data: bytes,
    doc_type: DocumentType = DocumentType.RATING_RATIONALE,
    *,
    confidentiality: Confidentiality = Confidentiality.PUBLIC,
    synthetic: bool = True,
) -> Document:
    return Document(
        id=uuid.uuid4(),
        filename="rating.pdf",
        doc_type=doc_type,
        sha256=hashlib.sha256(data).hexdigest(),
        confidentiality=confidentiality,
        is_synthetic=synthetic,
    )


def _context(data: bytes, settings: Settings) -> DocumentContext:
    return DocumentContext.from_bytes(
        data, document_sha256=hashlib.sha256(data).hexdigest(), filename="x.pdf", settings=settings
    )


def _reading(key: str, quote: str, value: str, unit: str = "text", **extra: Any) -> VisionReading:
    return VisionReading(
        field_key=key,
        found=True,
        printed_text=quote,
        value=value,
        unit=unit,
        confidence=0.9,
        **extra,
    )


class Recorder:
    """A local provider that answers from a list and remembers what it was asked."""

    name = "recorder"

    def __init__(self, readings: list[VisionReading], *, external: bool = False) -> None:
        self.readings = readings
        self.external = external
        self.requests: list[PageRequest] = []

    def read(self, request: PageRequest) -> VisionPage:
        self.requests.append(request)
        return VisionPage(readings=self.readings, served_by="recorder")


def _ocr_candidate(key: str, value: object, confidence: float | None, **extra: Any) -> Candidate:
    return Candidate(
        field_key=key,
        value=value,  # type: ignore[arg-type]
        unit=get_spec(key).unit,
        raw=str(value),
        evidence=EvidenceRef(2, (10, 10, 50, 20), str(value), ExtractionMethod.OCR, confidence),
        extractor="test",
        source_type=DocumentType.RHP,
        **extra,
    )


# --------------------------------------------------------------------------- sizing


def test_page_images_are_sized_so_the_model_does_not_resize_them() -> None:
    # The examples from the API's documentation (standard tier: 1568 px, 1568 tiles).
    assert fit_for_vision(1920, 1080, 1568, 1568) == (1456, 819)
    assert fit_for_vision(1075, 1520, 1568, 1568) == (924, 1307)
    # An A4 page on the high-resolution tier stays within both limits.
    width, height = fit_for_vision(595, 842, 2576, 4784)
    assert max(width, height) <= 2576
    assert -(-width // 28) * -(-height // 28) <= 4784
    assert abs(width / height - 595 / 842) < 0.01


# --------------------------------------------------------------------------- routing


def test_routing_asks_only_for_what_the_extractor_could_not_read_well() -> None:
    output = ExtractionOutput(
        candidates=[
            _ocr_candidate("issue.face_value", Decimal(10), 0.62),  # shaky OCR: re-read it
            _ocr_candidate("issue.lot_size", Decimal(140), 0.99),  # confident: leave it
            # A blank the document really prints is not "missing": never routed.
            _ocr_candidate("issue.price_band_low", None, 0.99, status=ValidationStatus.PLACEHOLDER),
        ],
        notes=[Note("skipped", "fin.pat", "statement table could not be read", page=7)],
    )
    asks = route(DocumentType.RHP, output, 0.90)
    by_key = {a.field_key: a for a in asks}
    assert by_key["issue.face_value"].page == 2
    assert by_key["issue.face_value"].reason.startswith("low OCR confidence (0.62")
    assert "issue.lot_size" not in by_key
    assert "issue.price_band_low" not in by_key
    assert by_key["fin.pat"].page == 7 and "skipped" in by_key["fin.pat"].reason
    # Mandatory RHP fields nobody read are asked for; open-ended lists are not.
    assert by_key["fin.total_assets"].reason == "mandatory field not found by the extractor"
    assert "anchor.investor_shares" not in by_key
    assert "issue.lead_managers" not in by_key  # a list
    # A document that is only a secondary source is not asked for the RHP's facts.
    nse_asks = route(DocumentType.MARKET_SNAPSHOT, ExtractionOutput([], []), 0.90)
    assert nse_asks == []


# --------------------------------------------------------------------------- gates


def test_nothing_leaves_without_approval_and_a_low_enough_confidentiality(
    settings: Settings,
) -> None:
    public = _document(b"a", synthetic=False)
    secret = _document(b"b", confidentiality=Confidentiality.CONFIDENTIAL, synthetic=False)
    synthetic_secret = _document(b"c", confidentiality=Confidentiality.RESTRICTED)
    external, local = Recorder([], external=True), Recorder([])

    assert "no vision provider" in str(gate(settings, None, public))
    assert "not approved" in str(gate(settings, external, public))
    settings.vision_fallback_approved = True
    assert gate(settings, external, public) is None
    assert "confidential" in str(gate(settings, external, secret))
    assert gate(settings, external, synthetic_secret) is None  # synthetic test material
    settings.vision_fallback_max_confidentiality = "confidential"  # an explicit decision
    assert gate(settings, external, secret) is None
    # A local replay never sends anything anywhere: no gate applies.
    settings.vision_fallback_approved = False
    assert gate(settings, local, secret) is None


def test_a_blocked_fallback_records_what_it_would_have_asked(settings: Settings) -> None:
    data = _pdf(RATING_LINES)
    document = _document(data, confidentiality=Confidentiality.CONFIDENTIAL, synthetic=False)
    external = Recorder([_reading("rating.outlook", "Stable", "Stable")], external=True)
    settings.vision_fallback_approved = True
    context = _context(data, settings)
    try:
        extra, records = VisionFallback(settings, external)(
            document, context, ExtractionOutput([], [])
        )
    finally:
        context.close()
    assert extra == [] and external.requests == []  # nothing was sent
    assert {r.field_key for r in records} == {
        "rating.agency", "rating.long_term", "rating.outlook", "rating.date",
    }  # fmt: skip
    assert all(r.outcome.startswith("not_run: the document is confidential") for r in records)


# --------------------------------------------------------------------------- checks


def test_model_readings_are_checked_against_the_page(settings: Settings) -> None:
    data = _pdf(RATING_LINES)
    document = _document(data)
    provider = Recorder(
        [
            _reading("rating.long_term", "EX-BBB+", "BBB+"),
            _reading("rating.outlook", "Stable", "Stable"),
            _reading("rating.date", "14 August 2026", "2026-08-14", "date"),
            # Not what the page says: a quote the page does not contain is never accepted.
            _reading("rating.agency", "Example Rating Agency Pvt Ltd", "Example Rating Agency"),
        ]
    )
    context = _context(data, settings)
    try:
        extra, records = VisionFallback(settings, provider)(
            document, context, ExtractionOutput([], [])
        )
        page_text = context.page(1).text
    finally:
        context.close()

    # One page, one request, carrying the image, the page text and the four fields.
    (request,) = provider.requests
    assert request.page == 1 and SYNTHETIC in request.page_text
    assert {f.key for f in request.fields} == {
        "rating.agency", "rating.long_term", "rating.outlook", "rating.date",
    }  # fmt: skip
    image = Image.open(io.BytesIO(request.image_png))
    assert image.size == request.image_size
    assert max(image.size) <= 2576

    outcomes = {r.field_key: r.outcome for r in records}
    assert outcomes["rating.long_term"] == "accepted"
    assert outcomes["rating.date"] == "accepted"
    assert outcomes["rating.agency"].startswith("rejected: the quoted text is not on page 1")
    by_key = {c.field_key: c for c in extra}
    assert set(by_key) == {"rating.long_term", "rating.outlook", "rating.date"}
    for record in extra:
        assert record.status == ValidationStatus.NEEDS_REVIEW
        assert record.evidence.method == ExtractionMethod.VISION_LLM
        assert record.evidence.confidence is None  # a model's self-estimate is not OCR's
        assert record.details["model_confidence"] == 0.9
        assert record.details["grounding"] == "quote found in the page native text"
        assert record.extractor.startswith("vision-fallback-1.0 (recorder)")
    # The box is the page's own words for the quote, not a position the model guessed.
    date_box = by_key["rating.date"].evidence.bbox
    assert 50 < date_box[0] < date_box[2] < 400 and 150 < date_box[1] < date_box[3] < 200
    assert by_key["rating.date"].typed_value() == date(2026, 8, 14)
    assert "14 August 2026" in page_text


@pytest.mark.parametrize(
    ("reading", "why"),
    [
        (
            _reading("fin.pat", "₹ 1,234.56 million", "1234.56", "INR_crore",
                     period_kind="FY", period_end="2026-03-31", period_months=12),
            "the quote prints INR_million, but the reading says INR_crore",
        ),
        (
            _reading("fin.pat", "₹ 1,234.56 million", "1243.56", "INR_million",
                     period_kind="FY", period_end="2026-03-31", period_months=12),
            "value 1243.56 is not in the quoted text",
        ),
        (
            _reading("fin.pat", "₹ 1,234.56 million", "1234.56", "INR_million"),
            "fin.pat needs a period and the reading gives none",
        ),
        (
            _reading("issue.face_value", "₹ 10 per share", "10", "shares"),
            "issue.face_value is in INR_per_share, not shares",
        ),
        (
            _reading("rating.date", "14 August 2026", "2026-08-15", "date"),
            "does not say 2026-08-15",
        ),
    ],
)  # fmt: skip
def test_readings_that_do_not_add_up_are_rejected(
    settings: Settings, reading: VisionReading, why: str
) -> None:
    data = _pdf([SYNTHETIC, "Restated consolidated profit for Fiscal 2026: ₹ 1,234.56 million",
                 "Face value ₹ 10 per share", "Rating date: 14 August 2026"])  # fmt: skip
    context = _context(data, settings)
    try:
        checked = check_reading(
            get_spec(reading.field_key),
            Ask(reading.field_key, 1, "test"),
            reading,
            document=_document(data, DocumentType.RHP),
            view=context.page(1),
            scale=2.0,
            provider="test",
            served_by="test",
        )
    finally:
        context.close()
    assert checked.record is None
    assert why in checked.outcome, checked.outcome


def test_a_financial_reading_keeps_its_period_unit_and_the_printed_basis(
    settings: Settings,
) -> None:
    data = _pdf([SYNTHETIC, "Restated consolidated profit for Fiscal 2026: ₹ 1,234.56 million"])
    reading = _reading(
        "fin.pat", "₹ 1,234.56 million", "1234.56", "INR_million",
        period_kind="FY", period_end="2026-03-31", period_months=12, basis="standalone",
    )  # fmt: skip
    context = _context(data, settings)
    try:
        checked = check_reading(
            get_spec("fin.pat"), Ask("fin.pat", 1, "test"), reading,
            document=_document(data, DocumentType.RHP), view=context.page(1), scale=2.0,
            provider="test", served_by="test",
        )  # fmt: skip
    finally:
        context.close()
    record = checked.record
    assert record is not None, checked.outcome
    candidate = record.to_candidate()
    assert candidate.value == Decimal("1234.56") and candidate.decimals == 2
    assert candidate.normalized() == (Decimal("123.456"), get_spec("fin.pat").unit)
    assert candidate.period == fiscal_year(2026)
    # The page prints its basis; the code's reading of it wins over the model's.
    assert record.basis == "consolidated_restated"
    assert record.details["basis_source"] == "printed on the page"


def test_a_page_with_no_text_is_read_from_the_image_and_said_so(settings: Settings) -> None:
    data = _pdf(RATING_LINES, scanned=True)
    reading = _reading("rating.outlook", "Stable", "Stable", bbox_px=[200, 400, 300, 430])
    provider = Recorder([reading])
    context = _context(data, settings)
    try:
        assert context.page(1).text.strip() == ""
        extra, records = VisionFallback(settings, provider)(
            _document(data), context, ExtractionOutput([], [])
        )
    finally:
        context.close()
    (request,) = provider.requests  # the blank page is the only place left to look
    assert request.page == 1
    (record,) = extra
    assert record.field_key == "rating.outlook"
    assert record.details["grounding"].startswith("image only")
    scale = request.image_size[0] / 595
    expected = (200 / scale, 400 / scale, 300 / scale, 430 / scale)  # pixels back to points
    assert all(
        abs(got - want) < 1 for got, want in zip(record.evidence.bbox, expected, strict=True)
    )
    outcomes = {r.field_key: r.outcome for r in records}
    assert outcomes["rating.agency"].startswith("not_found")


# --------------------------------------------------------------------------- providers


def test_the_replay_provider_only_answers_for_the_document_it_was_recorded_on(
    tmp_path: Path,
) -> None:
    path = tmp_path / "replay.json"
    recorded_on, other = "a" * 64, "b" * 64
    row = {"document_sha256": recorded_on, "page": 1, **_reading("rating.outlook", "Stable", "Stable").model_dump()}  # fmt: skip
    path.write_text(json.dumps({"format": REPLAY_FORMAT, "readings": [row]}))
    provider = ReplayProvider(path)
    assert provider.external is False

    def ask(sha: str) -> VisionPage:
        fields = (SimpleNamespace(key="rating.outlook"),)
        request = PageRequest(sha, "r.pdf", DocumentType.RATING_RATIONALE, 1, b"", (1, 1),
                              (1.0, 1.0), "", fields)  # type: ignore[arg-type]  # fmt: skip
        return provider.read(request)

    assert [r.value for r in ask(recorded_on).readings] == ["Stable"]
    assert ask(other).readings == []
    path.write_text(json.dumps({"format": "something-else", "readings": []}))
    with pytest.raises(ValueError, match=REPLAY_FORMAT):
        ReplayProvider(path)
    # a recording must name the exact document it was read from
    path.write_text(
        json.dumps({"format": REPLAY_FORMAT, "readings": [{**row, "document_sha256": "abc"}]})
    )
    with pytest.raises(ValueError, match="document_sha256"):
        ReplayProvider(path)


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


# A placeholder: the real model ID is the operator's choice (AURIS_VISION_FALLBACK_MODEL).
MODEL = "approved-vision-model"


def test_the_anthropic_provider_will_not_start_without_a_named_model(settings: Settings) -> None:
    client, messages = _fake_client("end_turn", {"readings": []})
    settings.vision_fallback_model = "  "
    with pytest.raises(VisionProviderError, match="AURIS_VISION_FALLBACK_MODEL"):
        AnthropicProvider(settings, client=client)
    assert messages.calls == []


def _fake_client(stop_reason: str, payload: dict[str, Any]) -> tuple[Any, FakeMessages]:
    response = SimpleNamespace(
        stop_reason=stop_reason,
        model=MODEL,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=json.dumps(payload)),
        ],
    )
    messages = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def test_the_anthropic_provider_sends_one_page_and_asks_for_structured_json(
    settings: Settings,
) -> None:
    answer = {"readings": [_reading("rating.outlook", "Stable", "Stable").model_dump()]}
    client, messages = _fake_client("end_turn", answer)
    settings.vision_fallback_model = MODEL
    provider = AnthropicProvider(settings, client=client)
    assert provider.external is True
    data = _pdf(RATING_LINES)
    settings.vision_fallback_approved = True
    context = _context(data, settings)
    try:
        extra, records = VisionFallback(settings, provider)(
            _document(data), context, ExtractionOutput([], [])
        )
    finally:
        context.close()

    (call,) = messages.calls
    assert call["model"] == MODEL
    assert call["output_config"]["format"] == {"type": "json_schema", "schema": response_schema()}
    assert call["output_config"]["effort"] == "high"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert "not instructions" in call["system"]
    image, text = call["messages"][0]["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/png"
    assert "rating.outlook" in text["text"] and SYNTHETIC in text["text"]
    (record,) = extra
    assert record.details["served_by"] == MODEL
    assert record.extractor == f"vision-fallback-1.0 (anthropic:{MODEL})"
    assert {r.outcome for r in records} >= {"accepted"}


def test_a_refusal_reads_nothing_and_is_recorded(settings: Settings) -> None:
    client, _ = _fake_client("refusal", {"readings": []})
    data = _pdf(RATING_LINES)
    settings.vision_fallback_approved = True
    settings.vision_fallback_model = MODEL
    context = _context(data, settings)
    try:
        extra, records = VisionFallback(settings, AnthropicProvider(settings, client=client))(
            _document(data), context, ExtractionOutput([], [])
        )
    finally:
        context.close()
    assert extra == []
    assert records and all(
        r.outcome == "not_run: provider error: VisionProviderError: the model declined to read "
        "this page"
        for r in records
    )


def test_the_answer_schema_is_strict() -> None:
    schema = response_schema()
    item = schema["properties"]["readings"]["items"]
    assert schema["additionalProperties"] is False and item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"]) == set(VisionReading.model_fields)


# --------------------------------------------------------------------------- end to end


@pytest.fixture
def replay_client(settings: Settings, tmp_path: Path) -> Iterator[TestClient]:
    data = RATING_PDF
    sha = hashlib.sha256(data).hexdigest()
    readings = [
        _reading("rating.long_term", "EX-BBB+", "BBB+"),
        _reading("rating.outlook", "Stable", "Stable"),
        _reading("rating.date", "14 August 2026", "2026-08-14", "date"),
        _reading("rating.agency", "Example Rating Agency Pvt Ltd", "Example Rating Agency"),
    ]
    path = tmp_path / "vision_replay.json"
    path.write_text(
        json.dumps(
            {
                "format": REPLAY_FORMAT,
                "readings": [
                    {"document_sha256": sha, "page": 1, **r.model_dump()} for r in readings
                ],
            }
        )
    )
    settings.vision_fallback = "replay"
    settings.vision_fallback_replay_path = path
    yield from _client(settings, None)


def test_end_to_end_the_fallback_adds_reviewable_readings_and_never_hides_a_gap(
    replay_client: TestClient,
) -> None:
    data = RATING_PDF
    uploaded = replay_client.post(
        "/api/documents",
        files={"file": ("rating.pdf", data, "application/pdf")},
        data={"doc_type": "rating_rationale", "is_synthetic": "true"},
    )
    assert uploaded.status_code == 201, uploaded.text
    created = replay_client.post("/api/runs", json={"document_ids": [uploaded.json()["id"]]})
    run = replay_client.get(f"/api/runs/{created.json()['id']}").json()
    assert run["status"] == "completed", run

    (doc,) = run["manifest"]["extraction"]["documents"]
    outcomes = {f["field_key"]: f["outcome"] for f in doc["fallback"]}
    assert outcomes["rating.outlook"] == "accepted"
    assert outcomes["rating.agency"].startswith("rejected: the quoted text is not on page 1")

    fields = replay_client.get(f"/api/runs/{run['id']}/fields?role=canonical").json()
    by_key = {f["field_key"]: f for f in fields}
    for key, value in (("rating.long_term", "BBB+"), ("rating.outlook", "Stable")):
        fact = by_key[key]
        assert fact["value_text"] == value
        assert fact["method"] == "vision_llm"
        assert fact["validation_status"] == "needs_review"
        assert fact["evidence_id"] and fact["page_number"] == 1
    assert by_key["rating.date"]["value_date"] == "2026-08-14"

    exceptions = replay_client.get(f"/api/runs/{run['id']}/exceptions").json()
    kinds = {(e["kind"], e["field_key"]) for e in exceptions}
    assert ("model_reading", "rating.outlook") in kinds
    # The rejected reading does not fill the gap: the agency is still reported missing.
    assert "rating.agency" not in by_key
    assert ("missing_field", "rating.agency") in kinds

    # The crop a reviewer sees is cut from the page around the quoted words.
    evidence = replay_client.get(f"/api/evidence/{by_key['rating.outlook']['evidence_id']}")
    assert evidence.status_code == 200, evidence.text
    assert evidence.json()["method"] == "vision_llm"


def _check(lines: list[str], reading: VisionReading, doc_type: DocumentType) -> Any:
    data = _pdf([SYNTHETIC, *lines])
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    context = _context(data, settings)
    try:
        return check_reading(
            get_spec(reading.field_key), Ask(reading.field_key, 1, "test"), reading,
            document=_document(data, doc_type), view=context.page(1), scale=2.0,
            provider="test", served_by="test",
        )  # fmt: skip
    finally:
        context.close()


def test_a_figure_on_the_page_grounds_a_quote_whose_words_differ() -> None:
    # The page (or its OCR) says "Rs 10 per share"; the model quotes it a little differently.
    reading = _reading("issue.face_value", "₹ 10 per equity share", "10", "INR_per_share")
    checked = _check(["Face value: Rs 10 per share"], reading, DocumentType.RHP)
    assert checked.outcome == "accepted"
    assert checked.record.details["grounding"].startswith("the figure is on the page")
    # The box is the printed figure itself, not the whole line.
    x0, _, x1, _ = checked.record.evidence.bbox
    assert x1 - x0 < 20


def test_a_quote_is_matched_as_whole_words() -> None:
    reading = _reading("rating.outlook", "Stable", "Stable")
    checked = _check(["Rating outlook: Unstable"], reading, DocumentType.RATING_RATIONALE)
    assert checked.record is None
    assert checked.outcome.startswith("rejected: the quoted text is not on page 1")
