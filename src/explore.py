"""Exploration script: print raw XBRL candidates so the data traps are visible.

This does NOT select anything. It only shows the raw facts.

Usage:
    python src/explore.py                      # Apple, FY2025, revenue tag
    python src/explore.py --fy 2024 --tag NetIncomeLoss
"""

import argparse
import logging
from datetime import date

import pandas as pd

import sec_client

logger = logging.getLogger(__name__)

DEFAULT_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"
COLUMNS = ["start", "end", "days", "val", "fy", "fp", "form", "filed", "accn", "frame", "marker"]


def ten_k_filings(submissions):
    """Return a DataFrame of 10-K and 10-K/A filings from the submissions JSON."""
    recent = submissions["filings"]["recent"]
    df = pd.DataFrame({
        "form": recent["form"],
        "reportDate": recent["reportDate"],
        "filingDate": recent["filingDate"],
        "accessionNumber": recent["accessionNumber"],
    })
    return df[df["form"].isin(["10-K", "10-K/A"])].reset_index(drop=True)


def tag_facts(facts, tag):
    """Return all USD facts for one us-gaap tag as a DataFrame (empty if the tag is missing)."""
    tag_data = facts["facts"].get("us-gaap", {}).get(tag)
    if tag_data is None or "USD" not in tag_data["units"]:
        return pd.DataFrame()
    df = pd.DataFrame(tag_data["units"]["USD"])
    if "start" not in df.columns:
        df["start"] = None  # instant facts (balance sheet) have no start date
    df["days"] = df.apply(duration_days, axis=1)
    return df


def duration_days(row):
    """Days between start and end, or None for an instant fact."""
    if not isinstance(row["start"], str):
        return None
    return (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days


def report_date_for_fy(facts_df, filings, fy):
    """Find the reportDate of the 10-K whose facts are labelled fy.

    Looks up the accession number of the fy-labelled 10-K facts in the
    submissions filing list. Returns None if not found.
    """
    rows = facts_df[(facts_df["fy"] == fy) & (facts_df["form"] == "10-K")]
    if rows.empty:
        return None
    accn = rows["accn"].iloc[0]
    match = filings[filings["accessionNumber"] == accn]
    if match.empty:
        return None
    return match["reportDate"].iloc[0]


def show(title, df, report_date=None):
    """Print a titled table. Rows whose end equals report_date get a marker."""
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")
    if df.empty:
        print("(no rows)")
        return
    df = df.copy()
    df["val"] = df["val"].map("{:,.0f}".format)
    df["fy"] = df["fy"].astype("Int64")  # show 2025, not 2025.0
    df["frame"] = df["frame"].fillna("")
    df["start"] = df["start"].fillna("")
    df["days"] = df["days"].astype("Int64")
    df["marker"] = ""
    if report_date is not None:
        df.loc[df["end"] == report_date, "marker"] = "<-- end = 10-K reportDate"
    columns = [c for c in COLUMNS if c in df.columns]
    print(df[columns].sort_values(["end", "filed"]).to_string(index=False))
    print(f"({len(df)} rows)")


def main():
    parser = argparse.ArgumentParser(description="Print raw XBRL candidates to see the data traps.")
    parser.add_argument("--cik", type=int, default=320193, help="Company CIK (default: Apple)")
    parser.add_argument("--fy", type=int, default=2025, help="Fiscal year label (the 'fy' field)")
    parser.add_argument("--tag", default=DEFAULT_TAG, help="us-gaap duration tag to explore")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)

    submissions = sec_client.get_submissions(args.cik)
    facts = sec_client.get_company_facts(args.cik)
    if submissions is None or facts is None:
        logger.error("Could not load SEC data for CIK %s", args.cik)
        return

    filings = ten_k_filings(submissions)
    amendments = filings[filings["form"] == "10-K/A"]
    if not amendments.empty:
        logger.info("%d 10-K/A amendment(s) exist; ignored in this version", len(amendments))

    # A. The company's 10-K filings
    print(f"\nCompany: {facts['entityName']}  (CIK {args.cik})")
    print(f"\n{'=' * 100}\nA. 10-K filings (reportDate = fiscal period end)\n{'=' * 100}")
    print(filings.to_string(index=False))

    # B. The fy trap: every fact labelled fy=<fy> in a 10-K
    duration_df = tag_facts(facts, args.tag)
    if duration_df.empty:
        logger.error("Tag %s not found (in USD) for this company", args.tag)
        return
    report_date = report_date_for_fy(duration_df, filings, args.fy)
    logger.info("FY%s 10-K reportDate: %s", args.fy, report_date)
    in_fy_10k = duration_df[(duration_df["fy"] == args.fy) & (duration_df["form"] == "10-K")]
    show(f"B. THE fy TRAP: {args.tag}, all facts with fy={args.fy} from 10-K filings",
         in_fy_10k, report_date)

    # C. Instant facts: Assets has only an end date
    assets_df = tag_facts(facts, "Assets")
    in_fy_assets = assets_df[(assets_df["fy"] == args.fy) & (assets_df["form"] == "10-K")]
    show(f"C. INSTANT FACTS: Assets, all facts with fy={args.fy} from 10-K filings (no start date)",
         in_fy_assets, report_date)

    # D. The same period reported again in later filings
    older_fy = args.fy - 2
    older_report_date = report_date_for_fy(duration_df, filings, older_fy)
    same_period = duration_df[duration_df["end"] == older_report_date]
    show(f"D. SAME PERIOD, MANY FILINGS: {args.tag}, every fact ending {older_report_date} "
         f"(FY{older_fy} period end), from any form",
         same_period, older_report_date)


if __name__ == "__main__":
    main()
