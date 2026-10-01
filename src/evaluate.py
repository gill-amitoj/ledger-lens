"""Compare the pipeline's values with checked values from one of two sources.

  --source human    data/ground_truth.csv, filled BY HAND from the 10-Ks (ground truth).
                    This code only creates its template and reads it.
  --source machine  data/document_check.csv, read from the printed 10-K statements by
                    src/document_check.py. A machine-read cross-check, NOT ground truth.

The two are evaluated and stored separately, never mixed.

Usage:
    python -m src.evaluate --make-template        # create the 5-row Apple spot-check file
    python -m src.evaluate                        # evaluate the human labels
    python -m src.evaluate --source machine       # evaluate the machine-read cross-check
"""

import argparse
import csv
import logging
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
import yaml
from psycopg.rows import dict_row

from src import db

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = ROOT / "data" / "ground_truth.csv"
DOCUMENT_CHECK_PATH = ROOT / "data" / "document_check.csv"
CSV_BY_SOURCE = {"human": GROUND_TRUTH_PATH, "machine": DOCUMENT_CHECK_PATH}
# Disagreements between the pipeline and the machine-read check, resolved against the filing
# (see docs/document_check_triage.md). Each row records the value confirmed on the statement.
ADJUDICATION_PATH = ROOT / "data" / "document_check_adjudication.csv"
SOURCE_TITLE = {"human": "HUMAN-LABELED ground truth",
                "machine": "MACHINE-READ cross-check (printed 10-K statements; not ground truth)"}

# The human spot-check (docs/decisions.md): 5 values from Apple's FY2025 10-K,
# one document, income statement + balance sheet.
SPOT_CHECK = [("AAPL", 2025, "revenue"), ("AAPL", 2025, "net_income"), ("AAPL", 2025, "total_assets"),
              ("AAPL", 2025, "total_liabilities"), ("AAPL", 2025, "cash")]
FEW_LABELS = 30  # below this many labeled values, the curve is flagged as unreliable
METRICS_PATH = ROOT / "config" / "metrics.yaml"

KEY_COLUMNS = ["ticker", "fiscal_year", "metric", "period_end", "source_accession", "filing_url"]
LABEL_COLUMNS = ["gt_status", "value_as_printed", "scale", "label_method", "source_location", "notes"]

GT_STATUSES = {"VALUE", "NOT_REPORTED", "NOT_APPLICABLE"}
LABEL_METHODS = {"READ", "COMPUTED"}
SCALES = {"units": Decimal(1), "thousands": Decimal(1_000),
          "millions": Decimal(1_000_000), "billions": Decimal(1_000_000_000)}


# ---------- template ----------

