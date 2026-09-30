"""Tests for validation checks. All numbers are made up."""

from src.validation import (check_balance_sheet, check_part_not_greater, check_positive,
                        run_all_checks)

BALANCED = {"total_assets": 1000, "total_liabilities": 600, "total_equity": 400}


def test_balance_sheet_passes_when_equal():
    result = check_balance_sheet(BALANCED)
    assert result["passed"] is True
    assert result["difference"] == 0


def test_balance_sheet_passes_within_tolerance():
    # 0.1% of 1000 = 1.0, so being off by 1 still passes.
    result = check_balance_sheet({**BALANCED, "total_equity": 401})
    assert result["passed"] is True


def test_balance_sheet_fails_outside_tolerance():
    result = check_balance_sheet({**BALANCED, "total_equity": 450})
    assert result["passed"] is False
    assert result["difference"] == 50


def test_balance_sheet_skipped_when_input_missing():
    result = check_balance_sheet({"total_assets": 1000})
    assert result["passed"] is None
    assert result["message"] == "SKIPPED: missing total_liabilities, total_equity"


def test_part_not_greater_passes_and_fails():
    assert check_part_not_greater("cash", "total_assets", {"cash": 10, "total_assets": 100})["passed"] is True
    assert check_part_not_greater("cash", "total_assets", {"cash": 200, "total_assets": 100})["passed"] is False


def test_part_equal_to_whole_passes():
    assert check_part_not_greater("cash", "total_assets", {"cash": 100, "total_assets": 100})["passed"] is True


def test_negative_operating_income_is_fine():
    # A loss-making company: operating income is negative, still <= revenue.
    values = {"operating_income": -50, "revenue": 100}
    assert check_part_not_greater("operating_income", "revenue", values)["passed"] is True


def test_positive_check_catches_sign_error():
    assert check_positive("revenue", {"revenue": 100})["passed"] is True
    result = check_positive("revenue", {"revenue": -100})
    assert result["passed"] is False
    assert "sign error" in result["message"]


def test_run_all_checks_returns_every_check_even_with_no_values():
    results = run_all_checks({})
    assert len(results) == 6
    assert all(r["passed"] is None for r in results)


def test_balance_sheet_message_warns_when_liabilities_derived():
    result = check_balance_sheet(BALANCED, derived_metrics={"total_liabilities"})
    assert result["passed"] is True
    assert "partly circular" in result["message"]
