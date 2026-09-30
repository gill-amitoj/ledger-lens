"""Compare the pipeline's values with the hand-labeled ground truth.

The ground truth lives in data/ground_truth.csv and is filled in BY HAND from
the 10-K documents. This code only creates the empty template and reads it.

Usage:
    python src/evaluate.py --make-template    # create the empty CSV (never overwrites)
    python src/evaluate.py                    # evaluate labeled rows, save + print report
"""

import argparse
import csv
import logging
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
import yaml
from psycopg.rows import dict_row

import db

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = ROOT / "data" / "ground_truth.csv"
METRICS_PATH = ROOT / "config" / "metrics.yaml"

KEY_COLUMNS = ["ticker", "fiscal_year", "metric", "period_end", "source_accession", "filing_url"]
LABEL_COLUMNS = ["gt_status", "value_as_printed", "scale", "label_method", "source_location", "notes"]

GT_STATUSES = {"VALUE", "NOT_REPORTED", "NOT_APPLICABLE"}
LABEL_METHODS = {"READ", "COMPUTED"}
SCALES = {"units": Decimal(1), "thousands": Decimal(1_000),
          "millions": Decimal(1_000_000), "billions": Decimal(1_000_000_000)}


# ---------- template ----------

def make_template(path=GROUND_TRUTH_PATH):
    """Write the empty ground-truth CSV: keys only, label columns blank.

    Blind by design: it does NOT include the pipeline's values or statuses.
    Refuses to overwrite an existing file so hand-entered labels can't be lost.
    """
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"{path} already exists; not overwriting your labels.")

    with open(METRICS_PATH) as f:
        metric_order = list(yaml.safe_load(f))
    with db.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT c.cik, c.ticker, v.fiscal_year, v.metric, f.report_date, f.accession_number
            FROM financial_values v
            JOIN companies c ON c.id = v.company_id
            JOIN filings f ON f.id = v.filing_id
            """
        ).fetchall()
    if not rows:
        raise RuntimeError("financial_values is empty; run the pipeline first.")

    rows.sort(key=lambda r: (r["ticker"], -r["fiscal_year"], metric_order.index(r["metric"])))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=KEY_COLUMNS + LABEL_COLUMNS)
        writer.writeheader()
        for r in rows:
            accn = r["accession_number"]
            writer.writerow({
                "ticker": r["ticker"],
                "fiscal_year": r["fiscal_year"],
                "metric": r["metric"],
                "period_end": r["report_date"],
                "source_accession": accn,
                "filing_url": f"https://www.sec.gov/Archives/edgar/data/{r['cik']}/{accn.replace('-', '')}/",
            })
    logger.info("Wrote %d template rows to %s", len(rows), path)


# ---------- reading the labels ----------

def parse_printed_value(text):
    """'416,161' -> 416161, '(1,234)' -> -1234, '$ 5.5' -> 5.5. Raises ValueError if unreadable."""
    cleaned = text.strip().replace(",", "").replace("$", "").replace(" ", "")
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    cleaned = cleaned.strip("()")
    if cleaned.startswith("-"):
        negative, cleaned = True, cleaned[1:]
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"can't read value {text!r}")
    return -value if negative else value


def load_ground_truth(path=GROUND_TRUTH_PATH):
    """Return (labeled rows, number of unlabeled rows). Stops with a clear error on bad rows."""
    labeled, unlabeled, problems = [], 0, []
    with open(path, newline="") as f:
        for line_number, row in enumerate(csv.DictReader(f), start=2):
            status = (row.get("gt_status") or "").strip().upper()
            if not status:
                unlabeled += 1
                continue
            item = {"ticker": row["ticker"], "fiscal_year": int(row["fiscal_year"]),
                    "metric": row["metric"], "gt_status": status,
                    "label_method": (row.get("label_method") or "").strip().upper() or None,
                    "expected_value": None, "scale": None}
            where = f"line {line_number} ({row['ticker']} FY{row['fiscal_year']} {row['metric']})"

            if status not in GT_STATUSES:
                problems.append(f"{where}: gt_status must be one of {sorted(GT_STATUSES)}")
            elif status == "VALUE":
                scale_name = (row.get("scale") or "").strip().lower()
                if scale_name not in SCALES:
                    problems.append(f"{where}: scale must be one of {list(SCALES)}")
                elif item["label_method"] not in LABEL_METHODS:
                    problems.append(f"{where}: label_method must be READ or COMPUTED")
                else:
                    try:
                        item["scale"] = SCALES[scale_name]
                        item["expected_value"] = parse_printed_value(row["value_as_printed"]) * item["scale"]
                    except ValueError as error:
                        problems.append(f"{where}: {error}")
            labeled.append(item)

    if problems:
        raise ValueError("Fix these rows in the ground-truth CSV:\n  " + "\n  ".join(problems))
    return labeled, unlabeled


# ---------- comparing one row ----------

def close(a, b, tolerance):
    return a is not None and b is not None and abs(Decimal(a) - Decimal(b)) <= tolerance


def classify_value_error(expected, fv, candidates, tolerance):
    """Best guess at WHY a selected value is wrong. Clear evidence only, else UNCLASSIFIED."""
    actual = Decimal(fv["value"])
    if close(actual, -expected, tolerance):
        return "SIGN_ERROR"
    if close(actual, expected * 1000, tolerance * 1000) or close(actual * 1000, expected, tolerance):
        return "UNIT_MISMATCH"
    matches = [c for c in candidates if close(c["value"], expected, tolerance)]
    if any(c["rejected_reason"] == "NOT_ANNUAL" for c in matches):
        return "PERIOD_MISMATCH"
    if any(c["xbrl_tag"] != fv["source_tag"] for c in matches):
        return "WRONG_XBRL_TAG"
    if any(c["rejected_reason"] in ("LATER_FILING", "AMENDMENT") for c in matches):
        return "RESTATEMENT"
    return "UNCLASSIFIED"


def evaluate_row(gt, fv, candidates):
    """Compare one labeled row with the pipeline's financial_values row.

    gt: from load_ground_truth. fv: dict with status, value, source_tag, is_derived.
    candidates: that company-year-metric's candidates (for error classification).
    """
    result = {"expected_value": gt["expected_value"], "difference": None,
              "relative_error": None, "is_correct": False, "error_type": None}
    status = fv["status"]

    if gt["gt_status"] == "NOT_APPLICABLE":
        result["is_correct"] = status == "NOT_APPLICABLE"
        result["error_type"] = None if result["is_correct"] else "NOT_APPLICABLE"
        return result

    if gt["gt_status"] == "NOT_REPORTED":
        result["is_correct"] = status in ("MISSING", "NOT_APPLICABLE")
        result["error_type"] = None if result["is_correct"] else "UNCLASSIFIED"
        return result

    # gt_status == VALUE
    expected = gt["expected_value"]
    tolerance = gt["scale"] / 2  # half a printed unit = display rounding
    if status != "SELECTED":
        if status == "AMBIGUOUS" and any(close(c["value"], expected, tolerance) for c in candidates):
            result["error_type"] = "DUPLICATE_FACT"
        elif status == "NOT_APPLICABLE":
            result["error_type"] = "NOT_APPLICABLE"
        else:
            result["error_type"] = "MISSING_VALUE"
        return result

    difference = Decimal(fv["value"]) - expected
    result["difference"] = difference
    if expected != 0:
        result["relative_error"] = abs(difference) / abs(expected)
    if abs(difference) <= tolerance:
        result["is_correct"] = True
        result["error_type"] = "ROUNDING_DIFFERENCE" if difference != 0 else None
    else:
        result["error_type"] = classify_value_error(expected, fv, candidates, tolerance)
    return result


# ---------- running + report ----------

def evaluate(path=GROUND_TRUTH_PATH):
    labeled, unlabeled = load_ground_truth(path)
    with db.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        values = {(r["ticker"], r["fiscal_year"], r["metric"]): r for r in cur.execute(
            """
            SELECT v.id, v.company_id, c.ticker, v.fiscal_year, v.metric, v.status, v.value,
                   v.source_tag, v.is_derived
            FROM financial_values v JOIN companies c ON c.id = v.company_id
            """).fetchall()}
        candidates = {}
        for c in cur.execute("SELECT company_id, fiscal_year, metric, xbrl_tag, value, rejected_reason "
                             "FROM candidates").fetchall():
            candidates.setdefault((c["company_id"], c["fiscal_year"], c["metric"]), []).append(c)

        rows = []
        for gt in labeled:
            fv = values.get((gt["ticker"], gt["fiscal_year"], gt["metric"]))
            if fv is None:
                logger.warning("No pipeline value for %s FY%s %s; run the pipeline",
                               gt["ticker"], gt["fiscal_year"], gt["metric"])
                continue
            outcome = evaluate_row(gt, fv, candidates.get((fv["company_id"], fv["fiscal_year"], fv["metric"]), []))
            rows.append({**gt, **outcome, "financial_value_id": fv["id"],
                         "pipeline_status": fv["status"], "pipeline_value": fv["value"],
                         "is_derived": fv["is_derived"]})

        conn.execute("DELETE FROM ground_truth_results")
        cur.executemany(
            """
            INSERT INTO ground_truth_results (financial_value_id, gt_status, label_method,
                expected_value, difference, relative_error, is_correct, error_type)
            VALUES (%(financial_value_id)s, %(gt_status)s, %(label_method)s, %(expected_value)s,
                    %(difference)s, %(relative_error)s, %(is_correct)s, %(error_type)s)
            """, rows)

    print_report(rows, unlabeled)


def print_report(rows, unlabeled):
    print(f"Labeled rows: {len(rows)}   Unlabeled rows: {unlabeled}")
    if not rows:
        print("Nothing to evaluate yet. Fill in gt_status (and value) in data/ground_truth.csv.")
        return
    df = pd.DataFrame(rows)

    has_value = df[df["gt_status"] == "VALUE"]
    selected = has_value[has_value["pipeline_status"] == "SELECTED"]
    print(f"\nAccuracy on selected values : {selected['is_correct'].sum()}/{len(selected)}"
          + (f" = {selected['is_correct'].mean():.1%}" if len(selected) else ""))
    print(f"Coverage (value exists)     : {len(selected)}/{len(has_value)}"
          + (f" = {len(selected) / len(has_value):.1%}" if len(has_value) else ""))
    no_value = df[df["gt_status"] != "VALUE"]
    if len(no_value):
        print(f"Correct 'no value' status   : {no_value['is_correct'].sum()}/{len(no_value)}")

    if len(selected):
        for column in ["metric", "ticker", "label_method", "is_derived"]:
            table = selected.groupby(column)["is_correct"].agg(correct="sum", labeled="count")
            table["accuracy"] = (table["correct"] / table["labeled"]).map("{:.1%}".format)
            print(f"\nAccuracy by {column}:\n{table.to_string()}")

    errors = df[df["error_type"].notna()]
    if len(errors):
        print(f"\nError types:\n{errors['error_type'].value_counts().to_string()}")
        print("\nRows with an error type:")
        for _, r in errors.iterrows():
            print(f"  {r['ticker']:<5} FY{r['fiscal_year']} {r['metric']:<20} {r['error_type']:<20} "
                  f"correct={r['is_correct']}  pipeline={r['pipeline_status']} {r['pipeline_value']}  "
                  f"expected={r['expected_value']}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate pipeline values against hand-labeled ground truth.")
    parser.add_argument("--make-template", action="store_true", help="Create the empty ground-truth CSV")
    parser.add_argument("--csv", default=GROUND_TRUTH_PATH, help="Path to the ground-truth CSV")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.make_template:
            make_template(args.csv)
        else:
            evaluate(args.csv)
    except (FileExistsError, FileNotFoundError, ValueError, RuntimeError) as error:
        logger.error("%s", error)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
