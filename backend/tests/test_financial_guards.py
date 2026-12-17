"""Regression checks for financial eligibility and live audit references."""

import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from app.calculations import (
    BlockingReason,
    calculate_bank_holding,
    calculate_free_float,
    calculate_pe_floor_diluted,
    calculate_post_issue_market_cap_floor,
    calculate_post_issue_shares,
    calculate_revenue_growth,
)
from app.extraction.periods import fiscal_year, stub_period
from app.extraction.service import run_field_extraction
from app.extraction.units import Unit
from app.models import ExtractedField, FieldRole
from tests.kit import pptx_bytes, text_pdf
from tests.test_calculations import item
from tests.test_extraction_api import PDF, PPTX, upload

PACKET = Path(__file__).resolve().parents[2] / "fixtures/synthetic/packet/documents"


def _run(client, *extras):
    rhp = upload(client, "rhp.pdf", (PACKET / "rhp.pdf").read_bytes(), PDF, "rhp")
    ids = [rhp["id"], *(doc["id"] for doc in extras)]
    response = client.post("/api/runs", json={"document_ids": ids})
    assert response.status_code == 202
    run_id = response.json()["id"]
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "completed"
    return run_id, ids


def _calculate(client, run_id):
    response = client.post(f"/api/runs/{run_id}/calculations")
    assert response.status_code == 200
    return {row["metric_key"]: row for row in response.json()}


def test_explicit_quarter_and_half_year_cannot_produce_growth():
    quarter = stub_period(date(2026, 9, 30), date(2026, 7, 1))
    half = stub_period(date(2025, 9, 30), date(2025, 4, 1))
    assert (quarter.months, half.months) == (3, 6)
    result = calculate_revenue_growth(
        item("fin.revenue_from_operations", "120", period=quarter),
        item("fin.revenue_from_operations", "100", period=half),
    )
    assert result.value is None
    assert BlockingReason.PERIOD_INCOMPATIBLE in result.blocking_reasons


def test_share_and_valuation_operands_cannot_cross_issuers():
    pre = item("capital.pre_offer_shares", "900", unit=Unit.SHARES, entity="A")
    fresh = item("issue.fresh_issue_shares", "100", unit=Unit.SHARES, entity="A")
    other = item("issue.fresh_issue_shares", "100", unit=Unit.SHARES, entity="B")
    post = item("capital.post_offer_shares", "1000", unit=Unit.SHARES, entity="A")
    low = item("issue.price_band_low", "100", unit=Unit.INR_PER_SHARE, entity="B")
    high = item("issue.price_band_high", "110", unit=Unit.INR_PER_SHARE, entity="B")
    eps = item(
        "fin.eps_diluted", "5", unit=Unit.INR_PER_SHARE, period=fiscal_year(2026), entity="A"
    )
    for result in (
        calculate_post_issue_shares(pre, other, post),
        calculate_post_issue_market_cap_floor(pre, fresh, post, low, high),
        calculate_pe_floor_diluted(eps, low),
    ):
        assert result.value is None
        assert BlockingReason.ENTITY_MISMATCH in result.blocking_reasons


@pytest.mark.parametrize("high", ["90", "100", "105"])
def test_price_band_constraints_reach_both_pe_results(client, high):
    ad = text_pdf([[f"PRICE BAND: 100 TO {high} PER EQUITY SHARE", "Synthetic public offering"]])
    run_id, _ = _run(client, upload(client, "ad.pdf", ad, PDF, "price_band_ad"))
    metrics = _calculate(client, run_id)
    for side, expected in (("floor", "20.00"), ("cap", "21.00")):
        pe = metrics[f"valuation.pe_{side}_diluted"]
        assert {x["field_key"] for x in pe["inputs"]} == {
            "fin.eps_diluted",
            "issue.price_band_low",
            "issue.price_band_high",
        }
        if high == "105":
            assert pe["exact_value"] == expected
        else:
            assert pe["status"] == "blocked" and pe["exact_value"] is None
            assert "invalid_fact" in pe["blocking_reasons"]
            assert metrics[f"valuation.post_issue_market_cap_{side}"]["status"] == "blocked"


def test_missing_exact_original_blocks_even_when_projection_is_available(client):
    run_id, _ = _run(client)
    with client.app.state.services.session_factory() as session:
        row = session.scalar(
            select(ExtractedField).where(
                ExtractedField.run_id == uuid.UUID(run_id),
                ExtractedField.role == FieldRole.CANONICAL,
                ExtractedField.field_key == "capital.pre_offer_shares",
            )
        )
        assert row.original_value is not None and row.value_decimal_exact is not None
        row.original_value_exact = None
        session.commit()
    shares = _calculate(client, run_id)["capital.post_issue_shares"]
    assert shares["status"] == "blocked" and shares["exact_value"] is None
    assert any("original_value_exact" in (i["detail"] or "") for i in shares["validation_issues"])


