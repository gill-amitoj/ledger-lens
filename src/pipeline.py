"""LedgerLens pipeline CLI.

Selects metrics for each company's last 3 fiscal years, derives missing ones
where allowed, runs validation checks, prints results, and saves everything
to PostgreSQL.

Usage:
    python -m src.pipeline --all
    python -m src.pipeline --ticker AAPL
    python -m src.pipeline --ticker AAPL --years 5
    python -m src.pipeline --ticker AAPL --no-db
    python -m src.pipeline --ticker AAPL --show-candidates net_income
"""

import argparse
import logging
import time
from pathlib import Path

import pandas as pd
import yaml

from src import companies
from src import confidence
from src import db
from src import derivations
from src import sec_client
from src.candidates import list_candidates
from src.selection import MISSING, SELECTED, not_applicable, select, select_from_later_filing
from src.validation import run_all_checks

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def load_yaml(name):
    with open(CONFIG_DIR / name) as f:
        return yaml.safe_load(f)


def select_year(facts, filing, metrics, kind, candidates_by_key):
    """Select, mark not-applicable, and derive every metric for one 10-K."""
    fy = filing["fiscal_year"]
    year = {}
    for metric_name, config in metrics.items():
        candidates = list_candidates(facts, filing, metric_name, config)
        candidates_by_key[(fy, metric_name)] = candidates
        if kind in config.get("not_applicable_for", []):
            year[metric_name] = not_applicable(candidates, f"Not applicable to company type '{kind}'")
        else:
            year[metric_name] = select(candidates, config["tags"])

    helpers = {}
    for helper_name, config in derivations.HELPERS.items():
        candidates = list_candidates(facts, filing, helper_name, config)
        candidates_by_key[(fy, helper_name)] = candidates
        helpers[helper_name] = select(candidates, config["tags"])

    derivations.apply_derivations(year, helpers)

    # Last resort, after derivations: a later 10-K's value for this period.
    for metric_name, config in metrics.items():
        if year[metric_name]["status"] == MISSING:
            fallback = select_from_later_filing(candidates_by_key[(fy, metric_name)], config["tags"])
            if fallback["status"] == SELECTED:
                year[metric_name] = fallback

    if "fy_label_original" in filing:
        for result in year.values():
            result["selection_reason"] += (f"; FY label corrected: the company tagged this 10-K as "
                                           f"{filing['fy_label_original']}, relabeled by period-end year")
    return year, helpers


def run_company(ticker, n_years=3, refresh=False):
    """Select all metrics for one company. Returns a dict, or None if SEC data is unavailable.

    Keys: cik, ticker, name, sector, filings, results, candidates_by_key, validations.
    """
    cik = companies.resolve_cik(ticker, sec_client.get_company_tickers(refresh))
    if cik is None:
        logger.error("Ticker %s not found", ticker)
        return None

    submissions = sec_client.get_submissions(cik, refresh)
    facts = sec_client.get_company_facts(cik, refresh)
    if submissions is None or facts is None:
        logger.error("Could not load SEC data for %s", ticker)
        return None

    filings = companies.find_last_n_10ks(
        submissions, facts, n_years, lambda name: sec_client.get_submissions_file(name, refresh))
    kind = companies.company_type(submissions)
    metrics = load_yaml("metrics.yaml")

    results = []
    validations = []
    candidates_by_key = {}
    for filing in filings:
        year, helpers = select_year(facts, filing, metrics, kind, candidates_by_key)

        values = {m: r["value"] for m, r in year.items() if r["status"] == SELECTED}
        values["mezzanine_equity"] = derivations.mezzanine_value(helpers)
        if helpers["other_cost_of_revenue"]["status"] == SELECTED:
            values["other_cost_of_revenue"] = helpers["other_cost_of_revenue"]["value"]
        derived_metrics = {m for m, r in year.items() if r["is_derived"]}
        checks = run_all_checks(values, derived_metrics)
        for check in checks:
            validations.append({"fiscal_year": filing["fiscal_year"], **check})

        for metric_name, choice in year.items():
            failed = [c["check_name"] for c in checks if c["passed"] is False and metric_name in c["inputs"]]
            score, reasons = confidence.score(choice, metrics[metric_name].get("fallback_tags", []), failed)
            text = confidence.describe(score, reasons, failed)
            if text:
                choice["selection_reason"] += "; " + text
            results.append({"ticker": ticker, "fiscal_year": filing["fiscal_year"],
                            "metric": metric_name, **choice, "confidence": score,
                            "decision": confidence.decision(choice["status"], score)})

    return {
        "cik": cik,
        "ticker": ticker,
        "name": submissions["name"],
        "sector": submissions.get("sicDescription"),
        "filings": filings,
        "results": results,
        "candidates_by_key": candidates_by_key,
        "validations": validations,
    }


