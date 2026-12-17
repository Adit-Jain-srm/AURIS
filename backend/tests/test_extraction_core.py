"""Numbers, units, periods and dates: the primitives every extractor relies on."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.extraction.numbers import (
    agree_at_printed_precision,
    find_numbers,
    find_placeholders,
    parse_cell,
)
from app.extraction.periods import (
    Period,
    as_at,
    columns_from_header,
    find_dates,
    fiscal_year,
    parse_date,
    parse_datetime,
    parse_time,
    stub_period,
)
from app.extraction.units import (
    Unit,
    detect_money_unit,
    normalize,
    to_crore,
    unit_after_number,
)

D = Decimal


# --------------------------------------------------------------------------- numbers


@pytest.mark.parametrize(
    ("text", "value", "decimals"),
    [
        ("1,234.56", D("1234.56"), 2),
        ("3,45,678.90", D("345678.90"), 2),  # Indian grouping
        ("50,10,000", D("5010000"), 0),
        ("5,010,000", D("5010000"), 0),  # Western grouping
        ("20,000,000", D("20000000"), 0),
        ("(610.32)", D("-610.32"), 2),  # brackets are negative
        ("-12.5", D("-12.5"), 1),
        ("−5", D("-5"), 0),  # unicode minus
        ("0.25", D("0.25"), 2),
        ("475.00", D("475.00"), 2),
        ("₹ 700", D("700"), 0),
        ("Rs. 2,00,000", D("200000"), 0),
        (" 8.88 ", D("8.88"), 2),
    ],
)
def test_parse_cell_numbers(text: str, value: Decimal, decimals: int) -> None:
    parsed = parse_cell(text)
    assert parsed is not None and parsed.kind == "number"
    assert parsed.value == value
    assert parsed.decimals == decimals


def test_parse_cell_keeps_footnote_markers_and_percent() -> None:
    star = parse_cell("(3.20)*")
    assert star is not None and star.value == D("-3.20") and star.marker == "*"
    pct = parse_cell("18.58%")
    assert pct is not None and pct.value == D("18.58") and pct.is_percent
    neg_pct = parse_cell("(36.21%)")
    assert neg_pct is not None and neg_pct.value == D("-36.21") and neg_pct.is_percent
    hashed = parse_cell("7.25#")
    assert hashed is not None and hashed.value == D("7.25") and hashed.marker == "#"


@pytest.mark.parametrize("text", ["-", "–", "—", "Nil"])
def test_dashes_are_nil_not_missing(text: str) -> None:
    parsed = parse_cell(text)
    assert parsed is not None and parsed.kind == "nil" and parsed.value == 0


@pytest.mark.parametrize("text", ["NA", "N.A.", "n/a", "NA*"])
def test_not_available_is_not_a_number(text: str) -> None:
    parsed = parse_cell(text)
    assert parsed is not None and parsed.kind == "na" and parsed.value is None


@pytest.mark.parametrize("text", ["[●]", "[ ● ]", "[]"])
def test_blank_placeholder_is_not_zero_and_not_missing(text: str) -> None:
    parsed = parse_cell(text)
    assert parsed is not None and parsed.kind == "placeholder" and parsed.value is None


@pytest.mark.parametrize(
    "text", ["", "abc", "(12.5", "12.5)", "1,23", "12,34", "2026-10-15", "1.2.3"]
)
def test_parse_cell_rejects_what_is_not_a_clean_number(text: str) -> None:
    assert parse_cell(text) is None


def test_find_numbers_in_running_text() -> None:
    text = "PRICE BAND: Rs. 475.00 TO Rs. 500.00 PER EQUITY SHARE; LOT OF 30 SHARES; P/E 25.43"
    values = [f.number.value for f in find_numbers(text)]
    assert values == [D("475.00"), D("500.00"), D("30"), D("25.43")]


def test_find_numbers_ignores_digits_glued_to_words_and_footnotes() -> None:
    values = [
        f.number.value for f in find_numbers("FY2026 revenue of A12 grew; see note (1) page 134")
    ]
    assert values == [D("1"), D("134")]  # FY2026 and A12 are labels, not amounts


def test_find_numbers_hyphen_between_tokens_is_not_a_minus() -> None:
    assert [f.number.value for f in find_numbers("Items 12-15 and -3.5")] == [
        D("12"),
        D("15"),
        D("-3.5"),
    ]


def test_find_placeholders() -> None:
    text = "aggregating to ₹[●] million, Price Band of ₹ [●] to ₹ [●]"
    assert len(find_placeholders(text)) == 3


def test_agree_at_printed_precision() -> None:
    a, b = parse_cell("25.4"), parse_cell("25.43")
    assert a and b and agree_at_printed_precision(a, b)  # 25.43 rounds to 25.4
    c, d = parse_cell("25.41"), parse_cell("25.43")
    assert c and d and not agree_at_printed_precision(c, d)
    p = parse_cell("[●]")
    assert a and p and not agree_at_printed_precision(a, p)


# --------------------------------------------------------------------------- units


def test_money_conversion_to_crore_is_exact() -> None:
    assert to_crore(D("1234.56"), Unit.INR_MILLION) == D("123.456")  # million / 10
    assert to_crore(D("100"), Unit.INR_LAKH) == D("1")
    assert to_crore(D("500"), Unit.INR_CRORE) == D("500")
    assert to_crore(D("10000000"), Unit.INR) == D("1")
    assert to_crore(D("8765.43"), Unit.INR_MILLION) == D("876.543")
    # No float noise: a float round trip would add digits like 0.1 + 0.2 = 0.30000000000000004
    assert str(to_crore(D("1234.56"), Unit.INR_MILLION)) == "123.456"


def test_normalize_leaves_non_money_alone() -> None:
    assert normalize(D("21"), Unit.SHARES) == (D("21"), Unit.SHARES)
    assert normalize(D("665"), Unit.INR_PER_SHARE) == (D("665"), Unit.INR_PER_SHARE)
    assert normalize(D("852.09"), Unit.INR_CRORE) == (D("852.09"), Unit.INR_CRORE)
    with pytest.raises(ValueError):
        to_crore(D("1"), Unit.SHARES)


@pytest.mark.parametrize(
    ("caption", "unit"),
    [
        ("(in ₹ million)", Unit.INR_MILLION),
        ("(in ₹ million, unless otherwise stated)", Unit.INR_MILLION),
        ("(₹ in million)", Unit.INR_MILLION),
        ("Rs. in lakhs", Unit.INR_LAKH),
        ("(Rs. in crore)", Unit.INR_CRORE),
        ("Amount in INR crore", Unit.INR_CRORE),
        ("₹ million", Unit.INR_MILLION),
        ("All figures in millions", Unit.INR_MILLION),
    ],
)
def test_detect_money_unit(caption: str, unit: Unit) -> None:
    detected = detect_money_unit(caption)
    assert detected is not None and detected.unit == unit


def test_detect_money_unit_returns_none_when_no_unit_is_stated() -> None:
    assert detect_money_unit("Revenue from Operations 110.25 1,234.56") is None


def test_unit_after_number() -> None:
    assert unit_after_number(" Crore (inclusive)") == Unit.INR_CRORE
    assert unit_after_number(" million") == Unit.INR_MILLION
    assert unit_after_number(" equity shares") is None


# --------------------------------------------------------------------------- periods


def test_fiscal_year_and_stub_periods() -> None:
    fy = fiscal_year(2026)
    assert (fy.label, fy.end, fy.months) == ("FY2026", date(2026, 3, 31), 12)
    assert fy.start is None  # The FY label alone does not supply an explicit start.
    stub = stub_period(date(2026, 6, 30))
    assert (stub.label, stub.months) == ("3M_to_2026-06-30", 3)
    assert stub.start is None
    explicit_stub = stub_period(date(2026, 6, 30), start=date(2026, 4, 1))
    assert explicit_stub.start == date(2026, 4, 1)
    assert stub_period(date(2026, 9, 30)).months == 6
    assert stub_period(date(2026, 12, 31)).months == 9
    point = as_at(date(2026, 3, 31))
    assert point.label == "AS_AT_2026-03-31"
    assert point.start is None


def test_period_accepts_explicit_mid_month_boundaries() -> None:
    period = Period("STUB", date(2026, 6, 15), 3, date(2026, 4, 15))
    assert period.start == date(2026, 4, 15)
    assert period.end == date(2026, 6, 15)
    assert period.months == 3


def test_period_rejects_invalid_explicit_boundaries() -> None:
    with pytest.raises(ValueError, match="start must be before"):
        Period("STUB", date(2026, 6, 30), 3, date(2026, 6, 30))
    with pytest.raises(ValueError, match="start must be before"):
        Period("STUB", date(2026, 6, 15), 3, date(2026, 6, 16))
    with pytest.raises(ValueError, match="AS_AT"):
        Period("AS_AT", date(2026, 3, 31), None, date(2026, 3, 30))


def test_profit_and_loss_header_gives_a_stub_then_three_fiscal_years() -> None:
    header = (
        "Particulars For the period ended June 30, 2026 For the year ended March 31, 2026 2025 2024"
    )
    labels = [p.label for p in columns_from_header(header)]
    assert labels == ["3M_to_2026-06-30", "FY2026", "FY2025", "FY2024"]


def test_balance_sheet_header_gives_points_in_time() -> None:
    header = "Particulars As at June 30, 2026 As at March 31, 2026 2025 2024"
    labels = [p.label for p in columns_from_header(header)]
    assert labels == [
        "AS_AT_2026-06-30",
        "AS_AT_2026-03-31",
        "AS_AT_2025-03-31",
        "AS_AT_2024-03-31",
    ]


def test_header_split_across_lines_and_commas() -> None:
    header = "As at\nJune 30,\n2026\nAs at March 31,\n2026\n2025\n2024"
    assert [p.label for p in columns_from_header(header)] == [
        "AS_AT_2026-06-30",
        "AS_AT_2026-03-31",
        "AS_AT_2025-03-31",
        "AS_AT_2024-03-31",
    ]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Fiscal 2026 Fiscal 2025 Fiscal 2024", ["FY2026", "FY2025", "FY2024"]),
        ("FY26 FY25", ["FY2026", "FY2025"]),
        ("FY 2025-26 FY 2024-25", ["FY2026", "FY2025"]),
        ("Financial Year 2026", ["FY2026"]),
        ("Three months ended June 30, 2026", ["3M_to_2026-06-30"]),
    ],
)
def test_other_header_styles(header: str, expected: list[str]) -> None:
    assert [p.label for p in columns_from_header(header)] == expected


def test_header_without_periods_gives_nothing() -> None:
    assert columns_from_header("Particulars Amount Units") == []
    assert columns_from_header("") == []


# --------------------------------------------------------------------------- dates


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("BID/OFFER OPENS ON : THURSDAY, OCTOBER 15, 2026", date(2026, 10, 15)),
        ("CLOSES ON : MONDAY, OCTOBER 19, 2026(1)", date(2026, 10, 19)),
        ("dated October 10, 2026", date(2026, 10, 10)),
        ("15-Oct-2026", date(2026, 10, 15)),
        ("15 October 2026", date(2026, 10, 15)),
        ("1st November, 2026", date(2026, 11, 1)),
        ("2026-10-15", date(2026, 10, 15)),
        ("10/15/26", date(2026, 10, 15)),
        ("Sept 3 2026", date(2026, 9, 3)),
    ],
)
def test_parse_date(text: str, expected: date) -> None:
    assert parse_date(text) == expected


def test_find_dates_in_reading_order_without_double_counting() -> None:
    text = "Board meeting on December 20, 2025 and October 1, 2026; filed 10 October 2026."
    assert [f.value for f in find_dates(text)] == [
        date(2025, 12, 20),
        date(2026, 10, 1),
        date(2026, 10, 10),
    ]


def test_impossible_dates_are_rejected() -> None:
    assert parse_date("February 30, 2026") is None
    assert parse_date("13/45/26") is None
    assert parse_date("no date here") is None


def test_time_and_datetime() -> None:
    assert parse_time("12:25 PM") == (12, 25)
    assert parse_time("12:25 AM") == (0, 25)
    assert parse_time("5:00 pm") == (17, 0)
    assert parse_time("25:00 PM") is None
    assert parse_datetime("10/15/26, 12:25 PM") == datetime(2026, 10, 15, 12, 25)
    assert parse_datetime("10/15/26") is None
