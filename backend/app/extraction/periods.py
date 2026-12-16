"""Reporting periods and calendar dates.

Indian companies report on a fiscal year ending 31 March, so "Fiscal 2026" means the twelve
months ended 31 March 2026. A "stub" is a part-year ending later (three months to 30 June
2026). Balance-sheet figures are "as at" a date, not over a period.

A period's start date is kept only when a source states it; it is never filled in by guesswork.

Periods carry a stable label, an end date and a length, so a three-month figure can never be
mistaken for (or compared with) a full year.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, get_args

PeriodKind = Literal["FY", "STUB", "AS_AT"]

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}  # fmt: skip
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


@dataclass(frozen=True)
class Period:
    kind: PeriodKind
    end: date
    months: int | None  # length of the period; None for "as at" points
    start: date | None = None  # first day of the period, only when explicitly stated

    def __post_init__(self) -> None:
        if self.kind not in get_args(PeriodKind):
            raise ValueError(f"unknown period kind: {self.kind!r}")
        _require_date("end", self.end)
        if self.start is not None:
            _require_date("start", self.start)
        if self.kind == "AS_AT":
            if self.months is not None or self.start is not None:
                raise ValueError("an AS_AT point has no length and no start date")
            return
        if type(self.months) is not int:
            raise ValueError(f"{self.kind} months must be a whole number, got {self.months!r}")
        if self.start is not None and self.start > self.end:
            raise ValueError(f"period starts {self.start} after it ends {self.end}")
        ends_fiscal_year = (self.end.month, self.end.day) == (3, 31)
        if self.kind == "FY":
            if not ends_fiscal_year or self.months != 12:
                raise ValueError(f"a fiscal year is 12 months ending 31 March, got {self.end}")
            if self.start is not None and self.start != date(self.end.year - 1, 4, 1):
                raise ValueError(f"a fiscal year starts on 1 April, got {self.start}")
            return
        if not 1 <= self.months <= 12:
            raise ValueError(f"a stub is 1 to 12 months long, got {self.months}")
        if self.start is not None and self.months != _months_touched(self.start, self.end):
            raise ValueError(f"{self.months} months does not match {self.start} to {self.end}")
        if ends_fiscal_year and self.months == 12:
            april_start = date(self.end.year - 1, 4, 1)
            if self.start is None or self.start == april_start:
                raise ValueError("12 months ending 31 March is a fiscal year, not a stub")

    @property
    def label(self) -> str:
        if self.kind == "FY":
            return f"FY{self.end.year}"
        if self.kind == "STUB":
            return f"{self.months}M_to_{self.end.isoformat()}"
        return f"AS_AT_{self.end.isoformat()}"


def _require_date(name: str, value: object) -> None:
    if type(value) is not date:  # datetime is a subclass of date, and is not wanted here
        raise TypeError(f"period {name} must be a date, got {type(value).__name__}")


def _months_touched(start: date, end: date) -> int:
    """Calendar months from the month of `start` to the month of `end`, both included."""
    return (end.year - start.year) * 12 + end.month - start.month + 1


def fiscal_year(year: int) -> Period:
    """The fiscal year ending 31 March of `year`."""
    return Period("FY", date(year, 3, 31), 12)


def _months_since_fiscal_start(end: date) -> int:
    """Months from 1 April to the end of the month containing `end` (31 Mar -> 12)."""
    months = (end.month - 3) % 12
    return months or 12


def stub_period(end: date, start: date | None = None) -> Period:
    """The period ending on `end`; a full April-to-March year comes back as FY, not STUB.

    With a `start` date the length comes from the two dates. Without one, the period is taken
    to run from 1 April, the start of the fiscal year.
    """
    months = _months_since_fiscal_start(end) if start is None else _months_touched(start, end)
    full_year = months == 12 and (end.month, end.day) == (3, 31)
    if full_year and (start is None or start == date(end.year - 1, 4, 1)):
        return Period("FY", end, 12, start)
    return Period("STUB", end, months, start)


def as_at(end: date) -> Period:
    return Period("AS_AT", end, None)


def _date(day: int, month: int, year: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _two_digit_year(year: int) -> int:
    return 2000 + year if year < 100 else year


@dataclass(frozen=True)
class FoundDate:
    value: date
    start: int
    end: int


_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # October 15, 2026 / Oct 15 2026 / October 15th, 2026
    (re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I), "mdy"),
    # 15 October 2026 / 15-Oct-2026 / 15th October, 2026
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]+({_MONTH_RE})\.?,?[\s\-/.]+(\d{{4}})\b", re.I), "dmy"),  # noqa: E501
    # 2026-10-15
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    # 10/15/26 or 10/15/2026 (month first: the NSE print-out header)
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b"), "mdy_num"),
)  # fmt: skip


def find_dates(text: str) -> list[FoundDate]:
    """Every calendar date written in `text`, in reading order, without overlaps."""
    found: list[FoundDate] = []
    for pattern, order in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            if any(f.start < match.end() and match.start() < f.end for f in found):
                continue
            a, b, c = match.groups()
            if order == "mdy":
                parsed = _date(int(b), MONTHS[a.lower()], int(c))
            elif order == "dmy":
                parsed = _date(int(a), MONTHS[b.lower()], int(c))
            elif order == "ymd":
                parsed = _date(int(c), int(b), int(a))
            else:
                parsed = _date(int(b), int(a), _two_digit_year(int(c)))
            if parsed is not None:
                found.append(FoundDate(parsed, match.start(), match.end()))
    return sorted(found, key=lambda f: f.start)


def parse_date(text: str) -> date | None:
    found = find_dates(text)
    return found[0].value if found else None


_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*([AP]M)\b", re.I)


def parse_time(text: str) -> tuple[int, int] | None:
    """'12:25 PM' -> (12, 25) in 24-hour time."""
    match = _TIME.search(text)
    if match is None:
        return None
    hour, minute, meridiem = int(match[1]), int(match[2]), match[3].upper()
    if not (1 <= hour <= 12 and 0 <= minute <= 59):
        return None
    hour = hour % 12 + (12 if meridiem == "PM" else 0)
    return hour, minute


def parse_datetime(text: str) -> datetime | None:
    """A date and a time written close together ('10/15/26, 12:25 PM')."""
    when, clock = parse_date(text), parse_time(text)
    if when is None or clock is None:
        return None
    return datetime(when.year, when.month, when.day, clock[0], clock[1])


# --------------------------------------------------------------------------- column headers

_YEAR = re.compile(r"\b(20\d{2})\b")
_FY_WORD = re.compile(
    r"\b(?:fiscal|financial\s+year|fy)\s*(?:year\s*)?(?:20)?(\d{2}(?:\d{2})?)\b", re.I
)
_FY_RANGE = re.compile(
    r"\b(?:fiscal|financial\s+year|fy)\s*(?:year\s*)?(20\d{2})\s*[-\u2013/]\s*(\d{4}|\d{2})\b", re.I
)
_PERIOD_PHRASE = re.compile(
    rf"(?P<lead>(?:for\s+the\s+)?(?:(?:three|3|six|6|nine|9)\s+months?|half[\s-]year|period|quarter|year)\s+ended|as\s+at|as\s+on)"
    rf"\s+(?P<month>{_MONTH_RE})\.?\s*(?P<day>\d{{1,2}})\s*,?\s*(?P<year>\d{{4}})?",
    re.I,
)  # fmt: skip


_MONTH_COUNTS = {"three": 3, "3": 3, "six": 6, "6": 6, "nine": 9, "9": 9}


def _kind_for(lead: str, end: date) -> Period:
    """The period a header phrase describes, from its lead-in words and its end date."""
    lead = lead.lower()
    if lead.startswith(("as at", "as on")):
        return as_at(end)
    counted = re.search(r"\b(three|six|nine|3|6|9)\s+months?", lead)
    if counted:
        return Period("STUB", end, _MONTH_COUNTS[counted.group(1)])
    if "quarter" in lead:
        return Period("STUB", end, 3)
    if "half" in lead:
        return Period("STUB", end, 6)
    if end.month == 3 and end.day == 31:
        return fiscal_year(end.year)  # a period ending on 31 March is the fiscal year
    if "year" in lead:
        return Period("STUB", end, 12)  # "year ended 31 December": a full, non-April year
    return stub_period(end)


def columns_from_header(header: str) -> list[Period]:
    """Periods of the data columns, read left to right from a table header.

    Handles the layouts in the prospectus, where one phrase is followed by bare years:
      "For the period ended June 30, 2026 For the year ended March 31, 2026 2025 2024"
      "As at June 30, 2026 As at March 31, 2026 2025 2024"
      "Fiscal 2026 Fiscal 2025 Fiscal 2024"
    """
    text = " ".join(header.split())
    columns: list[Period] = []
    template: Period | None = None  # the last phrase: bare years that follow reuse it

    pos = 0
    while pos < len(text):
        phrase = _PERIOD_PHRASE.search(text, pos)
        fy_range = _FY_RANGE.search(text, pos)
        fy = _FY_WORD.search(text, pos)
        year = _YEAR.search(text, pos)
        candidates = [m for m in (phrase, fy_range, fy, year) if m is not None]
        if not candidates:
            break
        # On a tie the longer, more specific pattern wins ("FY 2025-26" beats "FY 2025").
        nxt = min(candidates, key=lambda m: (m.start(), -(m.end() - m.start())))
        if nxt is fy_range and fy_range is not None:
            end_year = fy_range.group(2)
            yr = int(end_year) if len(end_year) == 4 else int(fy_range.group(1)[:2] + end_year)
            period = fiscal_year(yr)
            columns.append(period)
            template = period
            pos = fy_range.end()
        elif nxt is phrase and phrase is not None:
            month = MONTHS[phrase["month"].lower()]
            day = int(phrase["day"])
            yr = int(phrase["year"]) if phrase["year"] else (template.end.year if template else 0)
            end = _date(day, month, yr) if yr else None
            if end is None:
                pos = phrase.end()
                continue
            period = _kind_for(phrase["lead"], end)
            columns.append(period)
            template = period
            pos = phrase.end()
        elif nxt is fy and fy is not None:
            digits = fy.group(1)
            yr = int(digits) if len(digits) == 4 else 2000 + int(digits)
            period = fiscal_year(yr)
            columns.append(period)
            template = period
            pos = fy.end()
        else:
            assert year is not None
            yr = int(year.group(1))
            if template is None:
                pos = year.end()  # a stray year before any phrase is not a column
                continue
            end = _date(min(template.end.day, calendar.monthrange(yr, template.end.month)[1]),
                        template.end.month, yr)  # fmt: skip
            if end is not None:
                if template.kind == "AS_AT":
                    columns.append(as_at(end))
                elif template.kind == "FY":
                    columns.append(fiscal_year(end.year))
                else:  # an earlier year's column covers the same length as the one named
                    columns.append(Period("STUB", end, template.months))
            pos = year.end()
    return columns