def test_rerun_refreshes_live_field_references_without_rewriting_the_snapshot(client):
    run_id, ids = _run(client)
    services = client.app.state.services
    key = "capital.post_issue_shares"
    before = _calculate(client, run_id)[key]
    assert before["status"] == "computed"
    with services.session_factory() as session:
        run_field_extraction(
            session,
            services.store,
            services.settings,
            uuid.UUID(run_id),
            [uuid.UUID(d) for d in ids],
        )
        session.commit()
    saved = client.get(f"/api/runs/{run_id}/metrics").json()
    assert all(m["freshness_status"] == "stale" and m["status"] == "stale" for m in saved)
    after = _calculate(client, run_id)[key]
    assert after["id"] == before["id"]
    assert after["result_payload"] == before["result_payload"]
    assert after["status"] == "computed" and after["freshness_status"] == "fresh"
    assert after["lineage"] == after["inputs"]
    assert len(after["lineage"]) == 3
    for entry in after["lineage"]:
        field = client.get(f"/api/fields/{entry['field_id']}")
        assert field.status_code == 200
        assert field.json()["field"]["evidence_id"] == entry["evidence_id"]
    history = client.get(f"/api/runs/{run_id}/metrics").json()
    assert next(m for m in history if m["id"] == after["id"])["inputs"] == after["inputs"]


def test_cited_post_issue_holdings_from_the_run(client):
    snapshot = text_pdf([["Post-issue free float shares: 1,250,000", "Synthetic market snapshot"]])
    bank = pptx_bytes(["Bank existing shares: 10,000", "Bank proposed allotment shares: 15,000"])
    run_id, _ = _run(
        client,
        upload(client, "market.pdf", snapshot, PDF, "market_snapshot"),
        upload(client, "bank.pptx", bank, PPTX, "cme_exposure"),
    )
    metrics = _calculate(client, run_id)
    for key, value, count in (
        ("holding.free_float_pct", "25.00", 4),
        ("holding.bank_post_issue_pct", "0.50", 5),
    ):
        row = metrics[key]
        assert row["status"] == "computed", row["validation_issues"]
        assert row["exact_value"] == value and row["unit"] == "percent"
        assert len(row["inputs"]) == count
        assert all(source["evidence_id"] for source in row["inputs"])


def test_pre_offer_holdings_are_never_used_as_post_issue_inputs(client):
    run_id, _ = _run(client)
    metrics = _calculate(client, run_id)
    for key in ("holding.free_float_pct", "holding.bank_post_issue_pct"):
        assert metrics[key]["status"] == "blocked"
        assert "missing_input" in metrics[key]["blocking_reasons"]


@pytest.mark.parametrize(
    "pre, fresh, post, held, reason",
    [
        ("0", "0", "0", "0", BlockingReason.ZERO_DENOMINATOR),
        ("90", "10", "99", "2", BlockingReason.INVALID_FACT),
        ("90", "10", "100", "-1", BlockingReason.INVALID_FACT),
        ("90", "10", "100", "100.1", BlockingReason.INVALID_FACT),
        ("90", "10", "100", "3.5", BlockingReason.INVALID_FACT),
        ("90", "10", "100", "101", BlockingReason.INVALID_FACT),
    ],
)
def test_invalid_ledger_or_holding_is_blocked(pre, fresh, post, held, reason):
    ledger = (
        item("capital.pre_offer_shares", pre, unit=Unit.SHARES),
        item("issue.fresh_issue_shares", fresh, unit=Unit.SHARES),
        item("capital.post_offer_shares", post, unit=Unit.SHARES),
    )
    for result in (
        calculate_free_float(*ledger, item("holding.free_float_shares", held, unit=Unit.SHARES)),
        calculate_bank_holding(
            *ledger,
            item("holding.bank_existing_shares", "0", unit=Unit.SHARES),
            item("holding.bank_proposed_allotment_shares", held, unit=Unit.SHARES),
        ),
    ):
        assert result.value is None and reason in result.blocking_reasons


def test_holding_requires_both_bank_counts_and_preserves_a_reported_zero():
    ledger = (
        item("capital.pre_offer_shares", "900", unit=Unit.SHARES),
        item("issue.fresh_issue_shares", "100", unit=Unit.SHARES),
        item("capital.post_offer_shares", "1000", unit=Unit.SHARES),
    )
    existing = item("holding.bank_existing_shares", "0", unit=Unit.SHARES)
    proposed = item("holding.bank_proposed_allotment_shares", "0", unit=Unit.SHARES)
    assert calculate_bank_holding(*ledger, existing, None).value is None
    assert calculate_bank_holding(*ledger, existing, proposed).value == 0
    other = item("holding.free_float_shares", "150", unit=Unit.SHARES, entity="other")
    assert BlockingReason.ENTITY_MISMATCH in calculate_free_float(*ledger, other).blocking_reasons
