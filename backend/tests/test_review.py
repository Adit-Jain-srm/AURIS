"""Human review: interrupts, audited corrections, lineage, propagation, maker-checker, release."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from collections.abc import Iterator
from decimal import Decimal
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.models import (
    AppendOnlyViolation,
    ChangePropagation,
    Confidentiality,
    Document,
    DocumentType,
    Evidence,
    ExceptionKind,
    ExtractedField,
    ExtractionMethod,
    FieldRole,
    ReviewException,
    Run,
    RunStatus,
    Severity,
    ValidationStatus,
)
from tests.conftest import FakeOcr, make_client
from tests.test_api import upload

MAKER = "maker@bank"
CHECKER = "checker@bank"


@pytest.fixture
def review_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={"review_interrupts": True, "authorized_approvers": [CHECKER]}
    )


@pytest.fixture
def review_client(review_settings: Settings, fake_ocr: FakeOcr) -> Iterator[TestClient]:
    yield from make_client(review_settings, fake_ocr)


# --------------------------------------------------------------------------- a hand-made run


def _seed_run(client: TestClient, *, status: RunStatus = RunStatus.COMPLETED) -> dict[str, str]:
    """A run with a cited price band and nothing else: fast, and fully controlled."""
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
        document = Document(
            filename="price_band_ad.pdf",
            doc_type=DocumentType.PRICE_BAND_AD,
            classification_method="manual",
            content_type="application/pdf",
            size_bytes=1,
            sha256=sha,
            confidentiality=Confidentiality.PUBLIC,
            is_synthetic=True,
            storage_key="x",
        )
        session.add(document)
        session.flush()
        evidence = Evidence(
            id="ev_" + sha[:32],
            document_id=document.id,
            document_sha256=sha,
            page_number=1,
            bbox=[10.0, 10.0, 90.0, 20.0],
            text="PRICE BAND: ₹ 100 TO ₹ 105 PER EQUITY SHARE",
            method=ExtractionMethod.NATIVE_TEXT,
        )
        session.add(evidence)
        run = Run(
            status=status,
            thread_id=f"run:{uuid.uuid4()}",
            document_ids=[str(document.id)],
        )
        session.add(run)
        session.flush()
        ids: dict[str, str] = {
            "run": str(run.id),
            "evidence": evidence.id,
            "document": str(document.id),
        }
        for key, value in (("issue.price_band_low", "100"), ("issue.price_band_high", "105")):
            row = ExtractedField(
                run_id=run.id,
                document_id=document.id,
                field_key=key,
                role=FieldRole.CANONICAL,
                raw_value=value,
                value_decimal=Decimal(value),
                value_decimal_exact=value,
                original_value=Decimal(value),
                original_value_exact=value,
                original_unit="INR_per_share",
                normalized_unit="INR_per_share",
                evidence_id=evidence.id,
                method=ExtractionMethod.NATIVE_TEXT,
                validation_status=ValidationStatus.VALID,
                page_number=1,
                source_priority=1,
            )
            session.add(row)
            session.flush()
            ids[key] = str(row.id)
        session.commit()
    # Metrics, policy outcomes and report sections, as the workflow would produce them.
    from app.calculations.service import refresh_run_metrics
    from app.review.policy import evaluate_policies
    from app.review.propagation import refresh_sections

    with services.session_factory() as session:
        run_id = uuid.UUID(ids["run"])
        refresh_run_metrics(session, run_id)
        evaluate_policies(session, run_id)
        refresh_sections(session, run_id)
        session.commit()
    return ids


def _decide_all_policies(client: TestClient, run_id: str, *, defer: str | None = None) -> None:
    for rule in ("R01", "R02", "R03", "R04", "R05", "R06", "R07"):
        if rule == defer:
            continue
        outcome = "fail" if rule == "R05" else "pass"
        response = client.post(
            f"/api/runs/{run_id}/review/policies/{rule}",
            json={
                "actor": MAKER,
                "rationale": f"{rule} checked against policy",
                "outcome": outcome,
            },
        )
        assert response.status_code == 200, response.text
    if defer:
        queue = client.get(f"/api/runs/{run_id}/review/queue", params={"status": "open"}).json()
        item = next(
            i for i in queue["items"] if (i["exception"]["details"] or {}).get("rule_id") == defer
        )
        response = client.post(
            f"/api/runs/{run_id}/review/exceptions/{item['exception']['id']}/waive",
            json={"actor": MAKER, "rationale": "stage of application not reached yet"},
        )
        assert response.status_code == 200, response.text


# --------------------------------------------------------------------------- workflow gate


def test_the_workflow_interrupts_for_a_reviewer_and_says_why(
    review_client: TestClient, rhp_pdf: bytes, ad_pdf: bytes
) -> None:
    rhp = upload(review_client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    ad = upload(review_client, "ad.pdf", ad_pdf, doc_type="price_band_ad")
    run = review_client.post("/api/runs", json={"document_ids": [rhp["id"], ad["id"]]}).json()
    assert run["thread_id"] == f"run:{run['id']}"  # checkpoints are keyed by the run

    run = review_client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "interrupted", run
    gate = run["manifest"]["review_gate"]
    categories = {g["category"] for g in gate["gates"]}
    assert "uncertain_policy" in categories  # no rule definition is confirmed yet

    checkpoint = review_client.get(f"/api/runs/{run['id']}/checkpoint").json()
    assert checkpoint["next"] == ["await_review"]
    assert checkpoint["durable"] is True  # SQLite checkpoint file next to the database
    assert checkpoint["interrupts"][0]["gates"] == gate["gates"]

    queue = review_client.get(f"/api/runs/{run['id']}/review/queue").json()
    assert queue["run_status"] == "interrupted"
    assert queue["counts"]["gate"]["uncertain_policy"] == 7
    gated = [i for i in queue["items"] if i["gate"]]
    assert gated and gated == queue["items"][: len(gated)]  # what interrupts comes first

    # Drafts are still available while the run is under review.
    assert review_client.get(f"/api/runs/{run['id']}/exports/ic-note.docx").status_code == 200


def test_gates_cover_missing_evidence_conflicts_stale_data_and_policy(
    review_client: TestClient,
) -> None:
    from app.review.gates import open_gates

    ids = _seed_run(review_client)
    services = review_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        run_id = uuid.UUID(ids["run"])
        for kind, severity in (
            (ExceptionKind.MISSING_FIELD, Severity.BLOCKING),
            (ExceptionKind.SOURCE_CONFLICT, Severity.CRITICAL),
            (ExceptionKind.STALE_DATA, Severity.CRITICAL),
            (ExceptionKind.LOW_CONFIDENCE, Severity.CONDITIONAL),  # can wait for sign-off
        ):
            session.add(
                ReviewException(
                    run_id=run_id,
                    kind=kind,
                    severity=severity,
                    title=kind.value,
                    detail="",
                    evidence_ids=[],
                    candidate_ids=[],
                )
            )
        session.commit()
        categories = [g["category"] for g in open_gates(session, run_id)]
    assert categories[:3] == ["missing_evidence", "material_conflict", "stale_data"]
    assert categories.count("uncertain_policy") == 7
    assert "low_confidence" not in {g["kind"] for g in open_gates(session, run_id)}


# --------------------------------------------------------------------------- corrections


def test_a_correction_keeps_the_original_and_records_who_when_and_why(
    review_client: TestClient,
) -> None:
    ids = _seed_run(review_client)
    run_id = ids["run"]
    no_reason = review_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "",
            "field_id": ids["issue.price_band_high"],
            "value": "104",
        },
    )
    assert no_reason.status_code == 422  # the rationale is mandatory

    response = review_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "the addendum revised the upper band",
            "action": "correct",
            "field_id": ids["issue.price_band_high"],
            "value": "100",
            "evidence_id": ids["evidence"],
        },
    )
    assert response.status_code == 201, response.text
    result = response.json()
    new = result["field"]
    assert new["supersedes_id"] == ids["issue.price_band_high"]
    assert Decimal(new["value_decimal"]) == 100 and new["method"] == "manual"
    assert result["verification"]["status"] == "valid", result["verification"]

    # The original row is untouched and still readable; the current list shows the new one.
    original = review_client.get(f"/api/fields/{ids['issue.price_band_high']}").json()["field"]
    assert Decimal(original["value_decimal"]) == 105 and original["method"] == "native_text"
    current = review_client.get(
        f"/api/runs/{run_id}/fields", params={"key": "issue.price_band_high"}
    ).json()
    assert [f["id"] for f in current] == [new["id"]]
    everything = review_client.get(
        f"/api/runs/{run_id}/fields",
        params={"key": "issue.price_band_high", "include_superseded": True},
    ).json()
    assert len(everything) == 2

    event = result["event"]
    assert event["actor"] == MAKER and event["action"] == "correct"
    assert event["rationale"] == "the addendum revised the upper band"
    assert event["before"]["value_decimal"] == "105"
    assert event["after"]["value_decimal"] == "100"
    assert event["created_at"]

    history = review_client.get(f"/api/runs/{run_id}/review/facts/{new['id']}/history").json()
    assert [Decimal(r["value_decimal"]) for r in history["chain"]] == [105, 100]
    assert [e["id"] for e in history["events"]] == [event["id"]]

    # A superseded fact cannot be corrected again: correct the current one.
    again = review_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "retry",
            "field_id": ids["issue.price_band_high"],
            "value": "1",
        },
    )
    assert again.status_code == 409


def test_a_value_its_evidence_does_not_print_stays_under_review(
    review_client: TestClient,
) -> None:
    ids = _seed_run(review_client)
    services = review_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        exception = ReviewException(
            run_id=uuid.UUID(ids["run"]),
            kind=ExceptionKind.SOURCE_CONFLICT,
            severity=Severity.CRITICAL,
            field_key="issue.price_band_high",
            title="upper band disagrees",
            detail="",
            evidence_ids=[ids["evidence"]],
            candidate_ids=[],
        )
        session.add(exception)
        session.commit()
        exception_id = str(exception.id)
    response = review_client.post(
        f"/api/runs/{ids['run']}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "typed from memory",
            "field_id": ids["issue.price_band_high"],
            "value": "107",
            "exception_id": exception_id,
        },
    )
    assert response.status_code == 201
    result = response.json()
    assert result["field"]["validation_status"] == "needs_review"
    assert any("107 is not printed" in issue for issue in result["verification"]["issues"])
    assert result["exception"]["status"] == "open"  # not resolved by an unverified value

    comparison = review_client.get(
        f"/api/runs/{ids['run']}/review/exceptions/{exception_id}"
    ).json()
    assert [Decimal(r["value_decimal"]) for r in comparison["history"]] == [105, 107]
    assert Decimal(comparison["current"][0]["value_decimal"]) == 107
    assert comparison["evidence"][0]["id"] == ids["evidence"]
    assert comparison["events"][0]["action"] == "correct"


def test_a_blocking_exception_cannot_be_waived(review_client: TestClient) -> None:
    ids = _seed_run(review_client)
    services = review_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        exception = ReviewException(
            run_id=uuid.UUID(ids["run"]),
            kind=ExceptionKind.MISSING_FIELD,
            severity=Severity.BLOCKING,
            field_key="capital.pre_offer_shares",
            title="missing",
            detail="",
            evidence_ids=[],
            candidate_ids=[],
        )
        session.add(exception)
        session.commit()
        exception_id = str(exception.id)
    response = review_client.post(
        f"/api/runs/{ids['run']}/review/exceptions/{exception_id}/waive",
        json={"actor": MAKER, "rationale": "not needed"},
    )
    assert response.status_code == 409


# --------------------------------------------------------------------------- propagation


def test_a_correction_invalidates_and_recomputes_what_depends_on_it(
    review_client: TestClient,
) -> None:
    ids = _seed_run(review_client)
    run_id = ids["run"]
    before = {m["metric_key"]: m for m in review_client.get(f"/api/runs/{run_id}/metrics").json()}
    sections_before = {
        s["section_key"]: s for s in review_client.get(f"/api/runs/{run_id}/report-sections").json()
    }
    result = review_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "revised band",
            "field_id": ids["issue.price_band_high"],
            "value": "100",
            "evidence_id": ids["evidence"],
        },
    ).json()
    effects = result["propagation"]["effects"]
    assert {"valuation.post_issue_market_cap_cap", "valuation.pe_cap_diluted"} <= set(
        effects["metrics"]["affected"]
    )
    assert "R02" in effects["policies"]["affected"]
    assert "IPO Summary: Upper Band" in effects["sections"]["affected"]
    assert "IPO Summary: Upper Band" in effects["sections"]["changed"]

    sections = {
        s["section_key"]: s for s in review_client.get(f"/api/runs/{run_id}/report-sections").json()
    }
    upper = sections["IPO Summary: Upper Band"]
    assert upper["revision"] == sections_before["IPO Summary: Upper Band"]["revision"] + 1
    assert upper["status"] == "fresh"
    assert all(s["status"] == "fresh" for s in sections.values())

    after = review_client.get(f"/api/runs/{run_id}/metrics").json()
    fresh = {m["metric_key"]: m for m in after if m["freshness_status"] == "fresh"}
    assert set(fresh) == set(before)  # every metric recomputed, none left stale
    # The blocked market cap now cites the corrected fact (lineage points at the live row).
    cap_inputs = {i["field_id"] for i in fresh["valuation.post_issue_market_cap_cap"]["inputs"]}
    assert result["field"]["id"] in cap_inputs

    # R02's evaluation was redone on the new inputs: the old one is kept, marked stale.
    tests = review_client.get(
        f"/api/runs/{run_id}/policy-tests", params={"include_stale": True}
    ).json()
    r02 = [t for t in tests if t["rule_id"] == "R02"]
    assert [t["freshness_status"] for t in r02] == ["stale", "fresh"]

    services = review_client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        record = session.scalars(select(ChangePropagation)).one()
        record.effects = {}
        with pytest.raises(AppendOnlyViolation):
            session.commit()


def test_lineage_runs_from_source_to_report_section(review_client: TestClient) -> None:
    ids = _seed_run(review_client)
    run_id = ids["run"]
    graph = review_client.get(f"/api/runs/{run_id}/lineage").json()
    types = {n["type"] for n in graph["nodes"]}
    assert types == {"source", "field", "formula", "metric", "policy", "section"}

    cap = next(n for n in graph["nodes"] if n["label"] == "valuation.post_issue_market_cap_cap")
    focused = review_client.get(f"/api/runs/{run_id}/lineage", params={"node": cap["id"]}).json()
    edges = {(e["from"].split(":")[0], e["to"].split(":")[0]) for e in focused["edges"]}
    assert ("source", "field") in edges
    assert ("field", "formula") in edges
    assert ("formula", "metric") in edges
    assert ("metric", "policy") in edges
    assert ("policy", "section") in edges
    assert ("metric", "section") in edges
    rules = {n["rule_id"] for n in focused["nodes"] if n["type"] == "policy"}
    assert rules == {"R02"}
    source = next(n for n in focused["nodes"] if n["type"] == "source")
    assert source["evidence_id"] == ids["evidence"] and source["page"] == 1


# --------------------------------------------------------------------------- maker-checker


def test_release_needs_an_authorised_checker_and_keeps_pending_and_failed_rules_visible(
    review_client: TestClient,
) -> None:
    ids = _seed_run(review_client)
    run_id = ids["run"]

    status = review_client.get(f"/api/runs/{run_id}/signoff").json()
    assert status["can_submit"] is False  # seven policy outcomes are still uncertain
    assert (
        review_client.post(
            f"/api/runs/{run_id}/signoff/submit", json={"actor": MAKER, "rationale": "done"}
        ).status_code
        == 409
    )

    _decide_all_policies(review_client, run_id, defer="R07")
    status = review_client.get(f"/api/runs/{run_id}/signoff").json()
    assert status["can_submit"] is True, status["submit_blockers"]
    assert status["pending_policies"] == ["R07"] and status["failed_policies"] == ["R05"]

    # Release is blocked until approval.
    blocked = review_client.post(
        f"/api/runs/{run_id}/release", json={"actor": MAKER, "rationale": "send it"}
    )
    assert blocked.status_code == 409
    assert review_client.get(f"/api/runs/{run_id}/exports/release.zip").status_code == 409

    submitted = review_client.post(
        f"/api/runs/{run_id}/signoff/submit", json={"actor": MAKER, "rationale": "reviewed"}
    ).json()
    assert submitted["maker"]["actor"] == MAKER

    # The maker cannot check their own work; an unlisted person cannot approve.
    assert (
        review_client.post(
            f"/api/runs/{run_id}/signoff/approve", json={"actor": MAKER, "rationale": "fine"}
        ).status_code
        == 403
    )
    assert (
        review_client.post(
            f"/api/runs/{run_id}/signoff/approve",
            json={"actor": "intern@bank", "rationale": "fine"},
        ).status_code
        == 403
    )
    approved = review_client.post(
        f"/api/runs/{run_id}/signoff/approve", json={"actor": CHECKER, "rationale": "checked"}
    ).json()
    assert approved["approval_valid"] is True and approved["can_release"] is True
    assert approved["checker"]["summary"]["pending_policies"] == ["R07"]

    released = review_client.post(
        f"/api/runs/{run_id}/release", json={"actor": MAKER, "rationale": "send to IC"}
    )
    assert released.status_code == 200, released.text
    record = released.json()
    assert record["stage"] == "release"
    assert record["summary"]["approved_by"] == CHECKER
    assert record["summary"]["pending_policies"] == ["R07"]
    assert record["summary"]["failed_policies"] == ["R05"]

    package = review_client.get(f"/api/runs/{run_id}/exports/release.zip")
    assert package.status_code == 200
    with ZipFile(io.BytesIO(package.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        release = json.loads(archive.read("release.json"))
    assert manifest["released"] is True and "release.json" in manifest["outputs"]
    assert release["approved_by"] == CHECKER and release["submitted_by"] == MAKER
    outcomes = {p["rule_id"]: p["outcome"] for p in release["summary"]["policies"]}
    assert outcomes["R07"] == "manual_review" and outcomes["R05"] == "fail"

    events = [e["action"] for e in review_client.get(f"/api/runs/{run_id}/review/events").json()]
    assert events[-3:] == ["submit", "approve", "release"]


def test_a_change_after_approval_invalidates_it_and_blocks_release(
    review_client: TestClient,
) -> None:
    ids = _seed_run(review_client)
    run_id = ids["run"]
    _decide_all_policies(review_client, run_id)
    review_client.post(
        f"/api/runs/{run_id}/signoff/submit", json={"actor": MAKER, "rationale": "looks right"}
    )
    review_client.post(
        f"/api/runs/{run_id}/signoff/approve", json={"actor": CHECKER, "rationale": "looks right"}
    )

    correction = review_client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "late addendum",
            "field_id": ids["issue.price_band_low"],
            "value": "105",
            "evidence_id": ids["evidence"],
        },
    ).json()
    assert len(correction["propagation"]["effects"]["sign_offs_invalidated"]) == 2

    status = review_client.get(f"/api/runs/{run_id}/signoff").json()
    assert status["maker"] is None and status["checker"] is None
    assert status["approval_valid"] is False and status["can_release"] is False
    assert {h["status"] for h in status["history"]} == {"invalidated"}
    response = review_client.post(
        f"/api/runs/{run_id}/release", json={"actor": MAKER, "rationale": "send it"}
    )
    assert response.status_code == 409


def test_without_configured_approvers_nothing_can_be_approved(
    client: TestClient,
) -> None:
    ids = _seed_run(client)
    run_id = ids["run"]
    _decide_all_policies(client, run_id)
    client.post(
        f"/api/runs/{run_id}/signoff/submit", json={"actor": MAKER, "rationale": "looks right"}
    )
    response = client.post(
        f"/api/runs/{run_id}/signoff/approve", json={"actor": CHECKER, "rationale": "looks right"}
    )
    assert response.status_code == 403
    status = client.get(f"/api/runs/{run_id}/signoff").json()
    assert status["authorized_approvers_configured"] is False


@pytest.mark.parametrize("released", [False, True])
def test_reject_revokes_approval_and_release(review_client: TestClient, released: bool) -> None:
    ids = _seed_run(review_client)
    _decide_all_policies(review_client, ids["run"])
    root = f"/api/runs/{ids['run']}"
    maker = {"actor": MAKER, "rationale": "verified the draft"}
    checker = {"actor": CHECKER, "rationale": "checked the submission"}
    review_client.post(root + "/signoff/submit", json=maker).raise_for_status()
    review_client.post(root + "/signoff/approve", json=checker).raise_for_status()
    assert review_client.post(root + "/signoff/approve", json=checker).status_code == 409
    if released:
        review_client.post(root + "/release", json=maker).raise_for_status()
        assert review_client.get(root + "/exports/release.zip").status_code == 200
    status = review_client.post(root + "/signoff/reject", json=checker).raise_for_status().json()
    assert not status["approval_valid"] and not status["can_release"]
    assert status["maker"] is status["checker"] is status["release"] is None
    assert {row["status"] for row in status["history"]} == {"rejected", "invalidated"}
    assert review_client.post(root + "/release", json=maker).status_code == 409
    assert review_client.get(root + "/exports/release.zip").status_code == 409
    review_client.post(root + "/signoff/submit", json=maker).raise_for_status()
    assert review_client.post(root + "/release", json=maker).status_code == 409


def test_missing_policy_evaluations_prevent_signoff(review_client: TestClient) -> None:
    with review_client.app.state.services.session_factory() as session:
        run = Run(status=RunStatus.COMPLETED, thread_id="legacy", document_ids=[])
        session.add(run)
        session.commit()
        root = f"/api/runs/{run.id}"
    status = review_client.get(root + "/signoff").json()
    assert not status["can_submit"]
    assert "R07" in " ".join(status["submit_blockers"])
    assert (
        review_client.post(
            root + "/signoff/submit", json={"actor": MAKER, "rationale": "legacy run"}
        ).status_code
        == 409
    )


def test_only_a_related_fact_can_clear_a_gate(review_client: TestClient) -> None:
    ids = _seed_run(review_client)
    root = f"/api/runs/{ids['run']}"
    with review_client.app.state.services.session_factory() as session:
        item = ReviewException(
            run_id=uuid.UUID(ids["run"]),
            kind=ExceptionKind.MISSING_FIELD,
            severity=Severity.BLOCKING,
            field_key="issue.date_open",
            title="Missing date",
            detail="",
            candidate_ids=[],
            evidence_ids=[],
        )
        session.add(item)
        session.commit()
        exc = str(item.id)
    queue = review_client.get(root + "/review/queue").json()["items"]
    policy = next(i["exception"]["id"] for i in queue if i["gate"] == "uncertain_policy")
    for unrelated in (exc, policy):
        result = review_client.post(
            root + "/review/facts",
            json={
                "actor": MAKER,
                "rationale": "unrelated confirmation",
                "action": "confirm",
                "field_id": ids["issue.price_band_high"],
                "exception_id": unrelated,
            },
        )
        assert result.status_code == 422
    assert review_client.get(root + "/review/events").json() == []
    other = _seed_run(review_client)
    hits = review_client.get(root + "/review/evidence", params={"q": "price band"}).json()
    assert [r["id"] for r in hits] == [ids["evidence"]]
    assert review_client.get(root + "/review/evidence", params={"q": "%"}).json() == []
    body = {
        "actor": MAKER,
        "rationale": "checking a date",
        "field_key": "issue.date_open",
        "value": "2026-10-14",
        "exception_id": exc,
    }
    assert (
        review_client.post(
            root + "/review/facts", json={**body, "evidence_id": other["evidence"]}
        ).status_code
        == 422
    )
    result = review_client.post(
        root + "/review/facts", json={**body, "evidence_id": ids["evidence"]}
    ).json()
    assert result["exception"]["status"] == "open"
    assert result["field"]["validation_status"] == "needs_review"


@pytest.mark.parametrize(
    "key,printed,value,valid",
    [
        ("issue.date_open", "Bids open October 14, 2026", "2026-10-14", True),
        ("snapshot.retrieved_at", "Retrieved 10/14/26, 2:15 PM", "2026-10-14T14:15:00", True),
        ("snapshot.retrieved_at", "2026-10-14T14:15:00", "2026-10-14T14:15:00", True),
        ("snapshot.retrieved_at", "Retrieved 10/14/26, 2:15 PM", "2026-10-14T15:15:00", False),
        (
            "snapshot.retrieved_at",
            "10/14/26, 2:15 PM and 10/15/26, 3:30 PM",
            "2026-10-14T15:30:00",
            False,
        ),
    ],
)
def test_review_verifies_dates_and_times(
    review_client: TestClient, key: str, printed: str, value: str, valid: bool
) -> None:
    ids = _seed_run(review_client)
    root = f"/api/runs/{ids['run']}"
    _decide_all_policies(review_client, ids["run"])
    with review_client.app.state.services.session_factory() as session:
        evidence = session.get(Evidence, ids["evidence"])
        evidence.text = printed
        session.commit()
    result = (
        review_client.post(
            root + "/review/facts",
            json={
                "actor": MAKER,
                "rationale": "review printed date",
                "field_key": key,
                "value": value,
                "evidence_id": ids["evidence"],
            },
        )
        .raise_for_status()
        .json()
    )
    assert (result["verification"]["status"] == "valid") == valid
    assert review_client.get(root + "/signoff").json()["can_submit"] == valid


def test_checker_removal_blocks_download_and_repeat_release(review_client: TestClient) -> None:
    ids = _seed_run(review_client)
    root = f"/api/runs/{ids['run']}"
    _decide_all_policies(review_client, ids["run"])
    maker = {"actor": MAKER, "rationale": "reviewed"}
    review_client.post(root + "/signoff/submit", json=maker).raise_for_status()
    review_client.post(
        root + "/signoff/approve", json={**maker, "actor": CHECKER}
    ).raise_for_status()
    review_client.post(root + "/release", json=maker).raise_for_status()
    review_client.app.state.services.settings.authorized_approvers = []
    status = review_client.get(root + "/signoff").json()
    assert not status["approval_valid"] and status["release"] is None
    assert review_client.post(root + "/release", json=maker).status_code == 409
    assert review_client.get(root + "/exports/release.zip").status_code == 409


def test_candidate_scope_and_duplicate_current_facts_are_checked(review_client: TestClient) -> None:
    ids = _seed_run(review_client)
    root = f"/api/runs/{ids['run']}"
    with review_client.app.state.services.session_factory() as session:
        for role, year in ((FieldRole.CANONICAL, "FY2026"), (FieldRole.CANDIDATE, "FY2025")):
            row = ExtractedField(
                run_id=uuid.UUID(ids["run"]),
                document_id=uuid.UUID(ids["document"]),
                field_key="fin.pat",
                role=role,
                period=year,
                raw_value="100",
                method=ExtractionMethod.NATIVE_TEXT,
                evidence_id=ids["evidence"],
                validation_status=ValidationStatus.VALID,
            )
            session.add(row)
            session.flush()
            ids[year] = str(row.id)
        session.commit()
    base = {"actor": MAKER, "rationale": "Verify candidate scope"}
    assert (
        review_client.post(
            root + "/review/facts",
            json={**base, "field_id": ids["FY2026"], "candidate_id": ids["FY2025"]},
        ).status_code
        == 422
    )
    assert (
        review_client.post(
            root + "/review/facts",
            json={
                **base,
                "field_key": "issue.price_band_low",
                "value": "100",
                "evidence_id": ids["evidence"],
            },
        ).status_code
        == 409
    )
    assert review_client.get(root + "/review/events").json() == []


# --------------------------------------------------------------------------- restart


def test_an_interrupted_run_resumes_the_same_workflow_after_a_restart(
    review_settings: Settings, rhp_pdf: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.workflow.graph as graph

    calls = {"workers": 0}
    real_worker = graph.extract_document_worker

    def counting_worker(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["workers"] += 1
        return real_worker(*args, **kwargs)

    monkeypatch.setattr(graph, "extract_document_worker", counting_worker)

    first = make_client(review_settings, FakeOcr())
    client = next(first)
    rhp = upload(client, "rhp.pdf", rhp_pdf, doc_type="rhp")
    run = client.post("/api/runs", json={"document_ids": [rhp["id"]]}).json()
    run_id = run["id"]
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "interrupted"
    before = client.get(f"/api/runs/{run_id}/checkpoint").json()
    first.close()  # the server stops

    second = make_client(review_settings, FakeOcr())  # a new process, same database
    client = next(second)
    try:
        after_restart = client.get(f"/api/runs/{run_id}/checkpoint").json()
        assert after_restart["thread_id"] == before["thread_id"] == f"run:{run_id}"
        assert after_restart["next"] == ["await_review"]
        assert after_restart["interrupts"] == before["interrupts"]

        # Resolve everything the gate is waiting for.
        queue = client.get(f"/api/runs/{run_id}/review/queue", params={"status": "open"}).json()
        for item in queue["items"]:
            exception = item["exception"]
            rule = (exception["details"] or {}).get("rule_id")
            if rule:
                response = client.post(
                    f"/api/runs/{run_id}/review/policies/{rule}",
                    json={"actor": MAKER, "rationale": "assessed", "outcome": "conditional"},
                )
            elif exception["severity"] == "blocking":
                response = _resolve_blocking(client, run_id, exception, item["current_field_id"])
            else:
                response = client.post(
                    f"/api/runs/{run_id}/review/exceptions/{exception['id']}/waive",
                    json={"actor": MAKER, "rationale": "reviewed; acceptable for the draft"},
                )
            assert response.status_code in {200, 201}, response.text

        resumed = client.post(
            f"/api/runs/{run_id}/resume", json={"actor": MAKER, "note": "review complete"}
        )
        assert resumed.status_code == 202
        done = client.get(f"/api/runs/{run_id}").json()
        assert done["status"] == "completed", (done["manifest"].get("review_gate") or {}).get(
            "gates"
        )
        assert done["manifest"]["review"]["rounds"] >= 1
        final = client.get(f"/api/runs/{run_id}/checkpoint").json()
        assert final["next"] == [] and final["checkpoints"] > after_restart["checkpoints"]
        assert calls["workers"] == 1  # the documents were not read again
        actions = [e["action"] for e in client.get(f"/api/runs/{run_id}/review/events").json()]
        assert actions[-1] == "resume"
    finally:
        second.close()


def _resolve_blocking(client: TestClient, run_id: str, exception: dict, field_id: str | None):  # type: ignore[no-untyped-def,type-arg]
    """Confirm the current fact, or supply a cited value for a missing one."""
    if field_id:
        return client.post(
            f"/api/runs/{run_id}/review/facts",
            json={
                "actor": MAKER,
                "rationale": "checked against the source",
                "action": "confirm",
                "field_id": field_id,
                "exception_id": exception["id"],
            },
        )
    # A missing fact: cite a page region and type the value that region prints.
    from app.extraction.catalog import get_spec
    from app.extraction.numbers import find_numbers

    spec = get_spec(exception["field_key"])
    services = client.app.state.services  # type: ignore[attr-defined]
    with services.session_factory() as session:
        run = session.get(Run, uuid.UUID(run_id))
        assert run is not None
        regions = list(
            session.scalars(
                select(Evidence).where(Evidence.document_id == uuid.UUID(run.document_ids[0]))
            )
        )
    evidence, value = regions[0], "reviewer supplied"
    if spec.kind == "decimal":
        evidence, number = next(
            (region, found[0].number.value)
            for region in regions
            if (found := [f for f in find_numbers(region.text) if f.number.value >= 0])
        )
        value = str(number)
    elif spec.kind == "date":
        value = "2026-01-01"
    elif spec.kind == "datetime":
        value = "2026-01-01T00:00:00"
    else:
        value = evidence.text.split()[0]
    return client.post(
        f"/api/runs/{run_id}/review/facts",
        json={
            "actor": MAKER,
            "rationale": "supplied from the source document",
            "field_key": exception["field_key"],
            "value": value,
            "evidence_id": evidence.id,
            "period": "FY2026" if spec.periodic != "none" else None,
            "exception_id": exception["id"],
        },
    )
