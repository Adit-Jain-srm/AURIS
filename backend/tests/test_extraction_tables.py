"""Rebuilding rows, cells and financial tables from word positions."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf
import pytest

from app.config import Settings
from app.extraction.context import DocumentContext
from app.extraction.pages import Word, rows_from_words
from app.extraction.tables import extract_statement_tables

SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
FONT = "helv"
SIZE = 9.0
# Right edges of four numeric columns, like the prospectus: ~48 pt apart.
COLS = [380.0, 428.0, 476.0, 524.0]


@dataclass
class Item:
    text: str
    x: float  # left edge, or right edge when right=True
    y: float
    right: bool = False


def build_pdf(items: list[Item]) -> bytes:
    """A one-page PDF with each item written in the order given (the content-stream order)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for item in items:
        x = item.x - pymupdf.get_text_length(item.text, FONT, SIZE) if item.right else item.x
        page.insert_text((x, item.y), item.text, fontname=FONT, fontsize=SIZE)
    data: bytes = doc.tobytes()
    return data


def data_rows(rows: list[tuple[str, list[str]]], top: float, step: float = 12.0) -> list[Item]:
    items: list[Item] = []
    for index, (label, values) in enumerate(rows):
        y = top + index * step
        items.append(Item(label, 50, y))
        items.extend(Item(v, COLS[i], y, right=True) for i, v in enumerate(values))
    return items


def context_for(data: bytes) -> DocumentContext:
    return DocumentContext.from_bytes(
        data, document_sha256="0" * 64, filename="t.pdf", settings=SETTINGS
    )


def profit_and_loss_pdf() -> bytes:
    header = [
        Item("Summary of restated consolidated statement of profit and loss", 50, 60),
        Item("(in Rs. million, unless otherwise stated)", 50, 72),
        Item("Particulars", 50, 90),
        # Stub column header (stacked), then a phrase spanning the three fiscal-year columns.
        Item("For the period", 330, 90),
        Item("ended June 30,", 330, 100),
        Item("2026", 345, 110),
        Item("For the year ended March 31,", 400, 90),
        Item("2026", 412, 100),
        Item("2025", 460, 100),
        Item("2024", 508, 100),
    ]
    rows = [
        ("Revenue from Operations", ["110.25", "1,234.56", "1,543.21", "1,421.37"]),
        ("Changes in Inventories", ["(610.32)", "119.69", "(106.98)", "66.55"]),
        ("Exceptional items", ["-", "-", "7.76", "4.05"]),
        (
            "Profit / (Loss) before exceptional and extraordinary items",
            ["(98.76)", "456.78", "789.01", "612.34"],
        ),
    ]
    items = header + data_rows(rows[:3], 130)
    # a wrapped label: numbers on the first line, "and tax" on the next
    y = 130 + 3 * 12
    items += [Item(rows[3][0], 50, y)]
    items += [Item(v, COLS[i], y, right=True) for i, v in enumerate(rows[3][1])]
    items += [Item("and tax", 50, y + 10)]
    items += data_rows(
        [("Restated Profit for the year, net of Tax", ["(65.43)", "234.50", "345.60", "321.09"])],
        y + 30,
    )
    return build_pdf(items)


def test_profit_and_loss_table_has_a_stub_then_three_fiscal_years() -> None:
    ctx = context_for(profit_and_loss_pdf())
    tables = extract_statement_tables(ctx.page(1))
    assert len(tables) == 1
    table = tables[0]
    assert [p.label if p else None for p in table.periods] == [
        "3M_to_2026-06-30",
        "FY2026",
        "FY2025",
        "FY2024",
    ]
    assert table.unit is not None and table.unit.unit.value == "INR_million"


