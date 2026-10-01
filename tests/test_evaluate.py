"""Tests for evaluate.py. All numbers are made up; no database needed."""

from decimal import Decimal

import pytest

from src import evaluate
from src.evaluate import evaluate_row, load_ground_truth, parse_printed_value

MILLION = Decimal(1_000_000)
HEADER = ",".join(evaluate.KEY_COLUMNS + evaluate.LABEL_COLUMNS)


def gt(status="VALUE", printed="1,000", scale=MILLION, method="READ"):
    expected = parse_printed_value(printed) * scale if status == "VALUE" else None
    return {"gt_status": status, "expected_value": expected, "scale": scale, "label_method": method}


def fv(status="SELECTED", value=1_000_000_000, source_tag="Revenues", is_derived=False):
    return {"status": status, "value": value, "source_tag": source_tag, "is_derived": is_derived}


def candidate(value, tag="Revenues", reason=None):
    return {"value": value, "xbrl_tag": tag, "rejected_reason": reason}


# --- parsing ---

def test_parse_printed_value_formats():
    assert parse_printed_value("416,161") == 416161
    assert parse_printed_value("$ 5.5") == Decimal("5.5")
    assert parse_printed_value("(1,234)") == -1234
    assert parse_printed_value("-7") == -7
    with pytest.raises(ValueError):
        parse_printed_value("n/a")


def write_csv(tmp_path, lines):
    path = tmp_path / "gt.csv"
    path.write_text(HEADER + "\n" + "\n".join(lines) + "\n")
    return path


def test_load_counts_unlabeled_and_scales_values(tmp_path):
    path = write_csv(tmp_path, [
        'AAA,2024,revenue,2024-12-31,x,u,VALUE,"1,000",millions,READ,IS,',
        "AAA,2024,cash,2024-12-31,x,u,,,,,,",
        "AAA,2024,gross_profit,2024-12-31,x,u,not_reported,,,,,",
    ])
    labeled, unlabeled = load_ground_truth(path)
    assert unlabeled == 1
    assert labeled[0]["expected_value"] == 1_000_000_000
    assert labeled[1]["gt_status"] == "NOT_REPORTED"


def test_load_rejects_bad_rows_with_line_numbers(tmp_path):
    path = write_csv(tmp_path, [
        "AAA,2024,revenue,2024-12-31,x,u,VALUE,1000,,READ,,",
        "AAA,2024,cash,2024-12-31,x,u,MAYBE,,,,,",
    ])
    with pytest.raises(ValueError) as error:
        load_ground_truth(path)
    assert "line 2" in str(error.value) and "scale" in str(error.value)
    assert "line 3" in str(error.value) and "gt_status" in str(error.value)


def test_make_template_never_overwrites(tmp_path):
    path = tmp_path / "gt.csv"
    path.write_text("my labels")
    with pytest.raises(FileExistsError):
        evaluate.make_template(path)
    assert path.read_text() == "my labels"


# --- comparing ---

def test_exact_match_is_correct():
    result = evaluate_row(gt(), fv(), [])
    assert result["is_correct"] is True
    assert result["error_type"] is None


def test_within_half_a_printed_unit_is_rounding():
    result = evaluate_row(gt(), fv(value=1_000_400_000), [])
    assert result["is_correct"] is True
    assert result["error_type"] == "ROUNDING_DIFFERENCE"


def test_more_than_half_a_unit_is_wrong():
    result = evaluate_row(gt(), fv(value=1_000_600_000), [])
    assert result["is_correct"] is False
    assert result["error_type"] == "UNCLASSIFIED"


def test_sign_error():
    assert evaluate_row(gt(), fv(value=-1_000_000_000), [])["error_type"] == "SIGN_ERROR"


def test_unit_mismatch():
    assert evaluate_row(gt(), fv(value=1_000_000), [])["error_type"] == "UNIT_MISMATCH"


def test_period_mismatch_when_expected_matches_a_not_annual_candidate():
    candidates = [candidate(1_000_000_000, reason="NOT_ANNUAL")]
    assert evaluate_row(gt(), fv(value=250_000_000), candidates)["error_type"] == "PERIOD_MISMATCH"


def test_wrong_tag_when_expected_matches_another_tag():
    candidates = [candidate(1_000_000_000, tag="SalesRevenueNet")]
    assert evaluate_row(gt(), fv(value=900_000_000), candidates)["error_type"] == "WRONG_XBRL_TAG"


def test_restatement_when_expected_matches_later_filing():
    candidates = [candidate(1_000_000_000, reason="LATER_FILING")]
    assert evaluate_row(gt(), fv(value=900_000_000), candidates)["error_type"] == "RESTATEMENT"


def test_pipeline_missing_but_value_exists():
    result = evaluate_row(gt(), fv(status="MISSING", value=None), [])
    assert result["is_correct"] is False
    assert result["error_type"] == "MISSING_VALUE"


