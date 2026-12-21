"""Financial tables: a label, then one number per period column.

    Particulars   For the period ended   For the year ended March 31,
                  June 30, 2026          2026      2025      2024
    Revenue from Operations  110.25      1,234.56  1,543.21  1,421.37

The hard part is the header, which is stacked over several lines and may span columns. Each
column's header is therefore read from the words that sit directly above that column, top to
bottom, rather than line by line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.extraction.numbers import ParsedNumber
from app.extraction.pages import Cell, PageView, Row
from app.extraction.periods import Period, columns_from_header
from app.extraction.units import DetectedUnit, detect_money_unit

_MIN_NUMBERS_FOR_DATA_ROW = 2


@dataclass
class TableCell:
    column: int
    cell: Cell
    number: ParsedNumber
    period: Period | None


@dataclass
class TableRow:
    row: Row
    label: str  # may include a wrapped second line
    cells: list[TableCell]

    def value_for(self, period_label: str) -> TableCell | None:
        for cell in self.cells:
            if cell.period is not None and cell.period.label == period_label:
                return cell
        return None


@dataclass
class StatementTable:
    page: int
    unit: DetectedUnit | None
    periods: list[Period | None]
    rows: list[TableRow] = field(default_factory=list)

    def find(self, pattern: str | re.Pattern[str]) -> list[TableRow]:
        regex = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
        return [r for r in self.rows if regex.search(r.label)]


def _is_year_like(number: ParsedNumber) -> bool:
    """A bare year (2025) in a header is a label, not data. Real amounts print with decimals or
    digit grouping, or are not in the year range."""
    return (
        number.kind == "number"
        and number.decimals == 0
        and number.value is not None
        and 1990 <= number.value <= 2100
        and "," not in number.raw
    )


def _numeric_count(row: Row) -> int:
    """How many real data values (not years, not NA) a row ends with."""
    return sum(
        1 for _c, n in row.number_cells() if n.kind in {"number", "nil"} and not _is_year_like(n)
    )


def _column_intervals(data_rows: list[Row]) -> list[tuple[float, float]]:
    """Left/right extent of each numeric column, from the data rows (right-aligned numbers)."""
    widest = max(data_rows, key=lambda r: len(r.number_cells()))
    count = len(widest.number_cells())
    spans: list[list[float]] = [[1e9, -1e9] for _ in range(count)]
    for row in data_rows:
        cells = row.number_cells()
        if len(cells) != count:
            continue
        for index, (cell, _n) in enumerate(cells):
            spans[index][0] = min(spans[index][0], cell.bbox[0])
            spans[index][1] = max(spans[index][1], cell.bbox[2])
    return [(a, b) for a, b in spans if a < b]


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


# A header phrase belongs to a column if it overlaps it by at least this share of the smaller
# of the two (a narrow "2026" can sit a little to one side of its figures).
# Headers are centred and wider than the figures under them, so a phrase may brush the
# neighbouring column; it only counts where it really sits over the figures.
_MIN_OVERLAP_SHARE = 0.4


def _geometric_periods(
    cells: list[Cell], intervals: list[tuple[float, float]]
) -> list[Period | None]:
    """Each column's period from the header phrases that sit above it.

    "As at" is often printed once, over one column, for a row of balance-sheet dates. If the
    header is such a one (it says "As at" and nothing about a year or period ended), a column
    that carries only a date is read as that "as at" date.
    """
    header = " ".join(c.text for c in cells)
    as_at_header = bool(re.search(r"\bas\s+at\b", header, re.I)) and not re.search(
        r"\bfor\s+the\b|\bended\b|\byear\b|\bperiod\b|\bmonths?\b", header, re.I
    )
    periods: list[Period | None] = []
    for left, right in intervals:
        above = [
            c
            for c in cells
            if _overlap(c.bbox[0], c.bbox[2], left, right)
            >= _MIN_OVERLAP_SHARE * max(min(c.bbox[2] - c.bbox[0], right - left), 1.0)
        ]
        above.sort(key=lambda c: (round(c.bbox[1]), c.bbox[0]))
        text = " ".join(c.text for c in above)
        parsed = columns_from_header(text)
        if not parsed and as_at_header:
            parsed = columns_from_header(f"As at {text}")
        periods.append(parsed[-1] if parsed else None)
    return periods


def _stream_periods(cells: list[Cell]) -> list[Period]:
    """Periods in the order the PDF writes the header ("As at June 30, 2026 | As at March 31,
    2026 2025 2024"). Empty if the words carry no stream order (a scan)."""
    words = [w for c in cells for w in c.words]
    if not words or any(w.order < 0 for w in words):
        return []
    words.sort(key=lambda w: w.order)
    return columns_from_header(" ".join(w.text for w in words))


def _x_ordered_periods(cells: list[Cell]) -> list[Period]:
    """Periods from header phrases read left to right (a one-line header, or a scan)."""
    ordered = sorted(cells, key=lambda c: ((c.bbox[0] + c.bbox[2]) / 2, c.bbox[1]))
    return columns_from_header(" ".join(c.text for c in ordered))


def _distinct(periods: list[Period | None]) -> bool:
    labels = [p.label for p in periods if p is not None]
    return len(labels) == len(periods) and len(set(labels)) == len(labels)


def _blank_duplicates(periods: list[Period | None]) -> list[Period | None]:
    """Two columns cannot share a period. Where they appear to, the header was not read
    reliably: leave those columns unknown (flagged later) rather than risk a wrong period."""
    counts: dict[str, int] = {}
    for p in periods:
        if p is not None:
            counts[p.label] = counts.get(p.label, 0) + 1
    return [p if p is not None and counts[p.label] == 1 else None for p in periods]


def column_periods(
    header_rows: list[Row], intervals: list[tuple[float, float]]
) -> list[Period | None]:
    """The period of each numeric column, never guessing.

    1. Geometry: whole header phrases sitting over a column.
    2. The PDF's own reading order, for a header narrower than the columns it governs
       ("As at March 31," over three years). Used only if it gives one period per column.
    3. Left-to-right order of the header phrases (a one-line header, or a scan).
    Each fallback is accepted only if every column gets a different period; otherwise the
    uncertain columns come back as None.
    """
    cells = [c for row in header_rows for c in row.cells]
    by_position = _geometric_periods(cells, intervals)
    if _distinct(by_position):
        return by_position
    for sequence in (_stream_periods(cells), _x_ordered_periods(cells)):
        candidate: list[Period | None] = list(sequence)
        if len(candidate) == len(intervals) and _distinct(candidate):
            return candidate
    return _blank_duplicates(by_position)


_HEADER_START = re.compile(r"^\s*particulars\b", re.I)
_CONTINUATION_END = re.compile(r"(?:\band|\bof|\bor|\bto|&|,|-|\(|/)\s*$", re.I)


def _stitch_labels(rows: list[Row], data_flags: list[bool]) -> list[TableRow]:
    """Attach wrapped label lines to the numeric row they belong to."""
    table_rows: list[TableRow] = []
    for index, row in enumerate(rows):
        if not data_flags[index]:
            continue
        label = row.label
        # A text-only line just above that ends mid-phrase ("... micro enterprises and").
        if index > 0 and not data_flags[index - 1]:
            above = rows[index - 1]
            close = row.bbox[1] - above.bbox[3] <= 1.3 * max(row.height, 1.0)
            if close and (_CONTINUATION_END.search(above.text) or label[:1].islower()):
                label = f"{above.text} {label}".strip()
        # A text-only line just below that continues it ("... extraordinary items" / "and tax").
        if index + 1 < len(rows) and not data_flags[index + 1]:
            below = rows[index + 1]
            close = below.bbox[1] - row.bbox[3] <= 1.3 * max(row.height, 1.0)
            if close and below.text[:1].islower():
                label = f"{label} {below.text}".strip()
        table_rows.append(TableRow(row, " ".join(label.split()), []))
    return table_rows


def extract_statement_tables(page: PageView) -> list[StatementTable]:
    """Find and read the label-plus-period-columns tables on a page."""
    rows = page.rows
    starts = [
        i for i, r in enumerate(rows) if _HEADER_START.search(r.cells[0].text if r.cells else "")
    ]
    tables: list[StatementTable] = []
    for number, start in enumerate(starts):
        stop = starts[number + 1] if number + 1 < len(starts) else len(rows)
        block = rows[start:stop]
        first_data = next(
            (i for i, r in enumerate(block) if _numeric_count(r) >= _MIN_NUMBERS_FOR_DATA_ROW), None
        )
        if first_data is None:
            continue
        header_rows = block[:first_data]
        body = block[first_data:]
        flags = [_numeric_count(r) >= 1 and bool(r.label) for r in body]
        data_rows = [
            r
            for r, f in zip(body, flags, strict=True)
            if f and _numeric_count(r) >= _MIN_NUMBERS_FOR_DATA_ROW
        ]
        if not data_rows:
            continue
        intervals = _column_intervals(data_rows)
        periods = column_periods(header_rows, intervals)
        caption = " ".join(r.text for r in rows[max(0, start - 3) : start + 1])
        unit = detect_money_unit(caption) or detect_money_unit(
            " ".join(r.text for r in header_rows)
        )
        table = StatementTable(page.number, unit, periods)
        for table_row in _stitch_labels(body, flags):
            cells = table_row.row.number_cells()
            if len(cells) != len(intervals):
                continue  # a row that does not line up with the columns is not data
            table_row.cells = [
                TableCell(i, cell, number, periods[i] if i < len(periods) else None)
                for i, (cell, number) in enumerate(cells)
            ]
            table.rows.append(table_row)
        if table.rows:
            tables.append(table)
    return tables
