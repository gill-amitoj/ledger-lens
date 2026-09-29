"""LedgerLens pipeline CLI.

Selects metrics for one company's last 3 fiscal years, runs validation checks,
prints everything, and saves candidates, selected values and validation results
to PostgreSQL.

Usage:
    python src/pipeline.py --ticker AAPL
    python src/pipeline.py --ticker AAPL --no-db
    python src/pipeline.py --ticker AAPL --show-candidates net_income
"""

import argparse
import logging
from pathlib import Path

import pandas as pd
import yaml

import companies
import db
import sec_client
from candidates import list_candidates
from selection import SELECTED, select
from validation import run_all_checks

logger = logging.getLogger(__name__)

METRICS_PATH = Path(__file__).resolve().parent.parent / "config" / "metrics.yaml"


def load_metrics():
    with open(METRICS_PATH) as f:
        return yaml.safe_load(f)


def run_company(ticker, n_years=3, refresh=False):
    """Select all metrics for one company. Returns a dict, or None if SEC data is unavailable.

    Keys: cik, ticker, name, sector, filings, results, candidates_by_key.
    """
    tickers = sec_client.get_company_tickers(refresh)
    cik = companies.get_cik(tickers, ticker) if tickers else None
    if cik is None:
        logger.error("Ticker %s not found", ticker)
        return None

    submissions = sec_client.get_submissions(cik, refresh)
    facts = sec_client.get_company_facts(cik, refresh)
    if submissions is None or facts is None:
        logger.error("Could not load SEC data for %s", ticker)
        return None

    filings = companies.last_n_10ks(companies.list_10k_filings(submissions, facts), n_years)
    metrics = load_metrics()

    results = []
    candidates_by_key = {}
    for filing in filings:
        for metric_name, metric_config in metrics.items():
            candidates = list_candidates(facts, filing, metric_name, metric_config)
            choice = select(candidates, metric_config["tags"])
            candidates_by_key[(filing["fiscal_year"], metric_name)] = candidates
            results.append({"ticker": ticker, "fiscal_year": filing["fiscal_year"],
                            "metric": metric_name, **choice})

    validations = []
    for filing in filings:
        values = {r["metric"]: r["value"] for r in results
                  if r["fiscal_year"] == filing["fiscal_year"] and r["status"] == SELECTED}
        for check in run_all_checks(values):
            validations.append({"fiscal_year": filing["fiscal_year"], **check})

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

        value_rows = []
        for r in run["results"]:
            value_rows.append({**r, "company_id": company_id,
                               "filing_id": filing_id_by_year[r["fiscal_year"]],
                               "is_derived": False})

        validation_rows = [{**v, "company_id": company_id} for v in run["validations"]]

        db.replace_company_results(conn, company_id, candidate_rows, value_rows, validation_rows)


def print_results(run, show_candidates=None):
    df = pd.DataFrame(run["results"])
    df["value"] = df["value"].map(lambda v: f"{v:,}" if pd.notna(v) else "")
    df = df.fillna("")
    print(df[["fiscal_year", "metric", "status", "value", "period_start", "period_end",
              "candidate_count", "source_tag"]].to_string(index=False))
    print("\nReasons:")
    for r in run["results"]:
        print(f"  FY{r['fiscal_year']} {r['metric']:<20} {r['selection_reason']}")

    print("\nValidation checks:")
    for v in run["validations"]:
        label = {True: "PASS", False: "FAIL", None: "SKIP"}[v["passed"]]
        print(f"  FY{v['fiscal_year']} {label}  {v['check_name']:<40} {v['message']}")

    if show_candidates:
        for (fy, metric), candidates in run["candidates_by_key"].items():
            if metric != show_candidates:
                continue
            print(f"\nCandidates for FY{fy} {metric}:")
            cdf = pd.DataFrame(candidates)
            cdf["rejected_reason"] = cdf["rejected_reason"].fillna("-- eligible --")
            print(cdf[["xbrl_tag", "value", "period_start", "period_end", "days", "form",
                       "accession_number", "filed_date", "fy", "rejected_reason"]].to_string(index=False))


def main():
    parser = argparse.ArgumentParser(description="Select standardized metrics from SEC XBRL data.")
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--refresh", action="store_true", help="Re-download SEC data")
    parser.add_argument("--no-db", action="store_true", help="Print only, don't save to the database")
    parser.add_argument("--show-candidates", metavar="METRIC",
                        help="Also print every candidate for this metric")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 120)

    run = run_company(args.ticker.upper(), refresh=args.refresh)
    if run is None:
        return

    print_results(run, args.show_candidates)
    if not args.no_db:
        save_company_run(run)


if __name__ == "__main__":
    main()
