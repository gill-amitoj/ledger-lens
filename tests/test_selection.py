"""Tests for companies, candidates and selection using the FakeCo fixture (made-up values)."""

import json
from pathlib import Path

import pytest

import companies
from candidates import LATER_FILING, NOT_10K, NOT_ANNUAL, AMENDMENT, list_candidates
from selection import AMBIGUOUS, MISSING, SELECTED, select

FIXTURES = Path(__file__).parent / "fixtures"

REVENUE = {"type": "duration", "tags": ["RevenueFromContractWithCustomerExcludingAssessedTax",
                                        "Revenues", "SalesRevenueNet"]}
NET_INCOME = {"type": "duration", "tags": ["NetIncomeLoss"]}
OPERATING_INCOME = {"type": "duration", "tags": ["OperatingIncomeLoss"]}
ASSETS = {"type": "instant", "tags": ["Assets"]}
CASH = {"type": "instant", "tags": ["CashAndCashEquivalentsAtCarryingValue"]}


@pytest.fixture
def facts():
    return json.loads((FIXTURES / "fakeco_companyfacts.json").read_text())


@pytest.fixture
def filings(facts):
    submissions = json.loads((FIXTURES / "fakeco_submissions.json").read_text())
    return {f["fiscal_year"]: f for f in companies.list_10k_filings(submissions, facts)}


def run(facts, filing, config):
    return select(list_candidates(facts, filing, "m", config), config["tags"])


def test_10k_list_skips_amendments_and_10q_and_labels_fiscal_year(facts):
    submissions = json.loads((FIXTURES / "fakeco_submissions.json").read_text())
    filings = companies.list_10k_filings(submissions, facts)
    assert [f["fiscal_year"] for f in filings] == [2024, 2023, 2022]
    assert [f["report_date"] for f in filings] == ["2024-12-31", "2023-12-31", "2022-12-31"]


def test_fy_trap_picks_period_matching_report_date(facts, filings):
    # The FY2024 10-K has three revenue facts labelled fy=2024 (FY2024, FY2023, Q4).
    result = run(facts, filings[2024], REVENUE)
    assert result["status"] == SELECTED
    assert result["value"] == 1000
    assert result["period_end"] == "2024-12-31"


def test_quarter_inside_10k_is_rejected_as_not_annual(facts, filings):
    candidates = list_candidates(facts, filings[2024], "revenue", REVENUE)
    q4 = [c for c in candidates if c["value"] == 300]
    assert q4[0]["rejected_reason"] == NOT_ANNUAL


def test_10q_fact_is_rejected(facts):
    fake_filing = {"accession_number": "x", "report_date": "2024-03-31"}
    candidates = list_candidates(facts, fake_filing, "revenue", REVENUE)
    assert [c["rejected_reason"] for c in candidates] == [NOT_10K]


def test_first_tag_in_priority_wins_and_other_tag_is_noted(facts, filings):
    # FY2024: RevenueFromContract... = 1000, Revenues = 1010.
    result = run(facts, filings[2024], REVENUE)
    assert result["source_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert "lower-priority tags report different value(s) [1010]" in result["selection_reason"]


def test_falls_back_to_second_tag(facts, filings):
    # SalesRevenueNet has no facts at all, so selection falls back to Revenues.
    config = {"type": "duration", "tags": ["SalesRevenueNet", "Revenues"]}
    result = run(facts, filings[2022], config)
    assert result["status"] == SELECTED
    assert result["source_tag"] == "Revenues"


def test_prefers_own_10k_and_flags_restatement(facts, filings):
    # FY2023 net income: own 10-K says 100, 10-K/A says 105, FY2024 10-K says 110.
    candidates = list_candidates(facts, filings[2023], "net_income", NET_INCOME)
    reasons = {c["value"]: c["rejected_reason"] for c in candidates}
    assert reasons == {100: None, 105: AMENDMENT, 110: LATER_FILING}

    result = select(candidates, NET_INCOME["tags"])
    assert result["status"] == SELECTED
    assert result["value"] == 100
    assert result["possible_restatement"] is True
    assert "POSSIBLE RESTATEMENT" in result["selection_reason"]


def test_same_value_in_later_filing_is_not_a_restatement(facts, filings):
    result = run(facts, filings[2023], ASSETS)
    assert result["value"] == 4500
    assert result["possible_restatement"] is False


def test_two_values_for_same_tag_is_ambiguous(facts, filings):
    result = run(facts, filings[2024], OPERATING_INCOME)
    assert result["status"] == AMBIGUOUS
    assert result["value"] is None


def test_missing_when_tag_not_reported(facts, filings):
    result = run(facts, filings[2024], CASH)
    assert result["status"] == MISSING
    assert result["candidate_count"] == 0


def test_instant_metric_uses_end_date_only(facts, filings):
    result = run(facts, filings[2024], ASSETS)
    assert result["status"] == SELECTED
    assert result["value"] == 5000
    assert result["period_start"] is None
