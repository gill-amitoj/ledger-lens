"""LedgerLens pipeline CLI.

Stage 3: select metrics for one company's last 3 fiscal years and print them.
(No database yet.)

Usage:
    python src/pipeline.py --ticker AAPL
    python src/pipeline.py --ticker AAPL --show-candidates net_income
"""

import argparse
import logging
from pathlib import Path

import pandas as pd
import yaml

import companies
import sec_client
from candidates import list_candidates
from selection import select

logger = logging.getLogger(__name__)

METRICS_PATH = Path(__file__).resolve().parent.parent / "config" / "metrics.yaml"


def load_metrics():
    with open(METRICS_PATH) as f:
        return yaml.safe_load(f)


def run_company(ticker, n_years=3, refresh=False):
    """Return (results, candidates_by_key) for one company."""
    tickers = sec_client.get_company_tickers(refresh)
    cik = companies.get_cik(tickers, ticker) if tickers else None
    if cik is None:
        logger.error("Ticker %s not found", ticker)
        return [], {}

    submissions = sec_client.get_submissions(cik, refresh)
    facts = sec_client.get_company_facts(cik, refresh)
    if submissions is None or facts is None:
        logger.error("Could not load SEC data for %s", ticker)
        return [], {}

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
    return results, candidates_by_key


def main():
    parser = argparse.ArgumentParser(description="Select standardized metrics from SEC XBRL data.")
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--refresh", action="store_true", help="Re-download SEC data")
    parser.add_argument("--show-candidates", metavar="METRIC",
                        help="Also print every candidate for this metric")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 120)

    results, candidates_by_key = run_company(args.ticker, refresh=args.refresh)
    if not results:
        return

    df = pd.DataFrame(results)
    df["value"] = df["value"].map(lambda v: f"{v:,}" if pd.notna(v) else "")
    df = df.fillna("")
    print(df[["fiscal_year", "metric", "status", "value", "period_start", "period_end",
              "candidate_count", "source_tag"]].to_string(index=False))
    print("\nReasons:")
    for r in results:
        print(f"  FY{r['fiscal_year']} {r['metric']:<20} {r['selection_reason']}")

    if args.show_candidates:
        for (fy, metric), candidates in candidates_by_key.items():
            if metric != args.show_candidates:
                continue
            print(f"\nCandidates for FY{fy} {metric}:")
            cdf = pd.DataFrame(candidates)
            cdf["rejected_reason"] = cdf["rejected_reason"].fillna("-- eligible --")
            print(cdf[["xbrl_tag", "value", "period_start", "period_end", "days", "form",
                       "accession_number", "filed_date", "fy", "rejected_reason"]].to_string(index=False))


if __name__ == "__main__":
    main()
