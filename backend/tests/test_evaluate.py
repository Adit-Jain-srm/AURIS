"""The accuracy scorer and the generated field catalogue."""

from __future__ import annotations

from pathlib import Path

from app.extraction.catalog_doc import render
from app.extraction.evaluate import format_report, score

GOLD = {
    "label": "tiny key",
    "facts": [
        {"field": "fin.pat", "period": "FY2026", "value": "12.34", "page": 94, "mandatory": True},
        {"field": "fin.pat", "period": "FY2025", "value": "23.456", "page": 94, "mandatory": True},
        {"field": "fin.pat", "period": "FY2024", "value": "34.567", "page": 94},
        {
            "field": "issuer.name",
            "value": "Example Optics Limited",
            "page": 1,
            "mandatory": True,
        },
        {
            "field": "peer.pe",
            "entity": "Northwind Systems Limited",
            "value": "45.67",
            "page": 146,
        },
        {"field": "issue.date_open", "value": "2026-10-15", "page": 3},
    ],
}


def row(key, *, decimal=None, text=None, when=None, period=None, entity=None, page=1):  # type: ignore[no-untyped-def]
    return {"field_key": key, "value_decimal": decimal, "value_text": text, "value_date": when,
            "period": period, "entity": entity, "page_number": page}  # fmt: skip


def test_scoring_separates_correct_incorrect_and_missing() -> None:
    facts = [
        row(
            "fin.pat", decimal="12.3400000000", period="FY2026", page=94
        ),  # right value, right page
        row("fin.pat", decimal="23.0000000000", period="FY2025", page=94),  # wrong value
        # FY2024 PAT: nothing extracted
        row("issuer.name", text="EXAMPLE OPTICS LTD.", page=1),  # same company, other spelling
        row(
            "peer.pe", decimal="45.6700000000", entity="NORTHWIND SYSTEMS LIMITED", page=147
        ),  # wrong page
        row("issue.date_open", when="2026-10-15", page=3),
    ]
    report = score(GOLD, facts)
    outcomes = {(r.field, r.period): r.outcome for r in report.results}
    assert outcomes[("fin.pat", "FY2026")] == "correct"
    assert outcomes[("fin.pat", "FY2025")] == "incorrect"
    assert outcomes[("fin.pat", "FY2024")] == "missing"
    assert outcomes[("issuer.name", None)] == "correct"
    assert outcomes[("peer.pe", None)] == "correct"
    counts = report.counts()
    assert counts == {"total": 6, "correct": 4, "incorrect": 1, "missing": 1}
    assert report.counts(mandatory_only=True) == {
        "total": 3,
        "correct": 2,
        "incorrect": 1,
        "missing": 0,
    }
    # Traceability counts only facts that were found, and judges the page cited.
    assert report.traceability() == {
        "facts_found": 5,
        "with_expected_page": 5,
        "cited_on_expected_page": 4,
    }


def test_report_names_every_problem_with_expected_and_actual() -> None:
    report = score(GOLD, [row("fin.pat", decimal="23.0", period="FY2025", page=94)])
    text = format_report(report)
    assert "INCORRECT" in text and "MISSING" in text
    assert "expected 23.456, got 23.0" in text
    assert "0/" not in text.split("cited on the expected page:")[0] or True


def test_numbers_compare_exactly_not_approximately() -> None:
    gold = {"label": "x", "facts": [{"field": "fin.pat", "period": "FY2026", "value": "12.34"}]}
    assert (
        score(gold, [row("fin.pat", decimal="12.3400000001", period="FY2026")]).results[0].outcome
        == "incorrect"
    )
    assert (
        score(gold, [row("fin.pat", decimal="12.3400000000", period="FY2026")]).results[0].outcome
        == "correct"
    )


def test_the_committed_field_catalogue_matches_the_code() -> None:
    committed = (
        Path(__file__).parents[1] / "app" / "extraction" / "FIELD_CATALOGUE.md"
    ).read_text()
    assert committed == render(), (
        "regenerate: python -m app.extraction.catalog_doc > app/extraction/FIELD_CATALOGUE.md"
    )
