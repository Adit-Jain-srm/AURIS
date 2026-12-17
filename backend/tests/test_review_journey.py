"""One synthetic run from an actual price conflict through checked downloads."""

import hashlib
import io
import json
from decimal import Decimal
from zipfile import ZipFile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import Settings
from app.devtools import packet
from app.ingestion.ocr import load_ocr_engine
from tests.conftest import make_client
from tests.test_packet_e2e import _upload


def _downloads(client: TestClient, root: str, corrected_id: str) -> None:
    for name in (
        "ipo-working.xlsx",
        "exceptions-compliance.xlsx",
        "ic-note.docx",
        "audit.zip",
        "release.zip",
    ):
        response = client.get(f"{root}/exports/{name}")
        assert response.status_code == 200, response.text[:100] if not response.is_success else ""
        data = io.BytesIO(response.content)
        if name.endswith(".xlsx"):
            sheet = load_workbook(data)["Financials" if name.startswith("ipo") else "Calculations"]
            assert any("52.50 INR_crore" in row for row in sheet.values)
        elif name.endswith(".docx"):
            assert any("52.50 INR_crore" in p.text for p in Document(data).paragraphs)
        else:
            with ZipFile(data) as bundle:
                manifest = json.loads(bundle.read("manifest.json"))
                assert manifest["synthetic"] and manifest["released"] == (name == "release.zip")
                for path, entry in manifest["outputs"].items():
                    assert hashlib.sha256(bundle.read(path)).hexdigest() == entry["sha256"]
                history = json.loads(bundle.read("review-events.json"))
                assert any(
                    e["action"] == "correct" and e["after"]["field_id"] == corrected_id
                    for e in history
                )
                if name == "release.zip":
                    release = json.loads(bundle.read("release.json"))
                    assert (
                        release["submitted_by"] == "maker" and release["approved_by"] == "checker"
                    )


def test_correct_restart_recalculate_and_release_one_synthetic_packet(settings: Settings) -> None:
    engine = load_ocr_engine("rapidocr")
    if engine is None:
        pytest.skip("requires the ocr-lite extra")
    settings.review_interrupts = True
    settings.ocr_dpi = 200
    settings.authorized_approvers = ["checker"]
    first = make_client(settings, engine)
    client = next(first)
    try:
        ids = []
        for doc in packet.DOCUMENTS:
            data = doc.build()
            if doc.doc_type == "market_snapshot":
                data = packet._text_document(
                    [line.replace("Rs. 105 per", "Rs. 106 per") for line in packet.NSE_LINES], "NSE"
                )
            ids.append(_upload(client, doc.filename, data, doc.content_type, doc.doc_type))
        run = client.post("/api/runs", json={"document_ids": ids}).raise_for_status().json()
        root = f"/api/runs/{run['id']}"
        queue = client.get(root + "/review/queue").raise_for_status().json()
        assert queue["run_status"] == "interrupted"
        item = next(
            i
            for i in queue["items"]
            if i["exception"]["field_key"] == "issue.price_band_high"
            and i["gate"] == "material_conflict"
        )
        exc = item["exception"]["id"]
        comparison = client.get(f"{root}/review/exceptions/{exc}").raise_for_status().json()
        source = next(c for c in comparison["candidates"] if Decimal(c["value_decimal"]) == 105)
        current = comparison["current"][0]
        assert Decimal(current["value_decimal"]) == 106
        assert item["current_field_id"] == current["id"]
        decision = (
            client.post(
                root + "/review/facts",
                json={
                    "actor": "maker",
                    "rationale": "Checked the scanned synthetic price-band notice",
                    "action": "correct",
                    "field_id": current["id"],
                    "candidate_id": source["id"],
                    "exception_id": exc,
                },
            )
            .raise_for_status()
            .json()
        )
        assert decision["exception"]["status"] == "resolved"
        assert decision["field"]["supersedes_id"] == current["id"]
        effects = decision["propagation"]["effects"]
        assert "valuation.post_issue_market_cap_cap" in effects["metrics"]["changed"]
        assert {"R02", "R06"} <= set(effects["policies"]["changed"])
        assert client.get(root + "/exports/release.zip").status_code == 409
    finally:
        first.close()

    second = make_client(settings, engine)
    client = next(second)
    try:
        assert client.get(root + "/checkpoint").json()["next"] == ["await_review"]
        maker = {"actor": "maker", "rationale": "Reviewed the synthetic scenario"}
        # The original discrepancy also flagged two published totals. Require separate
        # reviewer confirmations with their own sources after the price correction.
        queue = client.get(root + "/review/queue?status=open").raise_for_status().json()
        checks = [i for i in queue["items"] if i["gate"] == "material_conflict"]
        assert {i["exception"]["field_key"] for i in checks} == {
            "issue.offer_size_cap",
            "issue.post_offer_market_cap_cap",
        }
        for check in checks:
            confirmation = (
                client.post(
                    root + "/review/facts",
                    json={
                        "actor": "maker",
                        "rationale": "Checked the published amount using the corrected cap price",
                        "action": "confirm",
                        "field_id": check["current_field_id"],
                        "exception_id": check["exception"]["id"],
                    },
                )
                .raise_for_status()
                .json()
            )
            assert confirmation["verification"]["status"] == "valid", confirmation["verification"]
        for i in range(1, 8):
            client.post(
                f"{root}/review/policies/R0{i}", json={**maker, "outcome": "conditional"}
            ).raise_for_status()
        client.post(
            root + "/resume", json={"actor": "maker", "note": "Review complete"}
        ).raise_for_status()
        status = client.get(root + "/signoff").raise_for_status().json()
        assert status["can_submit"], (
            status["submit_blockers"],
            client.get(root + "/review/queue?status=open").json()["gates"],
        )
        metrics = client.get(root + "/metrics").raise_for_status().json()
        cap = next(
            m
            for m in metrics
            if m["metric_key"] == "valuation.post_issue_market_cap_cap"
            and m["freshness_status"] == "fresh"
        )
        assert cap["exact_value"] == "52.50"
        assert any(i["field_id"] == decision["field"]["id"] for i in cap["inputs"])
        client.post(root + "/signoff/submit", json=maker).raise_for_status()
        assert client.post(root + "/release", json=maker).status_code == 409
        client.post(
            root + "/signoff/approve",
            json={"actor": "checker", "rationale": "Verified corrected evidence"},
        ).raise_for_status()
        client.post(root + "/release", json=maker).raise_for_status()
        _downloads(client, root, decision["field"]["id"])
    finally:
        second.close()
