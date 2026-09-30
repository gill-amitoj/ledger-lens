"""Exploration script: print EVERY raw XBRL fact for one tag, unfiltered.

The point is to SEE the fiscal-year trap: the 'fy' field is the fiscal year of
the FILING, not of the fact. This script selects nothing; it only shows.

Usage:
    python -m src.explore --ticker AAPL --tag RevenueFromContractWithCustomerExcludingAssessedTax
    python -m src.explore --ticker AAPL --tag Assets
    python -m src.explore --ticker JNJ --tag RevenueFromContractWithCustomerExcludingAssessedTax
"""

import argparse
import logging
from datetime import date

import pandas as pd

from src import companies, sec_client

logger = logging.getLogger(__name__)

DEFAULT_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"
COLUMNS = ["val", "start", "end", "duration_days", "fy", "fp", "form", "filed", "accn", "frame",
           "period_fy", "fy_label_ok"]


def all_facts(facts, tag):
    """Every fact for one us-gaap tag, in every unit, as a DataFrame (empty if missing)."""
    tag_data = facts["facts"].get("us-gaap", {}).get(tag)
    if tag_data is None:
        return pd.DataFrame()
    frames = []
    for unit, rows in tag_data["units"].items():
        df = pd.DataFrame(rows)
        df["unit"] = unit
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    for column in ("start", "frame"):
        if column not in df.columns:
            df[column] = None
    return df


def duration_days(start, end):
    if not isinstance(start, str):
        return None  # instant fact (balance sheet): no start date
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def period_fiscal_year(end, ten_ks):
    """The fiscal year a period END belongs to, from the company's 10-K period ends.

    ten_ks: list of (report_date, fiscal_year), oldest first. A date belongs to the
    fiscal year of the first 10-K ending on or after it, but only if we also know the
    PREVIOUS 10-K (otherwise the matching 10-K may simply be missing from the list).
    Up to one year after the latest 10-K = the next fiscal year. Otherwise None.
    """
    for i, (report_date, fiscal_year) in enumerate(ten_ks):
        if end <= report_date:
            if i == 0 and end != report_date:
                return None  # older than the earliest known 10-K: can't tell
            return fiscal_year
    if ten_ks and (date.fromisoformat(end) - date.fromisoformat(ten_ks[-1][0])).days <= 380:
        return ten_ks[-1][1] + 1
    return None


def main():
    parser = argparse.ArgumentParser(description="Print every raw XBRL fact for one tag (unfiltered).")
    parser.add_argument("--ticker", default="AAPL")
    parser.add_argument("--tag", default=DEFAULT_TAG, help="us-gaap tag name")
    parser.add_argument("--refresh", action="store_true", help="Re-download SEC data")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", None)

    cik = companies.resolve_cik(args.ticker, sec_client.get_company_tickers(args.refresh))
    if cik is None:
        logger.error("Ticker %s not found", args.ticker)
        raise SystemExit(1)
    submissions = sec_client.get_submissions(cik, args.refresh)
    facts = sec_client.get_company_facts(cik, args.refresh)
    if submissions is None or facts is None:
        logger.error("Could not load SEC data for %s", args.ticker)
        raise SystemExit(1)

    # 1. The company's 10-Ks: this is how we know which fiscal year each period belongs to.
    filings = [f for f in companies.list_10k_filings(submissions, facts) if f["fiscal_year"]]
    print(f"\n{facts['entityName']} (CIK {cik}), 10-K filings in SEC's recent list:")
    print(pd.DataFrame(filings)[["fiscal_year", "report_date", "filing_date", "accession_number"]]
          .to_string(index=False))
    ten_ks = sorted((f["report_date"], f["fiscal_year"]) for f in filings)

    # 2. Every fact, unfiltered.
    df = all_facts(facts, args.tag)
    if df.empty:
        logger.error("Tag %s not found for %s", args.tag, args.ticker)
        raise SystemExit(1)
    df["duration_days"] = [duration_days(s, e) for s, e in zip(df["start"], df["end"])]
    df["period_fy"] = [period_fiscal_year(e, ten_ks) for e in df["end"]]
    df["fy_label_ok"] = ["?" if pd.isna(pfy) or pd.isna(fy) else ("yes" if int(fy) == int(pfy) else "NO")
                         for fy, pfy in zip(df["fy"], df["period_fy"])]
    df = df.sort_values(["end", "start", "filed"], na_position="first")

    show = df.copy()
    show["val"] = show["val"].map("{:,.0f}".format)
    for column in ("fy", "period_fy", "duration_days"):
        show[column] = [str(int(v)) if pd.notna(v) else "" for v in show[column]]
    show = show.fillna("")
    columns = COLUMNS + (["unit"] if df["unit"].nunique() > 1 else [])
    print(f"\nEvery {args.tag} fact ({len(df)} rows), sorted by end date.")
    print("period_fy = fiscal year the PERIOD belongs to (from the 10-K dates above);")
    print("fy_label_ok = does SEC's 'fy' field equal period_fy?  ('?' = period outside the 10-Ks listed)\n")
    print(show[columns].to_string(index=False))

    # 3. Summary.
    known = df[df["fy_label_ok"] != "?"]
    wrong = known[known["fy_label_ok"] == "NO"]
    periods = df.groupby("fy").apply(lambda g: g[["start", "end"]].drop_duplicates().shape[0],
                                     include_groups=False)
    print(f"\nSummary for {args.ticker} {args.tag}:")
    print(f"  {len(df)} facts, {df[['start', 'end']].drop_duplicates().shape[0]} distinct periods, "
          f"from {df['accn'].nunique()} filings ({', '.join(sorted(df['form'].unique()))})")
    print(f"  {len(wrong)} of {len(known)} facts (with a known period) have an fy label that is NOT "
          f"the fiscal year of their period")
    if not periods.empty:
        worst_fy = periods.idxmax()
        print(f"  One fy label covers up to {periods.max()} different periods (fy={int(worst_fy)})")


if __name__ == "__main__":
    main()
