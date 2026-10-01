"""Accuracy and coverage with 95% confidence intervals, for the RANDOM company sample.

Scope (the population the numbers generalize to): S&P 500 companies x 10 metrics x the
last 3 fiscal years. The 40 companies drawn at random (seed 42) are a random sample of that
population; the 10 original, hand-picked companies are reported separately.

Per value:
  coverage  - an applicable value was SELECTED (not MISSING / AMBIGUOUS)
  correct   - the SELECTED value matches the company's own 10-K: the printed-table parser
              agreed, or an adjudication (data/document_check_adjudication.csv) confirmed it.
              Every selected value has one of the two; unverified values are reported, not guessed.

Values from one company are not independent (same filings, same tagging habits), so the
95% interval is a CLUSTER BOOTSTRAP: resample the 40 companies with replacement 10,000 times
and take the 2.5th and 97.5th percentiles.

Usage:
    python -m src.sample_accuracy
"""

import logging
import random
from collections import defaultdict
from decimal import Decimal

import yaml

from src import db, evaluate

logger = logging.getLogger(__name__)

N_BOOTSTRAP = 10_000
SEED = 0


def original_tickers():
    """The hand-picked companies: the ones before the random-sample comment in companies.yaml."""
    with open(evaluate.ROOT / "config" / "companies.yaml") as f:
        text = f.read()
    head = text.split("# Expansion 2026-10-01")[0]
    return {c["ticker"] for c in yaml.safe_load(head)["companies"]}


def load_values():
    """One dict per value: ticker, status, correct (True/False/None if unverified)."""
    adjudications = evaluate.load_adjudications()
    with db.get_connection() as conn:
        rows = conn.execute("""
            SELECT c.ticker, v.fiscal_year, v.metric, v.status, v.value, g.is_correct
            FROM financial_values v
            JOIN companies c ON c.id = v.company_id
            LEFT JOIN ground_truth_results g ON g.financial_value_id = v.id AND g.source = 'machine'
        """).fetchall()
    values = []
    for ticker, fiscal_year, metric, status, value, parser_agreed in rows:
        correct = None
        if status == "SELECTED":
            verdict = adjudications.get((ticker, fiscal_year, metric))
            if verdict is not None:
                matches = Decimal(verdict["confirmed_value"]) == Decimal(value)
                correct = (verdict["verdict"] == "PIPELINE_CORRECT" and matches) or \
                          (verdict["verdict"] == "PIPELINE_ERROR" and matches)  # an error since fixed
            elif parser_agreed:
                correct = True
        values.append({"ticker": ticker, "fiscal_year": fiscal_year, "metric": metric,
                       "status": status, "correct": correct})
    return values


def per_company(values):
    """{ticker: [applicable, selected, correct, verified]}"""
    totals = defaultdict(lambda: [0, 0, 0, 0])
    for v in values:
        t = totals[v["ticker"]]
        if v["status"] == "NOT_APPLICABLE":
            continue
        t[0] += 1
        if v["status"] == "SELECTED":
            t[1] += 1
            if v["correct"] is not None:
                t[3] += 1
                t[2] += bool(v["correct"])
    return totals


def ratio_ci(per_company_counts, numerator, denominator, n_bootstrap=N_BOOTSTRAP, seed=SEED):
    """Point estimate and cluster-bootstrap 95% CI of sum(numerator) / sum(denominator)."""
    companies = list(per_company_counts.values())
    point = sum(c[numerator] for c in companies) / sum(c[denominator] for c in companies)
    rng = random.Random(seed)
    estimates = []
    for _ in range(n_bootstrap):
        sample = [rng.choice(companies) for _ in companies]
        den = sum(c[denominator] for c in sample)
        if den:
            estimates.append(sum(c[numerator] for c in sample) / den)
    estimates.sort()
    low = estimates[int(0.025 * len(estimates))]
    high = estimates[int(0.975 * len(estimates)) - 1]
    return point, low, high


def report(label, counts):
    applicable = sum(c[0] for c in counts.values())
    selected = sum(c[1] for c in counts.values())
    correct = sum(c[2] for c in counts.values())
    verified = sum(c[3] for c in counts.values())
    print(f"\n=== {label}: {len(counts)} companies ===")
    print(f"Applicable values: {applicable}   selected: {selected}   verified: {verified}/{selected}")
    cov = ratio_ci(counts, 1, 0)
    print(f"Coverage : {selected}/{applicable} = {cov[0]:.1%}   (95% CI {cov[1]:.1%} - {cov[2]:.1%})")
    if verified:
        acc = ratio_ci(counts, 2, 3)
        print(f"Accuracy : {correct}/{verified} = {acc[0]:.1%}   (95% CI {acc[1]:.1%} - {acc[2]:.1%})")
    if verified < selected:
        print(f"  WARNING: {selected - verified} selected values are unverified and excluded from accuracy")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    values = load_values()
    originals = original_tickers()
    counts = per_company(values)
    random_sample = {t: c for t, c in counts.items() if t not in originals}
    hand_picked = {t: c for t, c in counts.items() if t in originals}
    report("RANDOM SAMPLE (generalizes to the S&P 500)", random_sample)
    report("ORIGINAL 10 (hand-picked; not a random sample)", hand_picked)
    print("\nCI method: cluster bootstrap over companies, "
          f"{N_BOOTSTRAP:,} resamples, seed {SEED}. 'Correct' = matches the company's own 10-K "
          "(printed-table parser agreement or adjudication); not hand-labeled ground truth.")
    wrong = [v for v in values if v["correct"] is False]
    if wrong:
        print("Incorrect values: " + ", ".join(f"{v['ticker']} FY{v['fiscal_year']} {v['metric']}" for v in wrong))


if __name__ == "__main__":
    main()