def save_company_run(run):
    """Save one company's filings, candidates, values and checks in a single transaction."""
    with db.get_connection() as conn:
        company_id = db.upsert_company(conn, run["cik"], run["ticker"], run["name"], run["sector"])
        filing_id_by_year = {f["fiscal_year"]: db.upsert_filing(conn, company_id, f)
                             for f in run["filings"]}

        candidate_rows = []
        for (fiscal_year, _metric), candidates in run["candidates_by_key"].items():
            for c in candidates:
                candidate_rows.append({**c, "company_id": company_id, "fiscal_year": fiscal_year})

        value_rows = [{**r, "company_id": company_id, "filing_id": filing_id_by_year[r["fiscal_year"]]}
                      for r in run["results"]]
        validation_rows = [{**v, "company_id": company_id} for v in run["validations"]]

        db.replace_company_results(conn, company_id, candidate_rows, value_rows, validation_rows)


def rejection_summary(candidates):
    """e.g. '9 candidates: 1 eligible, 6 NOT_10K, 2 LATER_FILING' (or 'no candidates')."""
    if not candidates:
        return "no candidates"
    counts = {}
    for c in candidates:
        reason = c["rejected_reason"] or "eligible"
        counts[reason] = counts.get(reason, 0) + 1
    order = sorted(counts, key=lambda r: (r != "eligible", r))
    noun = "candidate" if len(candidates) == 1 else "candidates"
    return f"{len(candidates)} {noun}: " + ", ".join(f"{counts[r]} {r}" for r in order)


def print_results(run, show_candidates=None):
    """Detailed view for one company."""
    df = pd.DataFrame(run["results"])
    df["value"] = [f"{r['value']:,}" if r["value"] is not None else "" for r in run["results"]]
    df["derived"] = df["is_derived"].map({True: "yes", False: ""})
    df["candidates"] = [rejection_summary(run["candidates_by_key"][(r["fiscal_year"], r["metric"])])
                        for r in run["results"]]
    df = df.fillna("")
    print(df[["fiscal_year", "metric", "status", "value", "confidence", "decision", "derived",
              "period_end", "candidates", "source_tag"]].to_string(index=False))
    print("\nReasons:")
    for r in run["results"]:
        print(f"  FY{r['fiscal_year']} {r['metric']:<20} {r['selection_reason']}")

    print("\nValidation checks:")
    for v in run["validations"]:
        label = {True: "PASS", False: "FAIL", None: "SKIP"}[v["passed"]]
        print(f"  FY{v['fiscal_year']} {label}  {v['check_name']:<40} {v['message']}")

    if show_candidates:
        for (fy, metric), candidates in run["candidates_by_key"].items():
            if metric != show_candidates or not candidates:
                continue
            print(f"\nCandidates for FY{fy} {metric}:")
            cdf = pd.DataFrame(candidates)
            cdf["rejected_reason"] = cdf["rejected_reason"].fillna("-- eligible --")
            print(cdf[["xbrl_tag", "value", "period_start", "period_end", "days", "form",
                       "accession_number", "filed_date", "fy", "rejected_reason"]].to_string(index=False))


STATUS_LETTER = {"SELECTED": "S", "MISSING": "M", "NOT_APPLICABLE": "N", "AMBIGUOUS": "A"}


def status_cell(results):
    """One letter per fiscal year, newest first: S, D (derived), M, N or A."""
    letters = []
    for r in sorted(results, key=lambda r: r["fiscal_year"], reverse=True):
        letters.append("D" if r["is_derived"] else STATUS_LETTER[r["status"]])
    return "".join(letters)


def print_status_matrix(runs):
    """Company x metric table; each cell = one letter per year, newest first."""
    metrics = list(load_yaml("metrics.yaml"))
    rows = []
    for run in runs:
        row = {"ticker": run["ticker"]}
        for metric in metrics:
            row[metric] = status_cell([r for r in run["results"] if r["metric"] == metric])
        rows.append(row)
    print("\nStatus by company x metric (one letter per year, newest first):")
    print("  S = selected, D = derived, M = missing, N = not applicable, A = ambiguous")
    print(pd.DataFrame(rows).to_string(index=False))


