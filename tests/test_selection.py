"""Tests for companies, candidates and selection using the FakeCo fixture (made-up values)."""

import json
from pathlib import Path

import pytest

from src import companies
from src.candidates import LATER_FILING, NOT_10K, NOT_ANNUAL, AMENDMENT, list_candidates
from src.selection import AMBIGUOUS, MISSING, SELECTED, select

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
    # FY2023 net income: own 10-K says 100M, 10-K/A says 105M, FY2024 10-K says 110M.
    candidates = list_candidates(facts, filings[2023], "net_income", NET_INCOME)
    reasons = {c["value"]: c["rejected_reason"] for c in candidates}
    assert reasons == {100_000_000: None, 105_000_000: AMENDMENT, 110_000_000: LATER_FILING}

    result = select(candidates, NET_INCOME["tags"])
    assert result["status"] == SELECTED
    assert result["value"] == 100_000_000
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


def test_restatement_only_compares_same_tag():
    # Own 10-K: tag A = 100. Later 10-K: tag B = 5 (a different concept), tag A = 100.
    filing = {"accession_number": "own", "report_date": "2023-12-31"}
    config = {"type": "instant", "tags": ["A", "B"]}
    facts = {"facts": {"us-gaap": {
        "A": {"units": {"USD": [
            {"end": "2023-12-31", "val": 100, "accn": "own", "fy": 2023, "form": "10-K", "filed": "2024-02-01"},
            {"end": "2023-12-31", "val": 100, "accn": "later", "fy": 2024, "form": "10-K", "filed": "2025-02-01"},
        ]}},
        "B": {"units": {"USD": [
            {"end": "2023-12-31", "val": 5, "accn": "later", "fy": 2024, "form": "10-K", "filed": "2025-02-01"},
        ]}},
    }}}
    result = select(list_candidates(facts, filing, "m", config), config["tags"])
    assert result["value"] == 100
    assert result["possible_restatement"] is False


def test_not_applicable_status():
    from src.selection import NOT_APPLICABLE, not_applicable
    result = not_applicable([], "Not applicable to company type 'bank'")
    assert result["status"] == NOT_APPLICABLE
    assert result["value"] is None


def test_company_type_bank_by_sic_code():
    assert companies.company_type({"sic": "6021"}) == "bank"
    assert companies.company_type({"sic": "3571"}) == "standard"
    assert companies.company_type({}) == "standard"


def test_extra_filing_files_loaded_until_enough_10ks(facts):
    # Main file has only the FY2024 10-K; older 10-Ks are in two extra files.
    def block(forms, accns, dates):
        return {"form": forms, "accessionNumber": accns, "filingDate": dates, "reportDate": dates}

    submissions = {"filings": {
        "recent": block(["10-K"], ["0000000001-25-000001"], ["2024-12-31"]),
        "files": [{"name": "extra-001.json"}, {"name": "extra-002.json"}, {"name": "extra-003.json"}],
    }}
    extra = {
        "extra-001.json": block(["10-Q", "10-K"], ["q", "0000000001-24-000001"], ["2024-03-31", "2023-12-31"]),
        "extra-002.json": block(["10-K"], ["0000000001-23-000001"], ["2022-12-31"]),
    }
    fetched = []

    def fake_fetch(name):
        fetched.append(name)
        return extra[name]

    found = companies.find_last_n_10ks(submissions, facts, 3, fake_fetch)
    assert [f["fiscal_year"] for f in found] == [2024, 2023, 2022]
    assert fetched == ["extra-001.json", "extra-002.json"]  # stopped before extra-003


def test_explore_period_fiscal_year():
    from src.explore import period_fiscal_year
    ten_ks = [("2023-09-30", 2023), ("2024-09-28", 2024)]
    assert period_fiscal_year("2024-09-28", ten_ks) == 2024   # the 10-K's own period end
    assert period_fiscal_year("2023-12-30", ten_ks) == 2024   # Q1 of FY2024
    assert period_fiscal_year("2023-09-30", ten_ks) == 2023   # earliest 10-K's own end: known
    assert period_fiscal_year("2023-07-01", ten_ks) is None   # before the earliest 10-K: unknown
    assert period_fiscal_year("2024-12-28", ten_ks) == 2025   # after the latest 10-K: next year
    assert period_fiscal_year("2026-12-31", ten_ks) is None   # far beyond: unknown


def test_rejection_summary_counts_by_reason():
    from src.pipeline import rejection_summary
    candidates = [{"rejected_reason": None}, {"rejected_reason": "NOT_10K"},
                  {"rejected_reason": "NOT_10K"}, {"rejected_reason": "LATER_FILING"}]
    assert rejection_summary(candidates) == "4 candidates: 1 eligible, 1 LATER_FILING, 2 NOT_10K"
    assert rejection_summary([]) == "no candidates"


