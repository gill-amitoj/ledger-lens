"""Pick one value per (company, fiscal year, metric) from its candidates, with a reason."""

from collections import Counter

from src.candidates import LATER_FILING, NOT_10K

# Differences up to half of a printed $1M are rounding, not restatements
# (e.g. own 10-K 2,967.1M vs later 10-K 2,967M).
RESTATEMENT_TOLERANCE = 500_000
# A value of $1B or more that is an exact multiple of $100M may be a rounded narrative fact
# ("$4.7 billion") that SEC kept instead of the precise statement value (CoStar). Smaller
# round values (e.g. a real $100M) are not touched: they are too often genuine.
ROUNDED_UNIT = 100_000_000
ROUNDED_MIN = 1_000_000_000

SELECTED = "SELECTED"
MISSING = "MISSING"
AMBIGUOUS = "AMBIGUOUS"
NOT_APPLICABLE = "NOT_APPLICABLE"


def empty_result(candidates, status=MISSING, reason=""):
    return {
        "status": status,
        "value": None,
        "unit": None,
        "source_tag": None,
        "period_start": None,
        "period_end": None,
        "accession_number": None,
        "candidate_count": len(candidates),
        "is_derived": False,
        "possible_restatement": False,
        "other_tag_disagrees": False,
        "precision_corrected": False,
        "from_later_filing": False,
        "selection_reason": reason,
    }


def not_applicable(candidates, reason):
    """The metric doesn't exist for this kind of company (e.g. gross profit for a bank)."""
    return empty_result(candidates, NOT_APPLICABLE, reason)


def select(candidates, tags_in_priority):
    """Choose one eligible candidate.

    Rules:
    1. Eligible = rejected_reason is None (own original 10-K, right period, annual if duration).
    2. Go through tags in priority order; the first tag with eligible candidates wins.
    3. If that tag has more than one distinct value -> AMBIGUOUS.
    4. If the chosen value looks like a rounded narrative fact (exact multiple of $100M)
       and other filings report a precise value for the same period within that rounding,
       use the precise value (precision_corrected).
    5. Note (don't act on) lower-priority tags with a different value.
    6. If a later 10-K reports a different value (beyond rounding) for the same period AND
       same tag -> flag POSSIBLE RESTATEMENT.
    If the own 10-K has no candidate, the result is MISSING. The pipeline may later fill it
    from a derivation (own 10-K) or, as a last resort, select_from_later_filing().
    """
    eligible = [c for c in candidates if c["rejected_reason"] is None]
    if not eligible:
        return empty_result(candidates, MISSING,
                            "No candidate from the year's own 10-K. " + summarize_rejections(candidates))

    for tag in tags_in_priority:
        tag_candidates = [c for c in eligible if c["xbrl_tag"] == tag]
        if tag_candidates:
            break

    values = sorted({c["value"] for c in tag_candidates})
    if len(values) > 1:
        result = empty_result(candidates, AMBIGUOUS,
                              f"{tag} has {len(values)} different values in the own 10-K: {values}")
        result["source_tag"] = tag
        return result

    chosen = tag_candidates[0]
    result = empty_result(candidates, SELECTED)
    result.update({
        "value": chosen["value"],
        "unit": chosen["unit"],
        "source_tag": tag,
        "period_start": chosen["period_start"],
        "period_end": chosen["period_end"],
        "accession_number": chosen["accession_number"],
    })
    notes = [f"{tag} from own 10-K {chosen['accession_number']}"]

    precise = precise_value(candidates, chosen)
    if precise is not None:
        result["value"] = precise
        result["precision_corrected"] = True
        notes.append(f"PRECISION CORRECTED: own 10-K fact {chosen['value']:,} is rounded to $100M; "
                     f"other filings report {precise:,} for the same period")

    other_tag_values = {c["value"] for c in eligible if c["xbrl_tag"] != tag and c["value"] != chosen["value"]}
    if other_tag_values:
        result["other_tag_disagrees"] = True
        notes.append(f"NOTE: lower-priority tags report different value(s) {sorted(other_tag_values)}")

    # Only the SAME tag counts: a different tag in a later filing is a different concept.
    later = [c for c in candidates
             if c["rejected_reason"] == LATER_FILING and c["xbrl_tag"] == tag
             and abs(c["value"] - result["value"]) > RESTATEMENT_TOLERANCE]
    if later:
        result["possible_restatement"] = True
        details = ", ".join(f"{c['value']:,} in {c['accession_number']} (filed {c['filed_date']})" for c in later)
        notes.append(f"POSSIBLE RESTATEMENT: later 10-K reports {details}")

    result["selection_reason"] = "; ".join(notes)
    return result


def precise_value(candidates, chosen):
    """A precise value for the same tag and period if the chosen one is a rounded fact, else None."""
    if abs(chosen["value"]) < ROUNDED_MIN or chosen["value"] % ROUNDED_UNIT != 0:
        return None
    precise = [c["value"] for c in candidates
               if c["xbrl_tag"] == chosen["xbrl_tag"] and c["period_start"] == chosen["period_start"]
               and c["rejected_reason"] in (None, NOT_10K, LATER_FILING)
               and c["value"] % ROUNDED_UNIT != 0
               and abs(c["value"] - chosen["value"]) <= ROUNDED_UNIT / 2]
    if not precise:
        return None
    return Counter(precise).most_common(1)[0][0]


def select_from_later_filing(candidates, tags_in_priority):
    """LAST RESORT, used by the pipeline only after derivations: the own 10-K has no candidate
    and nothing could be derived. If a later 10-K reports this period (right duration), use the
    earliest one, clearly marked; otherwise MISSING."""
    later = [c for c in candidates if c["rejected_reason"] == LATER_FILING]
    for tag in tags_in_priority:
        tag_later = sorted((c for c in later if c["xbrl_tag"] == tag), key=lambda c: c["filed_date"])
        if tag_later:
            first = tag_later[0]
            result = empty_result(candidates, SELECTED)
            result.update({
                "value": first["value"], "unit": first["unit"], "source_tag": tag,
                "period_start": first["period_start"], "period_end": first["period_end"],
                "accession_number": first["accession_number"], "from_later_filing": True,
                "selection_reason": (f"FROM LATER FILING: the year's own 10-K has no {tag} fact for this period; "
                                     f"value from the next 10-K {first['accession_number']} (filed {first['filed_date']})"),
            })
            return result
    return empty_result(candidates, MISSING,
                        "No candidate from the year's own 10-K. " + summarize_rejections(candidates))


def summarize_rejections(candidates):
    """e.g. 'Rejected: 3 NOT_10K, 1 NOT_ANNUAL' (or 'No facts found' if empty)."""
    if not candidates:
        return "No facts found for any listed tag with this period end."
    counts = {}
    for c in candidates:
        counts[c["rejected_reason"]] = counts.get(c["rejected_reason"], 0) + 1
    return "Rejected: " + ", ".join(f"{n} {reason}" for reason, n in sorted(counts.items()))
