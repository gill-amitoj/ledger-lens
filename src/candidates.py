"""List every candidate fact for (company, 10-K, metric) and mark why each is rejected."""

from datetime import date

ANNUAL_MIN_DAYS = 350
ANNUAL_MAX_DAYS = 380

# Rejection reasons. A candidate with rejected_reason None is eligible for selection.
NOT_10K = "NOT_10K"            # came from a 10-Q, 8-K, etc.
AMENDMENT = "AMENDMENT"        # came from a 10-K/A (ignored in this version)
NOT_ANNUAL = "NOT_ANNUAL"      # duration is not ~1 year (quarter, YTD, ...)
LATER_FILING = "LATER_FILING"  # same period, but from a different 10-K than the year's own


def duration_days(start, end):
    """end - start in days, or None for an instant fact."""
    if not start:
        return None
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def rejection_reason(fact, filing, metric_type):
    """Why this fact can't be the answer for this filing's metric, or None if it can."""
    if fact["form"] == "10-K/A":
        return AMENDMENT
    if fact["form"] != "10-K":
        return NOT_10K
    if metric_type == "duration":
        days = duration_days(fact.get("start"), fact["end"])
        if days is None or not (ANNUAL_MIN_DAYS <= days <= ANNUAL_MAX_DAYS):
            return NOT_ANNUAL
    if fact["accn"] != filing["accession_number"]:
        return LATER_FILING
    return None


def list_candidates(facts, filing, metric_name, metric_config):
    """All USD facts, across the metric's tags, whose end date equals the 10-K's report date.

    Facts are matched on the period END date, never on the 'fy' field.
    """
    us_gaap = facts["facts"].get("us-gaap", {})
    candidates = []
    for tag in metric_config["tags"]:
        rows = us_gaap.get(tag, {}).get("units", {}).get("USD", [])
        for fact in rows:
            if fact["end"] != filing["report_date"]:
                continue
            candidates.append({
                "metric": metric_name,
                "xbrl_tag": tag,
                "value": fact["val"],
                "unit": "USD",
                "period_start": fact.get("start"),
                "period_end": fact["end"],
                "days": duration_days(fact.get("start"), fact["end"]),
                "form": fact["form"],
                "accession_number": fact["accn"],
                "filed_date": fact["filed"],
                "fy": fact.get("fy"),
                "rejected_reason": rejection_reason(fact, filing, metric_config["type"]),
            })
    return candidates