def test_values_labels_negatives_and_nil_are_read_exactly() -> None:
    table = extract_statement_tables(context_for(profit_and_loss_pdf()).page(1))[0]
    by_label = {r.label: r for r in table.rows}
    revenue = by_label["Revenue from Operations"]
    assert [str(c.number.value) for c in revenue.cells] == [
        "110.25",
        "1234.56",
        "1543.21",
        "1421.37",
    ]
    inventories = by_label["Changes in Inventories"]
    assert [str(c.number.value) for c in inventories.cells] == [
        "-610.32",
        "119.69",
        "-106.98",
        "66.55",
    ]
    exceptional = by_label["Exceptional items"]
    assert [c.number.kind for c in exceptional.cells] == ["nil", "nil", "number", "number"]
    fy2026 = revenue.value_for("FY2026")
    assert fy2026 is not None and str(fy2026.number.value) == "1234.56"
    assert revenue.value_for("FY1999") is None


def test_wrapped_labels_are_joined() -> None:
    table = extract_statement_tables(context_for(profit_and_loss_pdf()).page(1))[0]
    labels = [r.label for r in table.rows]
    assert "Profit / (Loss) before exceptional and extraordinary items and tax" in labels
    assert "Restated Profit for the year, net of Tax" in labels
    assert not any(label == "and tax" for label in labels)


def test_cell_bounding_boxes_point_at_the_printed_figure() -> None:
    table = extract_statement_tables(context_for(profit_and_loss_pdf()).page(1))[0]
    revenue = next(r for r in table.rows if r.label == "Revenue from Operations")
    cell = revenue.value_for("FY2026")
    assert cell is not None
    _x0, y0, x1, y1 = cell.cell.bbox
    assert abs(x1 - COLS[1]) < 1.5  # right-aligned to the column edge
    assert y0 < 130 < y1 + 1


def balance_sheet_pdf() -> bytes:
    """'As at March 31,' is narrower than the three year columns it governs."""
    items = [
        Item("(in Rs. million)", 50, 72),
        Item("Particulars", 50, 90),
        Item("As at June 30,", 335, 90),
        Item("2026", 348, 100),
        Item("As at March 31,", 415, 90),  # centred over the last three years only
        Item("2026", 400, 100),
        Item("2025", 448, 100),
        Item("2024", 496, 100),
    ]
    items += data_rows(
        [
            ("Total Non-Current Assets", ["1,111.11", "1,222.22", "1,333.33", "1,444.44"]),
            ("Total Assets", ["2,111.11", "2,222.22", "2,333.33", "2,444.44"]),
        ],
        130,
    )
    return build_pdf(items)


def test_narrow_spanning_header_falls_back_to_pdf_reading_order() -> None:
    table = extract_statement_tables(context_for(balance_sheet_pdf()).page(1))[0]
    assert [p.label if p else None for p in table.periods] == [
        "AS_AT_2026-06-30",
        "AS_AT_2026-03-31",
        "AS_AT_2025-03-31",
        "AS_AT_2024-03-31",
    ]


def test_header_years_are_not_mistaken_for_data() -> None:
    ctx = context_for(profit_and_loss_pdf())
    table = extract_statement_tables(ctx.page(1))[0]
    assert all(row.label not in {"ended June 30,", "2026"} for row in table.rows)
    assert len(table.rows) == 5


def test_a_page_without_a_particulars_header_has_no_tables() -> None:
    pdf = build_pdf(data_rows([("Revenue from Operations", ["1.00", "2.00", "3.00", "4.00"])], 100))
    assert extract_statement_tables(context_for(pdf).page(1)) == []


def test_text_only_rows_between_data_do_not_become_rows() -> None:
    items = [
        Item("Particulars", 50, 90),
        Item("Fiscal 2026", 345, 90),
        Item("Fiscal 2025", 393, 90),
        Item("Fiscal 2024", 441, 90),
        Item("Fiscal 2023", 489, 90),
        Item("Expenses", 50, 110),
        *data_rows([("Finance Costs", ["1.00", "2.00", "3.00", "4.00"])], 122),
        Item("Tax expense", 50, 140),
        *data_rows([("Current tax", ["5.00", "6.00", "7.00", "8.00"])], 152),
    ]
    table = extract_statement_tables(context_for(build_pdf(items)).page(1))[0]
    assert [r.label for r in table.rows] == ["Finance Costs", "Current tax"]
    assert [p.label if p else None for p in table.periods] == [
        "FY2026",
        "FY2025",
        "FY2024",
        "FY2023",
    ]