def test_status_cell_one_letter_per_year_newest_first():
    from src.pipeline import status_cell
    results = [
        {"fiscal_year": 2023, "status": "MISSING", "is_derived": False},
        {"fiscal_year": 2025, "status": "SELECTED", "is_derived": False},
        {"fiscal_year": 2024, "status": "SELECTED", "is_derived": True},
    ]
    assert status_cell(results) == "SDM"


def test_consistent_fiscal_year_labels_are_kept():
    filings = [{"fiscal_year": 2025, "report_date": "2026-02-01"},   # Home Depot style
               {"fiscal_year": 2024, "report_date": "2025-02-02"},
               {"fiscal_year": 2023, "report_date": "2024-01-28"}]
    fixed = companies.fix_fiscal_year_labels(filings)
    assert [f["fiscal_year"] for f in fixed] == [2025, 2024, 2023]
    assert all("fy_label_original" not in f for f in fixed)


def test_duplicate_fiscal_year_labels_are_relabeled_by_period_end():
    filings = [{"fiscal_year": 2025, "report_date": "2026-01-31"},   # Salesforce style
               {"fiscal_year": 2025, "report_date": "2025-01-31"},
               {"fiscal_year": 2024, "report_date": "2024-01-31"}]
    fixed = companies.fix_fiscal_year_labels(filings)
    assert [f["fiscal_year"] for f in fixed] == [2026, 2025, 2024]
    assert [f["fy_label_original"] for f in fixed] == [2025, 2025, 2024]


def test_skipped_fiscal_year_labels_are_relabeled_by_period_end():
    filings = [{"fiscal_year": 2026, "report_date": "2026-01-31"},   # CrowdStrike style
               {"fiscal_year": 2024, "report_date": "2025-01-31"},
               {"fiscal_year": 2023, "report_date": "2024-01-31"}]
    assert [f["fiscal_year"] for f in companies.fix_fiscal_year_labels(filings)] == [2026, 2025, 2024]


def test_company_type_insurer_by_sic_code():
    assert companies.company_type({"sic": "6331"}) == "insurer"
    assert companies.company_type({"sic": "6411"}) == "standard"   # insurance broker


def _facts(tag, rows):
    return {"facts": {"us-gaap": {tag: {"units": {"USD": rows}}}}}


def _row(val, accn, form, filed):
    return {"end": "2024-12-31", "val": val, "accn": accn, "fy": 2024, "form": form, "filed": filed}


def test_rounded_billion_fact_is_replaced_by_precise_value():
    # Like CoStar: own 10-K kept "$4.7 billion"; 10-Qs and the next 10-K report 4,681M.
    filing = {"accession_number": "own", "report_date": "2024-12-31"}
    config = {"type": "instant", "tags": ["Cash"]}
    facts = _facts("Cash", [_row(4_700_000_000, "own", "10-K", "2025-02-01"),
                            _row(4_681_000_000, "q1", "10-Q", "2025-05-01"),
                            _row(4_681_000_000, "later", "10-K", "2026-02-01")])
    result = select(list_candidates(facts, filing, "cash", config), config["tags"])
    assert result["value"] == 4_681_000_000
    assert result["precision_corrected"] is True
    assert result["possible_restatement"] is False


def test_rounding_only_difference_is_not_a_restatement():
    filing = {"accession_number": "own", "report_date": "2024-12-31"}
    config = {"type": "instant", "tags": ["Cash"]}
    facts = _facts("Cash", [_row(2_967_100_000, "own", "10-K", "2025-02-01"),
                            _row(2_967_000_000, "later", "10-K", "2026-02-01")])
    result = select(list_candidates(facts, filing, "cash", config), config["tags"])
    assert result["value"] == 2_967_100_000
    assert result["possible_restatement"] is False


def test_value_from_later_filing_when_own_10k_lacks_it():
    # Like Keysight FY2023 net income: only later 10-Ks report the period.
    filing = {"accession_number": "own", "report_date": "2024-12-31"}
    config = {"type": "instant", "tags": ["Cash"]}
    facts = _facts("Cash", [_row(1_057_000_000, "later2", "10-K", "2026-02-01"),
                            _row(1_057_000_000, "later1", "10-K", "2025-12-01")])
    from src.selection import select_from_later_filing
    candidates = list_candidates(facts, filing, "cash", config)
    assert select(candidates, config["tags"])["status"] == MISSING   # select() alone never uses later filings
    result = select_from_later_filing(candidates, config["tags"])
    assert result["status"] == SELECTED
    assert result["from_later_filing"] is True
    assert result["accession_number"] == "later1"   # the earliest later filing
