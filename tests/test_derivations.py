"""Tests for derivations. All numbers are made up."""

from src.derivations import apply_derivations
from src.selection import MISSING, SELECTED, empty_result


def selected(value, tag="Tag"):
    result = empty_result([], SELECTED)
    result.update({"value": value, "unit": "USD", "source_tag": tag,
                   "period_end": "2024-12-31", "accession_number": "own"})
    return result


def missing():
    return empty_result([], MISSING, "No candidate.")


def year_with(total_liabilities, total_equity, stockholders_equity):
    return {"total_liabilities": total_liabilities, "total_equity": total_equity,
            "stockholders_equity": stockholders_equity}


def helpers_with(liabilities_and_equity=None, nci=None):
    return {
        "liabilities_and_equity": selected(liabilities_and_equity) if liabilities_and_equity else missing(),
        "noncontrolling_interest": selected(nci) if nci else missing(),
    }


def test_total_equity_filled_from_stockholders_equity_when_no_nci():
    year = year_with(selected(600), missing(), selected(400, "StockholdersEquity"))
    apply_derivations(year, helpers_with())
    assert year["total_equity"]["status"] == SELECTED
    assert year["total_equity"]["value"] == 400
    assert year["total_equity"]["is_derived"] is True
    assert year["total_equity"]["selection_reason"].startswith("DERIVED:")


def test_stockholders_equity_filled_from_total_equity_when_no_nci():
    year = year_with(selected(600), selected(400), missing())
    apply_derivations(year, helpers_with())
    assert year["stockholders_equity"]["value"] == 400
    assert year["stockholders_equity"]["is_derived"] is True


def test_equity_not_derived_when_nci_reported():
    year = year_with(selected(600), selected(400), missing())
    apply_derivations(year, helpers_with(nci=10))
    assert year["stockholders_equity"]["status"] == MISSING
    assert "noncontrolling interest is reported" in year["stockholders_equity"]["selection_reason"]


def test_liabilities_derived_from_total_liabilities_and_equity():
    year = year_with(missing(), selected(400), selected(390))
    apply_derivations(year, helpers_with(liabilities_and_equity=1000, nci=10))
    assert year["total_liabilities"]["value"] == 600
    assert year["total_liabilities"]["is_derived"] is True


def test_chain_equity_then_liabilities():
    # Like AMZN: no Liabilities, no NCI tag. total_equity is derived first, then liabilities.
    year = year_with(missing(), missing(), selected(400))
    apply_derivations(year, helpers_with(liabilities_and_equity=1000))
    assert year["total_equity"]["value"] == 400
    assert year["total_liabilities"]["value"] == 600


def test_liabilities_stay_missing_without_inputs():
    year = year_with(missing(), selected(400), selected(400))
    apply_derivations(year, helpers_with())
    assert year["total_liabilities"]["status"] == MISSING
    assert "cannot derive" in year["total_liabilities"]["selection_reason"]


def test_reported_liabilities_are_not_overwritten():
    year = year_with(selected(555), selected(400), selected(400))
    apply_derivations(year, helpers_with(liabilities_and_equity=1000))
    assert year["total_liabilities"]["value"] == 555
    assert year["total_liabilities"]["is_derived"] is False


def test_nci_reported_as_zero_counts_as_no_nci():
    # Like CAT FY2025: NCI tagged as 0, so parent equity = total equity.
    year = year_with(selected(600), selected(400), missing())
    helpers = helpers_with()
    helpers["noncontrolling_interest"] = selected(0)
    apply_derivations(year, helpers)
    assert year["stockholders_equity"]["status"] == SELECTED
    assert year["stockholders_equity"]["value"] == 400
    assert year["stockholders_equity"]["is_derived"] is True


def test_derived_liabilities_exclude_mezzanine_equity():
    # Like Bunge: total "liabilities, redeemable NCI and equity" 1000, equity 400, redeemable NCI 53.
    year = year_with(missing(), selected(400), selected(400))
    helpers = helpers_with(liabilities_and_equity=1000)
    helpers["mezzanine_equity"] = selected(53)
    apply_derivations(year, helpers)
    assert year["total_liabilities"]["value"] == 547
    assert "mezzanine" in year["total_liabilities"]["selection_reason"]
