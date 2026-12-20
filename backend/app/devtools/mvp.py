"""Run only the committed synthetic packet through a disposable local API.

From backend/: python -m app.devtools.mvp
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import subprocess
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import Settings
from app.devtools.packet import DOCUMENTS
from app.exports import templates as tpl
from app.extraction.evaluate import score
from app.main import create_fixture_app as create_app

PACKET = Path(__file__).resolve().parents[3] / "fixtures/synthetic/packet"
REPORTS = ("ipo-working.xlsx", "ic-note.docx", "exceptions-compliance.xlsx")
MEMBERS = {*REPORTS, "lineage.json", "review-events.json"}
# Each synthetic check supplies its expected value, display name and unit together.
# These answers are never passed to extraction or calculations.
_CHECKS = {
    # Period-dependent metrics use the default rule: latest full year (FY2026), prior FY2025.
    "financial.revenue_growth": ("-4.76", "Revenue growth", "%"),  # (10 - 10.5) / 10.5
    "financial.pat_growth": ("-16.67", "Profit after tax growth", "%"),  # (2.5 - 3) / 3
    "financial.pat_margin_total_income": ("24.51", "PAT margin on total income", "%"),  # 2.5 / 10.2
    # Net worth utilisation is 3.5%. Rupee headroom scales the gap by 500.25 / 3.5.
    "exposure.headroom_internal_pct": ("8.50", "Internal headroom", "percentage points"),
    "exposure.headroom_regulatory_pct": ("36.50", "Regulatory headroom", "percentage points"),
    "exposure.headroom_internal_crore": ("1214.89", "Internal headroom", "₹ crore"),
    "exposure.headroom_regulatory_crore": ("5216.89", "Regulatory headroom", "₹ crore"),
    "financial.roe_average_equity": ("13.55", "Return on average equity", "%"),
    "financial.debt_to_equity": ("0.17", "Debt to equity", "×"),  # (2.1 + 1.2) / 19.7
    "capital.post_issue_shares": ("5000000", "Post-issue shares", "shares"),
    "valuation.post_issue_market_cap_floor": ("50.00", "Market cap at floor", "₹ crore"),
    "valuation.post_issue_market_cap_cap": ("52.50", "Market cap at cap", "₹ crore"),
    "valuation.pe_floor_diluted": ("20.00", "Diluted P/E at floor", "×"),
    "valuation.pe_cap_diluted": ("21.00", "Diluted P/E at cap", "×"),
    "anchor.largest_allocation_pct": ("50.00", "Largest anchor investor", "%"),
    "anchor.allocation_crore": ("3.15", "Anchor allocation", "₹ crore"),
}
EXPECTED = {key: value for key, (value, _, _) in _CHECKS.items()}


def _require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def verify_package(
    data: bytes, run_id: str, sources: dict[str, str]
) -> tuple[dict[str, bytes], list[dict[str, Any]]]:
    """Read a fixed allowlist without extracting paths from the ZIP."""
    with ZipFile(io.BytesIO(data)) as archive:
        _require(
            sorted(archive.namelist()) == sorted(MEMBERS | {"manifest.json"}),
            "Unexpected archive members",
        )
        manifest = json.loads(archive.read("manifest.json"))
        _require(
            manifest["run_id"] == run_id and manifest["run_status"] == "completed",
            "Wrong or incomplete run",
        )
        _require(manifest["draft"] is True and manifest["synthetic"] is True, "Unsafe labels")
        docs = manifest["documents"]
        _require(
            len(docs) == len(sources)
            and all(d["is_synthetic"] for d in docs)
            and {d["filename"]: d["sha256"] for d in docs} == sources,
            "Source mismatch",
        )
        _require(set(manifest["outputs"]) == MEMBERS, "Incomplete manifest")
        files = {name: archive.read(name) for name in MEMBERS}
        for name, content in files.items():
            entry = manifest["outputs"][name]
            _require(
                len(content) == entry["size_bytes"]
                and hashlib.sha256(content).hexdigest() == entry["sha256"],
                f"Checksum or size mismatch for {name}",
            )
        return files, docs


def _evidence(
    client: TestClient, field: dict[str, Any], doc: str, target: Path, name: str
) -> dict[str, Any]:
    eid = field["evidence_id"]
    evidence = client.get(f"/api/evidence/{eid}").raise_for_status().json()
    x0, y0, x1, y1 = evidence["bbox"]
    _require(
        evidence["document_id"] == field["document_id"]
        and evidence["page_number"] == field["page_number"]
        and x1 > x0
        and y1 > y0
        and bool(evidence["text"].strip()),
        f"Bad evidence for {field['field_key']}",
    )
    crop = None
    if doc.endswith(".pdf"):
        image = client.get(f"/api/evidence/{eid}/crop").raise_for_status().content
        _require(image.startswith(b"\x89PNG\r\n\x1a\n"), "Missing PNG crop")
        crop = f"evidence/{name}.png"
        (target / crop).write_bytes(image)
    return {
        "document": doc,
        "page": evidence["page_number"],
        "evidence_id": eid,
        "method": evidence["method"],
        "evidence_confidence": evidence.get("confidence"),
        "crop": crop,
        "excerpt": evidence["text"],
    }


def _citations(
    client: TestClient, canonical: list[dict[str, Any]], documents: dict[str, str], target: Path
) -> dict[str, Any]:
    gold = json.loads((PACKET / "labels/gold_packet.json").read_bytes())
    report = score(gold, canonical)
    by_id = {field["id"]: field for field in canonical}
    rows: list[dict[str, Any]] = []
    for expected, result in zip(gold["facts"], report.results, strict=True):
        field = by_id.get(result.field_id)
        _require(field is not None and result.outcome == "correct", f"Mismatch: {result.field}")
        assert field is not None
        doc = documents[field["document_id"]]
        selected = doc == expected["document"] and result.page_ok is True
        cited = field
        if not selected:
            # Never equate page 1 of one document with page 1 of another.
            detail = client.get(f"/api/fields/{field['id']}").raise_for_status().json()
            supporting = [
                candidate
                for candidate in detail["supporting"]
                if documents[candidate["document_id"]] == expected["document"]
                and candidate["page_number"] == expected["page"]
                and score({"facts": [expected]}, [candidate]).counts()["correct"] == 1
            ]
            _require(bool(supporting), f"No matching source for {result.field}")
            cited = supporting[0]
        rows.append(
            {
                "field": result.field,
                "entity": result.entity,
                "period": result.period,
                "expected": result.expected,
                "actual": result.actual,
                "unit": field.get("normalized_unit"),
                "validation_status": field["validation_status"],
                "confidence": field.get("confidence"),
                "mandatory": result.mandatory,
                "selected_document": doc,
                "selected_page": result.page_actual,
                "source": "selected" if selected else "supporting",
                **_evidence(client, cited, expected["document"], target, f"{len(rows) + 1:03}"),
            }
        )
    return {
        "facts": report.counts(),
        "mandatory_subset": report.counts(mandatory_only=True),
        "exact_selected_sources": sum(row["source"] == "selected" for row in rows),
        "supporting_sources": sum(row["source"] == "supporting" for row in rows),
        "pdf_crops": sum(bool(row["crop"]) for row in rows),
        "citations": rows,
    }


def verify_excel(workbook: Path) -> dict[str, str]:
    """Check actual formula caches after a separate spreadsheet recalculation."""
    values = load_workbook(workbook, data_only=True)
    sheet = values["Financials"]
    formulas = load_workbook(workbook)["Financials"]
    results = {}
    for index, (key, recorded, actual, difference, *_) in enumerate(sheet.values, 1):
        if key in EXPECTED and isinstance(recorded, (float, int)):
            _require(
                formulas[f"C{index}"].data_type == formulas[f"D{index}"].data_type == "f"
                and isinstance(actual, (float, int))
                and difference == 0
                and Decimal(str(actual)) == Decimal(EXPECTED[key])
                and Decimal(str(recorded)) == Decimal(EXPECTED[key]),
                f"Missing or incorrect spreadsheet check for {key}",
            )
            _require(key not in results, f"Duplicate comparison for {key}")
            results[key] = str(actual)
    _require(results.keys() == EXPECTED.keys(), "Missing spreadsheet comparisons")
    summary = {r[0]: r[1] for r in values[tpl.SUMMARY_SHEET].values}
    for band, side in (("Upper", "cap"), ("Lower", "floor")):
        _require(
            summary[f"P/E at {band} Band"] == Decimal(EXPECTED[f"valuation.pe_{side}_diluted"]),
            f"Incorrect spreadsheet check for {band} P/E",
        )
    rows = list(values[tpl.WORKING_SHEET].values)
    for label in ("Appln for (In Crs)", "Time to Listing (days)", "Cost of Funds (In Crs)"):
        _require(
            any(row[0] == label and row[1] is None for row in rows),
            f"Missing reviewer assumptions must leave {label} blank",
        )
    for times in tpl.SCENARIO_TIMES:
        _require(
            any(row[0] == times and all(v is None for v in row[1:7]) for row in rows),
            f"Scenario {times} must stay blank until reviewer assumptions are present",
        )
    return results


def _recalculate(target: Path) -> dict[str, str]:
    """Recalculate a separate copy. Preserve the original bytes in the draft manifest."""
    output = target.resolve() / "recalculated"
    output.mkdir()
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--mount",
            f"type=bind,source={target.resolve()},target=/in,readonly",
            "--mount",
            f"type=bind,source={output},target=/out",
            "auris-calc-check:local",
            "--convert-to",
            "xlsx",
            "--outdir",
            "/out",
            "/in/ipo-working.xlsx",
        ],
        timeout=120,
        check=True,
    )
    return verify_excel(output / "ipo-working.xlsx")


def _run(client: TestClient, out: Path, *, recalculate: bool = False) -> Path:
    ids: dict[str, str] = {}
    sources: dict[str, str] = {}
    for doc in DOCUMENTS:
        data = (PACKET / "documents" / doc.filename).read_bytes()
        _require(data == doc.build(), f"Not the synthetic fixture: {doc.filename}")
        response = client.post(
            "/api/documents",
            files={"file": (doc.filename, data, doc.content_type)},
            data={"doc_type": doc.doc_type, "is_synthetic": "true"},
        )
        ids[response.raise_for_status().json()["id"]] = doc.filename
        sources[doc.filename] = hashlib.sha256(data).hexdigest()
    run_id = (
        client.post("/api/runs", json={"document_ids": list(ids)}).raise_for_status().json()["id"]
    )
    return verify_run(client, out, run_id, ids, sources, recalculate=recalculate)


def verify_run(
    client: TestClient,
    out: Path,
    run_id: str,
    ids: dict[str, str],
    sources: dict[str, str],
    *,
    recalculate: bool = False,
) -> Path:
    """Exercise the same calculation, evidence and export routes as a reviewer."""
    root = f"/api/runs/{run_id}"
    run = client.get(root).raise_for_status().json()
    _require(run["status"] == "completed", "Run did not complete")
    metrics = client.post(root + "/calculations").raise_for_status().json()
    active = {m["metric_key"]: m["exact_value"] for m in metrics if m["status"] == "computed"}
    _require(active == EXPECTED, f"Review packet calculations: {active}")
    archive = client.get(root + "/exports/audit.zip").raise_for_status().content
    files, documents = verify_package(archive, run_id, sources)
    lineage = json.loads(files["lineage.json"])
    _require(
        lineage["run_id"] == run_id
        and {m["id"] for m in lineage["metrics"]} == {m["id"] for m in metrics},
        "Metric history differs from API",
    )
    # The workflow evaluates every rule conservatively: no rule definition is confirmed, so
    # every recorded outcome must be manual review (never a pass), and nobody has reviewed yet.
    _require(
        sorted(t["rule_id"] for t in lineage["policy_tests"]) == [f"R0{i}" for i in range(1, 8)]
        and all(t["outcome"] == "manual_review" for t in lineage["policy_tests"])
        and not json.loads(files["review-events.json"]),
        "Review demo assumptions about policy and review events",
    )
    canonical = [f for f in lineage["fields"] if f["role"] == "canonical"]
    snapshots = {}
    for document in documents:
        if document["doc_type"] == "market_snapshot":
            timestamps = [
                f["value_text"]
                for f in canonical
                if f["document_id"] == document["id"]
                and f["field_key"] == "snapshot.retrieved_at"
                and f["validation_status"] == "valid"
                and f.get("value_text")
            ]
            snapshots[document["filename"]] = timestamps[0] if len(timestamps) == 1 else None
    target = out / run_id
    (target / "evidence").mkdir(parents=True)
    summary = _citations(client, canonical, ids, target)
    fields = {f["id"]: f for f in canonical}
    inputs: dict[str, dict[str, Any]] = {}
    links: dict[str, list[str]] = {}
    for metric in metrics:
        if metric["status"] != "computed":
            continue
        key = metric["metric_key"]
        _require(bool(metric["inputs"]) and metric["freshness_status"] == "fresh", key)
        links[key] = []
        for item in metric["inputs"]:
            fid = item["field_id"]
            field = fields[fid]
            _require(
                bool(item["evidence_id"])
                and item["evidence_id"] == field["evidence_id"]
                and item["field_key"] == field["field_key"]
                and field["validation_status"] == "valid",
                f"Broken calculation input for {key}",
            )
            links[key].append(fid)
            if fid not in inputs:
                doc = ids[field["document_id"]]
                inputs[fid] = {
                    "field": item["field_key"],
                    "entity": item["entity"],
                    "period": field["period"],
                    "value": item["normalized_value"],
                    "unit": item["normalized_unit"],
                    **_evidence(client, field, doc, target, f"input-{len(inputs) + 1:02}"),
                }
    summary.update(
        {
            "run_id": run_id,
            "draft": True,
            "synthetic": True,
            "source_count": len(sources),
            "verified_outputs": sorted(files),
            "canonical": len(canonical),
            "computed": active,
            "metric_labels": {key: _CHECKS[key][1:] for key in active},
            "metric_inputs": links,
            "input_sources": inputs,
            "market_retrieval_times": snapshots,
            "blocked": {
                m["metric_key"]: m["blocked_reason"] for m in metrics if m["status"] == "blocked"
            },
            "blocking_details": {
                m["metric_key"]: list(
                    dict.fromkeys(
                        issue["detail"] for issue in m["validation_issues"] if issue.get("detail")
                    )
                )
                for m in metrics
                if m["status"] == "blocked"
            },
            "exception_kinds": sorted(e["kind"] for e in lineage["exceptions"]),
            "informational": sorted(
                e["kind"] for e in lineage["exceptions"] if e["severity"] == "informational"
            ),
            "policy_evaluations": len(lineage["policy_tests"]),
            "approved": False,
        }
    )
    for name in REPORTS:
        (target / name).write_bytes(files[name])
    (target / "audit.zip").write_bytes(archive)
    summary["spreadsheet_checks"] = _recalculate(target) if recalculate else None
    (target / "scorecard.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    template = Path(__file__).with_name("scorecard.html").read_text(encoding="utf-8")
    payload = json.dumps(summary).replace("<", r"\u003c")
    (target / "index.html").write_text(template.replace("<!--DATA-->", payload), encoding="utf-8")
    names = [*REPORTS, "audit.zip", "scorecard.json", "index.html"]
    names.extend(row["crop"] for row in summary["citations"] if row["crop"])
    names.extend(row["crop"] for row in inputs.values() if row["crop"])
    if recalculate:
        names.append("recalculated/ipo-working.xlsx")
    with ZipFile(out / f"AURIS-UC2-SYNTHETIC-{run_id}.zip", "x", ZIP_DEFLATED) as bundle:
        for name in names:
            bundle.write(target / name, name)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recalculate", action="store_true", help="Verify using LibreOffice Docker"
    )
    parser.add_argument(
        "--web-demo", action="store_true", help="Refresh the public read-only synthetic workbench"
    )
    args = parser.parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    with TemporaryDirectory(prefix="auris-uc2-") as tmp:
        settings = Settings(
            env="test",
            database_url=f"sqlite:///{Path(tmp) / 'demo.db'}",
            storage_backend="local",
            local_storage_dir=Path(tmp) / "storage",
            vision_fallback="none",
            vision_fallback_approved=False,
            ocr_engine="rapidocr",
            ocr_dpi=200,
            appraisal_as_of=None,
            # A draft rehearsal: run straight through instead of pausing at the review gate.
            review_interrupts=False,
            _env_file=None,
        )
        with TestClient(create_app(settings)) as client:
            path = _run(client, Path("var/demo"), recalculate=args.recalculate)
            if args.web_demo:
                from app.devtools.web_demo import snapshot

                snapshot(client, path, PACKET.parents[2] / "frontend")
    print(f"SYNTHETIC DRAFT · {path.resolve() / 'index.html'}")
    print(path.resolve().parent / f"AURIS-UC2-SYNTHETIC-{path.name}.zip")


if __name__ == "__main__":
    main()
