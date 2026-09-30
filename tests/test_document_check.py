"""Tests for the printed-statement reader. Uses a tiny hand-made HTML file (made-up numbers)."""

from decimal import Decimal
from pathlib import Path

from src.document_check import (find_scale, find_value, header_years, normalize_label,
                                parse_numbers, pick_column, read_tables)

HTML = (Path(__file__).parent / "fixtures" / "mini_10k.htm").read_text()
TABLES = read_tables(HTML)


def test_normalize_label():
    assert normalize_label("Total shareholders’ equity (1)") == "total shareholders' equity"
    assert normalize_label("  Net sales: ") == "net sales"
    assert normalize_label("Profit 1") == "profit"


def test_parse_numbers_handles_dollar_parentheses_dash_and_percent():
    assert parse_numbers(["$", "1,000", "$", "900"]) == [1000, 900]
    assert parse_numbers(["(40", ")", "55"]) == [-40, 55]
    assert parse_numbers(["400", "—"]) == [400, 0]
    assert parse_numbers(["10", "%", "11", "%"]) == []


def test_header_years_reads_a_year_row_that_has_a_label():
    rows = [["Year Ended June 30,", "2026", "2025", "2024"], ["Revenue", "10", "9", "8"]]
    assert header_years(rows) == [2026, 2025, 2024]


def test_pick_column_uses_header_order_not_position():
    assert pick_column([1000, 900], [2024, 2023], 2024) == 1000   # newest first (Apple)
    assert pick_column([900, 1000], [2023, 2024], 2024) == 1000   # oldest first (Amazon)
    assert pick_column([1, 2, 3], [2024, 2023], 2024) is None     # doesn't line up: refuse


def test_scale_uses_first_unit_inside_the_bracket():
    assert find_scale("(In millions, except shares, which are reflected in thousands)") == "millions"
    assert find_scale("no bracket here") is None


def test_find_value_reads_the_right_year_column():
    found = find_value(TABLES, HTML, "revenue", 2024)
    assert found["status"] == "VALUE"
    assert found["printed"] == Decimal(1000)
    assert found["scale"] == "millions"


def test_find_value_negative_operating_income():
    assert find_value(TABLES, HTML, "operating_income", 2023)["printed"] == -40


def test_find_value_not_found_when_label_absent():
    assert find_value(TABLES, HTML, "gross_profit", 2024)["status"] == "NOT_FOUND"


def test_known_weakness_first_match_can_be_a_note_table():
    # The investee note comes first, so the reader takes ITS total liabilities (6), not the
    # balance sheet's (400). This is the weakness documented in docs/document_check_triage.md.
    found = find_value(TABLES, HTML, "total_liabilities", 2024)
    assert found["printed"] == 6
