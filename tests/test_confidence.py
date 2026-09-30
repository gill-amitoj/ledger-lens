"""Tests for confidence scoring. No database needed."""

from decimal import Decimal

from src.confidence import describe, score
from src.selection import MISSING, SELECTED, empty_result


def selected(**flags):
    result = empty_result([], SELECTED)
    result.update({"value": 100, "source_tag": "Revenues"})
    result.update(flags)
    return result


def test_clean_value_scores_one():
    confidence, reasons = score(selected(), [], [])
    assert confidence == Decimal("1.0")
    assert reasons == []


def test_penalties_add_up():
    result = selected(is_derived=True, possible_restatement=True)
    confidence, reasons = score(result, [], ["balance_sheet_identity"])
    assert confidence == Decimal("0.1")  # 1.0 - 0.4 - 0.3 - 0.2
    assert reasons == ["failed_check", "possible_restatement", "derived"]


def test_floor_at_zero():
    result = selected(is_derived=True, possible_restatement=True, other_tag_disagrees=True)
    confidence, _ = score(result, [], ["some_check"])
    assert confidence == Decimal("0.0")


def test_only_listed_fallback_tags_are_penalized():
    standard = selected(source_tag="RevenueFromContractWithCustomerExcludingAssessedTax")
    assert score(standard, ["SubstituteTag"], [])[0] == Decimal("1.0")
    substitute = selected(source_tag="SubstituteTag")
    assert score(substitute, ["SubstituteTag"], [])[0] == Decimal("0.9")


def test_non_selected_has_no_score():
    assert score(empty_result([], MISSING), [], []) == (None, [])


def test_describe_lists_penalties_and_failed_checks():
    text = describe(Decimal("0.6"), ["failed_check"], ["cash_le_total_assets"])
    assert text == "CONFIDENCE 0.6: failed_check [cash_le_total_assets] (-0.4)"


def test_decision_approve_review():
    from src.confidence import decision
    assert decision("SELECTED", Decimal("0.8")) == "APPROVE"
    assert decision("SELECTED", Decimal("0.7")) == "REVIEW"
    assert decision("AMBIGUOUS", None) == "REVIEW"
    assert decision("MISSING", None) is None
