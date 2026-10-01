"""Draw a reproducible random sample of S&P 500 companies to add to the scope.

The member list comes from Wikipedia's "List of S&P 500 companies" (SEC publishes no
such list). It is downloaded once and saved as a dated snapshot, so the sample can be
reproduced exactly from the snapshot + the seed.

Usage:
    python -m src.sample_companies --n 40 --seed 42
"""

import argparse
import csv
import logging
import random
from datetime import date
from pathlib import Path

import requests
import yaml

from src import sec_client
from src.document_check import read_tables

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
WIKIPEDIA_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def download_snapshot(path):
    """Save the current S&P 500 member table (ticker, name, sector, CIK) as CSV."""
    response = requests.get(WIKIPEDIA_URL, headers={"User-Agent": sec_client.get_user_agent()}, timeout=30)
    response.raise_for_status()
    table = read_tables(response.text)[0]["rows"]
    header = [h.lower() for h in table[0]]
    columns = {"symbol": header.index("symbol"), "security": header.index("security"),
               "sector": header.index("gics sector"), "cik": header.index("cik")}
    rows = []
    for row in table[1:]:
        if len(row) < len(header):
            continue
        rows.append({"ticker": row[columns["symbol"]].replace(".", "-"),
                     "name": row[columns["security"]],
                     "sector": row[columns["sector"]],
                     "cik": int(row[columns["cik"]])})
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["ticker", "name", "sector", "cik"])
        writer.writeheader()
        writer.writerows(rows)
    logger.info("Saved %d S&P 500 members to %s", len(rows), path)


def sample(snapshot_path, existing_tickers, n, seed):
    """n companies at random from the snapshot, excluding existing ones, one per CIK."""
    with open(snapshot_path, newline="") as f:
        members = list(csv.DictReader(f))
    existing_ciks = {int(m["cik"]) for m in members if m["ticker"] in existing_tickers}
    by_cik = {}
    for m in sorted(members, key=lambda m: m["ticker"]):   # one share class per company
        cik = int(m["cik"])
        if cik not in existing_ciks and m["ticker"] not in existing_tickers:
            by_cik.setdefault(cik, m)
    pool = sorted(by_cik.values(), key=lambda m: m["ticker"])
    return random.Random(seed).sample(pool, n)


def main():
    parser = argparse.ArgumentParser(description="Reproducible random sample of S&P 500 companies.")
    parser.add_argument("--n", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--snapshot", help="Existing snapshot CSV (default: download today's)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    snapshot = Path(args.snapshot) if args.snapshot else ROOT / "config" / f"sp500_snapshot_{date.today()}.csv"
    if not snapshot.exists():
        download_snapshot(snapshot)
    with open(ROOT / "config" / "companies.yaml") as f:
        existing = {c["ticker"] for c in yaml.safe_load(f)["companies"]}

    for m in sample(snapshot, existing, args.n, args.seed):
        print(f"{m['ticker']:6} {m['cik']:>8}  {m['sector']:24} {m['name']}")


if __name__ == "__main__":
    main()