def print_summary(runs):
    """One line per company: status counts and check results, then the exceptions."""
    rows = []
    for run in runs:
        statuses = pd.Series([r["status"] for r in run["results"]]).value_counts()
        checks = pd.Series([v["passed"] for v in run["validations"]], dtype=object)
        rows.append({
            "ticker": run["ticker"],
            "years": ", ".join(str(f["fiscal_year"]) for f in run["filings"]),
            "SELECTED": statuses.get("SELECTED", 0),
            "derived": sum(r["is_derived"] for r in run["results"]),
            "MISSING": statuses.get("MISSING", 0),
            "N/A": statuses.get("NOT_APPLICABLE", 0),
            "AMBIGUOUS": statuses.get("AMBIGUOUS", 0),
            "restated?": sum(r["possible_restatement"] for r in run["results"]),
            "APPROVE": sum(r["decision"] == "APPROVE" for r in run["results"]),
            "REVIEW": sum(r["decision"] == "REVIEW" for r in run["results"]),
            "check PASS": int((checks == True).sum()),  # noqa: E712
            "FAIL": int((checks == False).sum()),  # noqa: E712
            "SKIP": int(checks.isna().sum()),
            "seconds": round(run["stats"]["seconds"], 2),
            "HTTP": run["stats"]["http_requests"],
            "cache": run["stats"]["cache_hits"],
        })
    summary = pd.DataFrame(rows)
    print(summary.to_string(index=False))
    totals = summary.drop(columns=["ticker", "years"]).sum()
    print("\nTotals: " + ", ".join(f"{k} {v:.2f}" if k == "seconds" else f"{k} {int(v)}"
                                   for k, v in totals.items()))
    all_candidates = [c for run in runs for (_fy, metric), cs in run["candidates_by_key"].items()
                      if metric not in derivations.HELPERS for c in cs]
    print("Candidates for the 10 metrics: " + rejection_summary(all_candidates).split(": ", 1)[1]
          + f" (total {len(all_candidates)})")

    print_status_matrix(runs)

    print("\nNot SELECTED:")
    for run in runs:
        for r in run["results"]:
            if r["status"] != SELECTED:
                print(f"  {run['ticker']:<5} FY{r['fiscal_year']} {r['metric']:<20} {r['status']:<15} "
                      f"{r['selection_reason'][:110]}")
    print("\nDerived values:")
    for run in runs:
        for r in run["results"]:
            if r["is_derived"]:
                print(f"  {run['ticker']:<5} FY{r['fiscal_year']} {r['metric']:<20} {r['value']:>20,}")
    print("\nFailed checks and possible restatements:")
    for run in runs:
        for v in run["validations"]:
            if v["passed"] is False:
                print(f"  {run['ticker']:<5} FY{v['fiscal_year']} FAIL {v['check_name']}: {v['message']}")
        for r in run["results"]:
            if r["possible_restatement"]:
                print(f"  {run['ticker']:<5} FY{r['fiscal_year']} {r['metric']}: {r['selection_reason'][:150]}")


def main():
    parser = argparse.ArgumentParser(description="Select standardized metrics from SEC XBRL data.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ticker", help="Run one company (detailed output)")
    group.add_argument("--all", action="store_true", help="Run every company in config/companies.yaml")
    parser.add_argument("--years", type=int, default=3, help="How many recent fiscal years (default 3)")
    parser.add_argument("--refresh", action="store_true", help="Re-download SEC data")
    parser.add_argument("--no-db", action="store_true", help="Print only, don't save to the database")
    parser.add_argument("--show-candidates", metavar="METRIC",
                        help="With --ticker: also print every candidate for this metric")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 120)

    tickers = list(companies.load_company_config()) if args.all else [args.ticker.upper()]

    runs = []
    for ticker in tickers:
        started = time.perf_counter()
        requests_before = sec_client.stats["http_requests"]
        hits_before = sec_client.stats["cache_hits"]

        run = run_company(ticker, n_years=args.years, refresh=args.refresh)
        if run is not None and not args.no_db:
            save_company_run(run)

        seconds = time.perf_counter() - started
        http_requests = sec_client.stats["http_requests"] - requests_before
        cache_hits = sec_client.stats["cache_hits"] - hits_before
        logger.info("%s done in %.2fs: %d HTTP request(s) to SEC, %d cache hit(s)",
                    ticker, seconds, http_requests, cache_hits)
        if run is None:
            continue
        run["stats"] = {"seconds": seconds, "http_requests": http_requests, "cache_hits": cache_hits}
        runs.append(run)

    if args.all:
        print_summary(runs)
    elif runs:
        print_results(runs[0], args.show_candidates)


if __name__ == "__main__":
    main()