def test_ambiguous_with_expected_among_candidates_is_duplicate_fact():
    candidates = [candidate(1_000_000_000), candidate(1_100_000_000)]
    result = evaluate_row(gt(), fv(status="AMBIGUOUS", value=None), candidates)
    assert result["error_type"] == "DUPLICATE_FACT"


def test_not_reported_and_pipeline_missing_is_correct():
    assert evaluate_row(gt("NOT_REPORTED"), fv(status="MISSING", value=None), [])["is_correct"] is True


def test_not_applicable_must_match_status():
    assert evaluate_row(gt("NOT_APPLICABLE"), fv(status="NOT_APPLICABLE", value=None), [])["is_correct"] is True
    result = evaluate_row(gt("NOT_APPLICABLE"), fv(status="MISSING", value=None), [])
    assert result["is_correct"] is False
    assert result["error_type"] == "NOT_APPLICABLE"


# --- precision vs coverage ---

def test_precision_coverage_points():
    from src.evaluate import group_points, precision_coverage
    rows = [
        {"gt_status": "VALUE", "confidence": Decimal("1.0"), "is_correct": True},
        {"gt_status": "VALUE", "confidence": Decimal("1.0"), "is_correct": True},
        {"gt_status": "VALUE", "confidence": Decimal("0.8"), "is_correct": False},
        {"gt_status": "VALUE", "confidence": None, "is_correct": False},       # pipeline MISSING
        {"gt_status": "NOT_REPORTED", "confidence": None, "is_correct": True},  # not counted
    ]
    points = {p["threshold"]: p for p in precision_coverage(rows)}
    assert len(points) == 10  # 0.50 ... 0.95
    assert points[Decimal("0.80")]["coverage"] == 3 / 4 and points[Decimal("0.80")]["precision"] == 2 / 3
    assert points[Decimal("0.85")]["coverage"] == 2 / 4 and points[Decimal("0.85")]["precision"] == 1.0

    groups = group_points(precision_coverage(rows))
    assert [g["label"] for g in groups] == ["conf ≥ 0.50–0.80", "conf ≥ 0.85–0.95"]


def test_precision_is_none_when_nothing_approved():
    from src.evaluate import precision_coverage
    rows = [{"gt_status": "VALUE", "confidence": Decimal("0.6"), "is_correct": True}]
    point = [p for p in precision_coverage(rows) if p["threshold"] == Decimal("0.95")][0]
    assert point["answered"] == 0 and point["precision"] is None


# --- adjudicated accuracy ---

def test_wilson_interval():
    from src.evaluate import wilson_interval
    low, high = wilson_interval(259, 259)
    assert round(low, 4) == 0.9854 and round(high, 4) == 1.0
    low, high = wilson_interval(50, 100)
    assert round(low, 3) == 0.404 and round(high, 3) == 0.596
    assert wilson_interval(0, 0) is None


def test_adjudicated_accuracy_counts_only_matching_confirmed_values():
    from src.evaluate import adjudicated_accuracy

    def row(metric, is_correct, value):
        return {"gt_status": "VALUE", "pipeline_status": "SELECTED", "ticker": "AAA",
                "fiscal_year": 2024, "metric": metric, "is_correct": is_correct,
                "pipeline_value": value}

    rows = [row("revenue", True, 100), row("cash", False, 50), row("total_assets", False, 70),
            row("net_income", False, 10)]
    adjudications = {
        ("AAA", 2024, "cash"): {"verdict": "PIPELINE_CORRECT", "confirmed_value": "50"},
        ("AAA", 2024, "total_assets"): {"verdict": "PIPELINE_CORRECT", "confirmed_value": "99"},  # stale
    }
    adjudications[("AAA", 2024, "net_income")] = {"verdict": "PIPELINE_ERROR", "confirmed_value": "11"}
    correct, total, errors, fixed, unresolved, stale = adjudicated_accuracy(rows, adjudications)
    assert (correct, total) == (2, 4)
    assert errors == [("AAA", 2024, "net_income")] and fixed == []
    assert stale == [("AAA", 2024, "total_assets")]
    assert unresolved == [("AAA", 2024, "total_assets")]


def test_fixed_pipeline_error_counts_as_correct_and_is_listed():
    from src.evaluate import adjudicated_accuracy
    rows = [{"gt_status": "VALUE", "pipeline_status": "SELECTED", "ticker": "AAA", "fiscal_year": 2024,
             "metric": "cash", "is_correct": False, "pipeline_value": 4681}]
    adjudications = {("AAA", 2024, "cash"): {"verdict": "PIPELINE_ERROR", "confirmed_value": "4681"}}
    correct, total, errors, fixed, unresolved, stale = adjudicated_accuracy(rows, adjudications)
    assert (correct, total, errors, fixed) == (1, 1, [], [("AAA", 2024, "cash")])