# --------------------------------------------------------------------------- rows and cells


def test_rows_split_into_cells_at_wide_gaps_only() -> None:
    words = [
        Word("Revenue", (50, 100, 90, 110)),
        Word("from", (92.3, 100, 110, 110)),  # 2.3 pt apart: same cell
        Word("Operations", (112.4, 100, 170, 110)),
        Word("110.25", (300, 100, 335, 110)),  # 130 pt gap: new cell
        Word("1,234.56", (350, 100, 395, 110)),
    ]
    rows = rows_from_words(words, 1)
    assert len(rows) == 1
    assert [c.text for c in rows[0].cells] == ["Revenue from Operations", "110.25", "1,234.56"]
    assert rows[0].label == "Revenue from Operations"
    assert [n.raw for _c, n in rows[0].number_cells()] == ["110.25", "1,234.56"]


def test_words_on_slightly_different_baselines_share_a_row_but_next_lines_do_not() -> None:
    words = [
        Word("A", (50, 100, 60, 110)),
        Word("B", (70, 101, 80, 111)),  # 1 pt lower: same row
        Word("C", (50, 112, 60, 122)),  # next line
    ]
    rows = rows_from_words(words, 1)
    assert [r.text for r in rows] == ["A B", "C"]


@pytest.mark.parametrize("count", [0])
def test_empty_page_has_no_rows(count: int) -> None:
    assert rows_from_words([], 1) == []


def test_columns_that_would_share_a_period_are_left_unknown_not_guessed() -> None:
    from app.extraction.pages import Segment, rows_from_segments
    from app.extraction.tables import column_periods

    # One header phrase covers all four columns and offers no way to tell them apart.
    header = rows_from_segments([Segment("As at 2026", (300, 90, 530, 100), 0.99)], 1)
    intervals = [(350.0, 380.0), (398.0, 428.0), (446.0, 476.0), (494.0, 524.0)]
    periods = column_periods(header, intervals)
    assert all(p is None for p in periods)


def test_scanned_one_line_header_is_read_left_to_right() -> None:
    from app.extraction.pages import Segment, rows_from_segments
    from app.extraction.tables import column_periods

    header = rows_from_segments(
        [
            Segment("Fiscal 2026", (350, 90, 380, 100), 0.99),
            Segment("Fiscal 2025", (398, 90, 428, 100), 0.99),
        ],
        1,
    )
    periods = column_periods(header, [(350.0, 380.0), (398.0, 428.0)])
    assert [p.label if p else None for p in periods] == ["FY2026", "FY2025"]


def test_an_as_at_printed_once_over_one_column_governs_all_the_balance_sheet_dates() -> None:
    """Header "As at" sits over one column; the other columns carry only a date."""
    items = [
        Item("Particulars", 50, 100),
        Item("As at", 405, 100),
        Item("Sep", 358, 112),
        Item("Mar 31,", 399, 112),
        Item("Mar 31,", 447, 112),
        Item("Mar 31,", 495, 112),
        Item("30, 2026", 350, 124),
        Item("2026", 404, 124),
        Item("2025", 452, 124),
        Item("2024", 500, 124),
        *data_rows([("Total Assets", ["400.00", "300.00", "200.00", "100.00"])], top=140),
    ]
    tables = extract_statement_tables(context_for(build_pdf(items)).page(1))
    assert tables, "the table was not found"
    assert [p.label if p else None for p in tables[0].periods] == [
        "AS_AT_2026-09-30",
        "AS_AT_2026-03-31",
        "AS_AT_2025-03-31",
        "AS_AT_2024-03-31",
    ]