def make_template(path=GROUND_TRUTH_PATH, keys=SPOT_CHECK):
    """Write the empty ground-truth CSV for the given (ticker, fiscal_year, metric) keys:
    keys only, label columns blank.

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
    rows = [r for r in rows if (r["ticker"], r["fiscal_year"], r["metric"]) in set(keys)]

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


# ---------- adjudicated accuracy ----------

def wilson_interval(successes, n, z=1.96):
    """95% Wilson confidence interval for a proportion (works at 0% and 100%, unlike
    the simple 'p +/- 1.96 * standard error'). Returns (low, high), or None if n = 0.

    Only meaningful for a RANDOM sample of INDEPENDENT values checked against ground truth.
    The machine-read check is none of these, so evaluate.py does not report it there;
    kept for a future random hand-labeled sample."""
    if n == 0:
        return None
    p = successes / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half_width = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, center - half_width), min(1.0, center + half_width)


def load_adjudications(path=ADJUDICATION_PATH):
    """{(ticker, fiscal_year, metric): row} from the adjudication CSV (empty if no file)."""
    path = Path(path)
    if not path.exists():
        return {}
    with open(path, newline="") as f:
        return {(r["ticker"], int(r["fiscal_year"]), r["metric"]): r for r in csv.DictReader(f)}


def adjudicated_accuracy(rows, adjudications):
    """Accuracy on SELECTED values after resolving disagreements against the filing.

    A value counts as correct if the checker agreed, or if an adjudication says
    PIPELINE_CORRECT AND the pipeline's value still equals the confirmed value (so a
    verdict stops counting automatically if the pipeline changes). PIPELINE_ERROR
    verdicts are confirmed errors, unless the pipeline now outputs the confirmed correct
    value (the error was fixed).
    Returns (correct, total, errors, fixed, unresolved, stale) - the last four are key lists.
    """
    selected = [r for r in rows if r["gt_status"] == "VALUE" and r["pipeline_status"] == "SELECTED"]
    correct, errors, fixed, unresolved, stale = 0, [], [], [], []
    for r in selected:
        if r["is_correct"]:
            correct += 1
            continue
        key = (r["ticker"], r["fiscal_year"], r["metric"])
        verdict = adjudications.get(key)
        if verdict is None:
            unresolved.append(key)
        elif verdict["verdict"] == "PIPELINE_ERROR":
            if Decimal(verdict["confirmed_value"]) == Decimal(r["pipeline_value"]):
                correct += 1          # the error was found, then fixed: pipeline now gives the right value
                fixed.append(key)
            else:
                errors.append(key)
        elif Decimal(verdict["confirmed_value"]) == Decimal(r["pipeline_value"]):
            correct += 1
        else:
            stale.append(key)
            unresolved.append(key)
    return correct, len(selected), errors, fixed, unresolved, stale


# ---------- precision vs coverage ----------

THRESHOLDS = [Decimal(t) / 100 for t in range(50, 100, 5)]  # 0.50, 0.55, ... 0.95


def precision_coverage(rows, thresholds=THRESHOLDS):
    """Precision and coverage at each confidence threshold.

    Only rows where the document has a value (gt_status VALUE) count. At threshold t the
    pipeline APPROVES every SELECTED value with confidence >= t:
      coverage  = approved / all checked values
      precision = correct approved values / approved   (None if nothing is approved)
    """
    value_rows = [r for r in rows if r["gt_status"] == "VALUE"]
    scored = [r for r in value_rows if r["confidence"] is not None]
    points = []
    for threshold in thresholds:
        answered = [r for r in scored if r["confidence"] >= threshold]
        correct = sum(bool(r["is_correct"]) for r in answered)
        points.append({"threshold": threshold, "answered": len(answered),
                       "coverage": len(answered) / len(value_rows) if value_rows else 0,
                       "correct": correct,
                       "precision": correct / len(answered) if answered else None})
    return points


def group_points(points):
    """Merge consecutive thresholds that give the same result, e.g. 0.50-0.80."""
    groups = []
    for p in points:
        if p["precision"] is None:
            continue
        if groups and (groups[-1]["answered"], groups[-1]["correct"]) == (p["answered"], p["correct"]):
            groups[-1]["last"] = p["threshold"]
        else:
            groups.append({**p, "first": p["threshold"], "last": p["threshold"]})
    for g in groups:
        g["label"] = (f"conf ≥ {g['first']:.2f}" if g["first"] == g["last"]
                      else f"conf ≥ {g['first']:.2f}–{g['last']:.2f}")
    return groups


def curve_path(source):
    return ROOT / "docs" / f"precision_coverage_{source}.png"


def plot_curve(points, n_labeled, path, source):
    """Save the precision-vs-coverage curve as a PNG (single series, labeled thresholds)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, muted, surface, blue = "#0b0b0b", "#52514e", "#fcfcfb", "#2a78d6"
    fig, ax = plt.subplots(figsize=(7, 4.5), facecolor=surface)
    ax.set_facecolor(surface)
    groups = group_points(points)
    xs = [g["coverage"] for g in groups]
    ys = [g["precision"] for g in groups]
    ax.plot(xs, ys, color=blue, linewidth=2, marker="o", markersize=8,
            markeredgecolor=surface, markeredgewidth=2)
    # Alternate label sides so neighbouring points never share a label position.
    for i, g in enumerate(groups):
        offset, ha, va = ((-10, -10), "right", "top") if i % 2 == 0 else ((10, 10), "left", "bottom")
        ax.annotate(g["label"], (g["coverage"], g["precision"]), textcoords="offset points",
                    xytext=offset, ha=ha, va=va, fontsize=9, color=muted)

    ax.set_xlim(0, 1.02)
    y_floor = max(0.0, math.floor((min(ys) - 0.05) * 10) / 10)  # zoom in, on a round 10%
    ax.set_ylim(y_floor, 1.005)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.set_xlabel("Coverage (share of labeled values answered)", color=muted)
    ax.set_ylabel("Precision (share of answers correct)", color=muted)
    title = (f"Precision vs coverage by confidence threshold ({source}, n = {n_labeled} values)"
             + ("\nMachine-read cross-check, not ground truth" if source == "machine" else ""))
    if n_labeled < FEW_LABELS:
        title += "\nFEW LABELS: not reliable yet"
    ax.set_title(title, color=ink, fontsize=11, loc="left")
    ax.grid(True, color="#e6e5e0", linewidth=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#c3c2b7")
    ax.tick_params(colors=muted)

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor=surface)
    plt.close(fig)
    logger.info("Saved curve to %s", path)


