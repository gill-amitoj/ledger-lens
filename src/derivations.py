"""Fill some MISSING metrics from other reported values, always marked is_derived.

Rules (see docs/decisions.md):
1. Equity without NCI: if the company reports no noncontrolling interest (NCI)
   for the period, total_equity and stockholders_equity are the same number,
   so a missing one is filled from the other. If NCI IS reported, they differ
   and the missing one stays MISSING.
2. Liabilities: if Liabilities is not reported,
   total_liabilities = LiabilitiesAndStockholdersEquity - total_equity (incl. NCI).
"""

from src.selection import MISSING, SELECTED

# Extra facts needed only for derivations. They go through the same candidate
# listing and selection rules as the real metrics.
HELPERS = {
    "liabilities_and_equity": {"type": "instant", "tags": ["LiabilitiesAndStockholdersEquity"]},
    "noncontrolling_interest": {"type": "instant", "tags": ["MinorityInterest"]},
}


def derived(missing_result, value, source, period_end, accession_number, reason):
    """A SELECTED, is_derived result that keeps the original candidate_count."""
    return {
        **missing_result,
        "status": SELECTED,
        "value": value,
        "unit": "USD",
        "source_tag": source,
        "period_start": None,
        "period_end": period_end,
        "accession_number": accession_number,
        "is_derived": True,
        "selection_reason": "DERIVED: " + reason,
    }


def derive_equity(year, helpers):
    """Rule 1: fill total_equity <-> stockholders_equity when there is no NCI."""
    total, parent = year["total_equity"], year["stockholders_equity"]
    nci = helpers["noncontrolling_interest"]

    if nci["status"] != MISSING:
        note = "; not derived: noncontrolling interest is reported, so the two equities differ"
        for metric in ("total_equity", "stockholders_equity"):
            if year[metric]["status"] == MISSING:
                year[metric]["selection_reason"] += note
        return

    if total["status"] == MISSING and parent["status"] == SELECTED:
        year["total_equity"] = derived(
            total, parent["value"], "StockholdersEquity", parent["period_end"],
            parent["accession_number"],
            f"no noncontrolling interest reported, so total equity = stockholders' equity ({parent['value']:,})")
    elif parent["status"] == MISSING and total["status"] == SELECTED:
        year["stockholders_equity"] = derived(
            parent, total["value"], total["source_tag"], total["period_end"],
            total["accession_number"],
            f"no noncontrolling interest reported, so stockholders' equity = total equity ({total['value']:,})")


def derive_liabilities(year, helpers):
    """Rule 2: total_liabilities = LiabilitiesAndStockholdersEquity - total_equity."""
    liabilities = year["total_liabilities"]
    if liabilities["status"] != MISSING:
        return

    total_le = helpers["liabilities_and_equity"]
    equity = year["total_equity"]
    if total_le["status"] != SELECTED or equity["status"] != SELECTED:
        liabilities["selection_reason"] += ("; cannot derive: needs LiabilitiesAndStockholdersEquity "
                                            "and total_equity")
        return

    value = total_le["value"] - equity["value"]
    year["total_liabilities"] = derived(
        liabilities, value, f"LiabilitiesAndStockholdersEquity - {equity['source_tag']}",
        total_le["period_end"], total_le["accession_number"],
        f"total liabilities = LiabilitiesAndStockholdersEquity ({total_le['value']:,}) "
        f"- total equity ({equity['value']:,})")


def apply_derivations(year, helpers):
    """year: {metric: result} for one company-year, updated in place.

    Equity first, because derived liabilities may need a derived total_equity.
    """
    derive_equity(year, helpers)
    derive_liabilities(year, helpers)
