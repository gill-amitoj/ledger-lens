"""Accounting and sanity checks on one company-year's selected values.

Each check takes `values` = {metric: value} for SELECTED metrics only, and returns
one result dict. If an input is missing, the check is SKIPPED (passed = None).
Checks never change the selected values; they only record what they found.
"""

from decimal import Decimal

RELATIVE_TOLERANCE = Decimal("0.001")  # 0.1% of total assets, for equality checks


def make_result(check_name, passed, expected=None, actual=None, difference=None,
                tolerance=None, message="", inputs=()):
    return {
        "check_name": check_name,
        "inputs": list(inputs),   # metrics this check looked at (used by confidence scoring)
        "passed": passed,
        "expected": expected,
        "actual": actual,
        "difference": difference,
        "tolerance": tolerance,
        "message": message,
    }


def skipped(check_name, values, needed):
    missing = [m for m in needed if values.get(m) is None]
    if missing:
        return make_result(check_name, None, message=f"SKIPPED: missing {', '.join(missing)}",
                           inputs=needed)
    return None


def check_balance_sheet(values, derived_metrics=()):
    """total_assets = total_liabilities + mezzanine equity (if any) + total_equity (INCLUDING NCI),
    within 0.1%.

    If total_liabilities was derived from LiabilitiesAndStockholdersEquity, this
    check only proves Assets = LiabilitiesAndStockholdersEquity; the message says so.
    """
    name = "balance_sheet_identity"
    skip = skipped(name, values, ["total_assets", "total_liabilities", "total_equity"])
    if skip:
        return skip

    expected = values["total_assets"]
    mezzanine = values.get("mezzanine_equity") or 0   # e.g. redeemable NCI, between L and E
    actual = values["total_liabilities"] + mezzanine + values["total_equity"]
    difference = actual - expected
    tolerance = abs(Decimal(expected)) * RELATIVE_TOLERANCE
    passed = abs(difference) <= tolerance
    parts = "liabilities + mezzanine equity + equity" if mezzanine else "liabilities + equity"
    message = (f"{parts} match assets" if passed
               else f"{parts} differ from assets by {difference:,}")
    if "total_liabilities" in derived_metrics:
        message += " (liabilities are derived, so this check is partly circular)"
    return make_result(name, passed, expected, actual, difference, tolerance, message,
                       inputs=["total_assets", "total_liabilities", "total_equity"])


def check_gross_profit(values):
    """revenue - cost_of_revenue = gross_profit, within 0.1% of revenue."""
    name = "gross_profit_identity"
    needed = ["revenue", "cost_of_revenue", "gross_profit"]
    skip = skipped(name, values, needed)
    if skip:
        return skip

    expected = values["gross_profit"]
    actual = values["revenue"] - values["cost_of_revenue"]
    difference = actual - expected
    tolerance = abs(Decimal(values["revenue"])) * RELATIVE_TOLERANCE
    passed = abs(difference) <= tolerance
    message = ("revenue - cost of revenue matches gross profit" if passed
               else f"revenue - cost of revenue differs from gross profit by {difference:,}")

    # Some companies subtract another cost line before gross profit (e.g. Altria's excise taxes).
    other = values.get("other_cost_of_revenue")
    if not passed and other:
        with_other = actual - other
        if abs(with_other - expected) <= tolerance:
            actual, difference, passed = with_other, with_other - expected, True
            message = f"revenue - cost of revenue - other cost of revenue ({other:,}) matches gross profit"
    return make_result(name, passed, expected, actual, difference, tolerance, message, inputs=needed)


def check_part_not_greater(part_metric, whole_metric, values):
    """A part can never exceed its whole, e.g. cash <= total_assets."""
    name = f"{part_metric}_le_{whole_metric}"
    skip = skipped(name, values, [part_metric, whole_metric])
    if skip:
        return skip

    part = values[part_metric]
    whole = values[whole_metric]
    passed = part <= whole
    message = (f"{part_metric} <= {whole_metric}" if passed
               else f"{part_metric} ({part:,}) is larger than {whole_metric} ({whole:,})")
    return make_result(name, passed, expected=whole, actual=part, difference=part - whole,
                       tolerance=0, message=message, inputs=[part_metric, whole_metric])


def check_positive(metric, values):
    """Sign sanity: some metrics must always be positive."""
    name = f"{metric}_positive"
    skip = skipped(name, values, [metric])
    if skip:
        return skip

    value = values[metric]
    passed = value > 0
    message = f"{metric} > 0" if passed else f"{metric} is {value:,} (expected > 0; sign error?)"
    return make_result(name, passed, actual=value, message=message, inputs=[metric])


def check_not_negative(metric, values):
    """Sign sanity for metrics that can be zero but never negative."""
    name = f"{metric}_not_negative"
    skip = skipped(name, values, [metric])
    if skip:
        return skip

    value = values[metric]
    passed = value >= 0
    message = f"{metric} >= 0" if passed else f"{metric} is {value:,} (can't be negative; sign error?)"
    return make_result(name, passed, actual=value, message=message, inputs=[metric])


CORE_METRICS = ["revenue", "net_income", "total_assets"]


def check_core_metrics_present(values):
    """Every public company reports these; if one is missing, the pipeline missed it.

    Never skipped. `inputs` lists only the MISSING metrics, so confidence scoring
    doesn't penalize the metrics that were found.
    """
    name = "core_metrics_present"
    missing = [m for m in CORE_METRICS if values.get(m) is None]
    if missing:
        return make_result(name, False, message=f"missing core metric(s): {', '.join(missing)}",
                           inputs=missing)
    return make_result(name, True, message="revenue, net_income, total_assets all selected")


def run_all_checks(values, derived_metrics=()):
    """Run every check for one company-year. Returns a list of result dicts."""
    return [
        check_balance_sheet(values, derived_metrics),
        check_gross_profit(values),
        check_part_not_greater("cash", "total_assets", values),
        check_part_not_greater("stockholders_equity", "total_assets", values),
        check_part_not_greater("operating_income", "revenue", values),
        check_positive("revenue", values),
        check_positive("total_assets", values),
        check_not_negative("cost_of_revenue", values),
        check_not_negative("total_liabilities", values),
        check_not_negative("cash", values),
        check_core_metrics_present(values),
    ]
