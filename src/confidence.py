"""Heuristic confidence score for each SELECTED value, and the human review queue.

confidence = 1.0 minus fixed penalties for warning signs (floor 0).
The weights were fixed BEFORE any ground truth was labeled (see docs/decisions.md),
so the precision-vs-coverage curve measures the method honestly.

Usage:
    python -m src.confidence --review     # print the review queue from the database
"""

import argparse
import logging
from decimal import Decimal

import pandas as pd
from psycopg.rows import dict_row

from src import db

logger = logging.getLogger(__name__)

PENALTIES = {
    "failed_check": Decimal("0.4"),          # a validation check using this metric failed
    "possible_restatement": Decimal("0.3"),  # a later 10-K reports a different value (same tag)
    "derived": Decimal("0.2"),               # computed from other values, not reported directly
    "fallback_tag": Decimal("0.1"),          # a substitute tag (metrics.yaml fallback_tags)
    "other_tag_disagrees": Decimal("0.1"),   # a lower-priority tag reports a different value
    # Added 2026-10-01 with the fixes for the 50-company findings (after seeing results; disclosed):
    "precision_corrected": Decimal("0.1"),   # own 10-K fact was rounded; precise value from other filings
    "from_later_filing": Decimal("0.1"),     # own 10-K lacked the fact; value from a later 10-K
}
REVIEW_THRESHOLD = Decimal("0.8")  # APPROVE if confidence >= this; else REVIEW (plus every AMBIGUOUS)


def score(result, fallback_tags, failed_checks):
    """Return (confidence, list of penalty names) for one metric result.

    result: selection/derivation result dict. fallback_tags: the metric's substitute
    tags (from metrics.yaml). failed_checks: names of failed validation checks that
    used this metric. Non-SELECTED values get (None, []).
    """
    if result["status"] != "SELECTED":
        return None, []

    reasons = []
    if failed_checks:
        reasons.append("failed_check")
    if result["possible_restatement"]:
        reasons.append("possible_restatement")
    if result["is_derived"]:
        reasons.append("derived")
    elif result["source_tag"] in fallback_tags:
        reasons.append("fallback_tag")
    if result.get("other_tag_disagrees"):
        reasons.append("other_tag_disagrees")
    if result.get("precision_corrected"):
        reasons.append("precision_corrected")
    if result.get("from_later_filing"):
        reasons.append("from_later_filing")

    confidence = max(Decimal("0.0"), Decimal("1.0") - sum((PENALTIES[r] for r in reasons), Decimal(0)))
    return confidence, reasons


def decision(status, confidence):
    """APPROVE a SELECTED value with confidence >= REVIEW_THRESHOLD, REVIEW otherwise.
    AMBIGUOUS needs a human (REVIEW). MISSING / NOT_APPLICABLE have no value to decide on (None)."""
    if status == "AMBIGUOUS":
        return "REVIEW"
    if status != "SELECTED":
        return None
    return "APPROVE" if confidence >= REVIEW_THRESHOLD else "REVIEW"


def describe(confidence, reasons, failed_checks):
    """Text appended to selection_reason, e.g. 'CONFIDENCE 0.8: derived (-0.2)'."""
    if confidence is None:
        return ""
    if not reasons:
        return f"CONFIDENCE {confidence}: no warning signs"
    parts = []
    for r in reasons:
        detail = f" [{', '.join(failed_checks)}]" if r == "failed_check" else ""
        parts.append(f"{r}{detail} (-{PENALTIES[r]})")
    return f"CONFIDENCE {confidence}: " + ", ".join(parts)


def review_queue(conn):
    """Values a human should double-check: AMBIGUOUS, or SELECTED below the threshold."""
    return conn.cursor(row_factory=dict_row).execute(
        """
        SELECT c.ticker, v.fiscal_year, v.metric, v.status, v.value, v.confidence,
               v.is_derived, v.selection_reason
        FROM financial_values v JOIN companies c ON c.id = v.company_id
        WHERE v.status = 'AMBIGUOUS'
           OR (v.status = 'SELECTED' AND v.confidence < %s)
        ORDER BY v.confidence NULLS FIRST, c.ticker, v.fiscal_year DESC, v.metric
        """, (REVIEW_THRESHOLD,)).fetchall()


def main():
    parser = argparse.ArgumentParser(description="Confidence scores and review queue.")
    parser.add_argument("--review", action="store_true", help="Print the review queue")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 140)

    with db.get_connection() as conn:
        distribution = conn.execute(
            "SELECT confidence, count(*) FROM financial_values WHERE status = 'SELECTED' "
            "GROUP BY 1 ORDER BY 1 DESC").fetchall()
        print("Confidence of SELECTED values:")
        for confidence, count in distribution:
            print(f"  {confidence}: {count}")
        if args.review:
            queue = review_queue(conn)
            print(f"\nReview queue (AMBIGUOUS, or confidence < {REVIEW_THRESHOLD}): {len(queue)} values")
            for r in queue:
                reason = r["selection_reason"].split("CONFIDENCE")[-1] if r["confidence"] is not None \
                    else r["selection_reason"]
                print(f"  {r['ticker']:<5} FY{r['fiscal_year']} {r['metric']:<20} {r['status']:<10} "
                      f"conf={r['confidence']}  {reason[:120]}")


if __name__ == "__main__":
    main()
