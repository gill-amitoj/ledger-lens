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


def test_run_all_checks_with_no_values_skips_all_but_core_check():
    results = {r["check_name"]: r["passed"] for r in run_all_checks({})}
    assert len(results) == 11
    assert results.pop("core_metrics_present") is False
    assert all(passed is None for passed in results.values())


def test_balance_sheet_message_warns_when_liabilities_derived():
    result = check_balance_sheet(BALANCED, derived_metrics={"total_liabilities"})
    assert result["passed"] is True
    assert "partly circular" in result["message"]


# --- cases from tests/fixtures/validation_cases.json ---

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
CASES = json.loads((FIXTURES / "validation_cases.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_case(case):
    results = {r["check_name"]: r["passed"] for r in run_all_checks(case["values"])}
    for check_name, expected in case["expect"].items():
        assert results[check_name] is expected, f"{check_name}: expected {expected}, got {results[check_name]}"


# --- end to end: BadCo's planted errors go through the real selection code ---

def test_badco_planted_errors_are_caught():
    from src import companies, pipeline

    facts = json.loads((FIXTURES / "badco_companyfacts.json").read_text())
    submissions = json.loads((FIXTURES / "badco_submissions.json").read_text())
    filing = companies.list_10k_filings(submissions, facts)[0]
    year, _helpers = pipeline.select_year(facts, filing, pipeline.load_yaml("metrics.yaml"), "standard", {})

    values = {m: r["value"] for m, r in year.items() if r["status"] == "SELECTED"}
    derived = {m for m, r in year.items() if r["is_derived"]}
    results = {r["check_name"]: r["passed"] for r in run_all_checks(values, derived)}

    # The three planted errors fail...
    assert results["balance_sheet_identity"] is False    # 80 + 10 != 100
    assert results["gross_profit_identity"] is False     # 100 - 60 != 50
    assert results["cash_not_negative"] is False         # cash = -5
    # ...and everything else passes.
    for name in ["cash_le_total_assets", "stockholders_equity_le_total_assets",
                 "operating_income_le_revenue", "revenue_positive", "total_assets_positive",
                 "cost_of_revenue_not_negative", "total_liabilities_not_negative",
                 "core_metrics_present"]:
        assert results[name] is True, name


def test_balance_sheet_includes_mezzanine_equity():
    # Like Prudential: assets 100 = liabilities 80 + mezzanine 5 + equity 15.
    values = {"total_assets": 100, "total_liabilities": 80, "total_equity": 15, "mezzanine_equity": 5}
    result = check_balance_sheet(values)
    assert result["passed"] is True
    assert "mezzanine" in result["message"]


def test_gross_profit_with_other_cost_line():
    # Like Altria: revenue 100 - cost of sales 30 - excise taxes 20 = gross profit 50.
    values = {"revenue": 100, "cost_of_revenue": 30, "gross_profit": 50, "other_cost_of_revenue": 20}
    from src.validation import check_gross_profit
    result = check_gross_profit(values)
    assert result["passed"] is True
    assert "other cost of revenue" in result["message"]