# ---------- running + report ----------

def evaluate(source="human", path=None):
    labeled, unlabeled = load_ground_truth(path or CSV_BY_SOURCE[source])
    with db.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        values = {(r["ticker"], r["fiscal_year"], r["metric"]): r for r in cur.execute(
            """
            SELECT v.id, v.company_id, c.ticker, v.fiscal_year, v.metric, v.status, v.value,
                   v.source_tag, v.is_derived, v.confidence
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
            rows.append({**gt, **outcome, "financial_value_id": fv["id"], "source": source,
                         "pipeline_status": fv["status"], "pipeline_value": fv["value"],
                         "is_derived": fv["is_derived"], "confidence": fv["confidence"]})

        conn.execute("DELETE FROM ground_truth_results WHERE source = %s", (source,))
        cur.executemany(
            """
            INSERT INTO ground_truth_results (financial_value_id, source, gt_status, label_method,
                expected_value, difference, relative_error, is_correct, error_type)
            VALUES (%(financial_value_id)s, %(source)s, %(gt_status)s, %(label_method)s,
                    %(expected_value)s, %(difference)s, %(relative_error)s, %(is_correct)s,
                    %(error_type)s)
            """, rows)

    print_report(rows, unlabeled, source)


def print_report(rows, unlabeled, source="human"):
    print(f"=== {SOURCE_TITLE[source]} ===")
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
    if source == "machine" and len(selected):
        correct, total, errors, fixed, unresolved, stale = adjudicated_accuracy(rows, load_adjudications())
        n_filings = len({(r["ticker"], r["fiscal_year"]) for r in rows})
        print(f"Adjudicated accuracy        : {correct}/{total} = {correct / total:.1%}"
              f"  (disagreements resolved against the filing, see {ADJUDICATION_PATH.name})")
        name = lambda keys: ", ".join(f"{t} FY{y} {m}" for t, y, m in keys)
        if errors:
            print(f"  Confirmed pipeline errors ({len(errors)}): {name(errors)}")
        if fixed:
            print(f"  Pipeline errors found earlier and since FIXED ({len(fixed)}): {name(fixed)}")
        if unresolved:
            print(f"  Not yet adjudicated ({len(unresolved)}): {name(unresolved)}")
        if stale:
            print(f"  STALE adjudications (pipeline value changed since): {name(stale)}")
        print("  Caveats: agreements are two readings of the same filing (not ground truth); the values")
        print(f"  are the ones the parser could locate, not a random sample, and cluster in {n_filings} filings,")
        print("  so no confidence interval is reported.")
    no_value = df[df["gt_status"] != "VALUE"]
    if len(no_value):
        print(f"Correct 'no value' status   : {no_value['is_correct'].sum()}/{len(no_value)}")

    if len(selected):
        for column in ["metric", "ticker", "label_method", "is_derived"]:
            table = selected.groupby(column)["is_correct"].agg(correct="sum", labeled="count")
            table["accuracy"] = (table["correct"] / table["labeled"]).map("{:.1%}".format)
            print(f"\nAccuracy by {column}:\n{table.to_string()}")

    n_labeled = int((df["gt_status"] == "VALUE").sum())
    points = precision_coverage(rows)
    if n_labeled:
        print(f"\nPrecision vs coverage by APPROVE threshold ({n_labeled} checked values):")
        for p in points:
            precision = f"{p['correct']}/{p['answered']} = {p['precision']:.1%}" if p["answered"] else "n/a"
            print(f"  confidence >= {p['threshold']:.2f}: approved {p['answered']:3}, "
                  f"coverage {p['coverage']:6.1%}, precision {precision}")
        levels = sorted({r["confidence"] for r in rows if r["confidence"] is not None}, reverse=True)
        print(f"  Note: the score takes only {len(levels)} distinct values ({', '.join(str(v) for v in levels)}), "
              f"so thresholds between them give identical results.")
        if n_labeled < FEW_LABELS:
            print(f"  (fewer than {FEW_LABELS} checked values: treat these numbers as not reliable yet)")
        plot_curve(points, n_labeled, curve_path(source), source)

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
    parser.add_argument("--make-template", action="store_true",
                        help="Create the empty human spot-check CSV (data/ground_truth.csv)")
    parser.add_argument("--source", choices=["human", "machine"], default="human")
    parser.add_argument("--csv", help="Override the CSV path for the chosen source")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        if args.make_template:
            make_template(args.csv or GROUND_TRUTH_PATH)
        else:
            evaluate(args.source, args.csv)
    except (FileExistsError, FileNotFoundError, ValueError, RuntimeError) as error:
        logger.error("%s", error)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
