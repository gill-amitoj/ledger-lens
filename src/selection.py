"""Pick one value per (company, fiscal year, metric) from its candidates, with a reason."""

from src.candidates import LATER_FILING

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
    4. Note (don't act on) lower-priority tags with a different value.
    5. If a later 10-K reports a different value for the same period AND same tag
       -> flag POSSIBLE RESTATEMENT.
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

    other_tag_values = {c["value"] for c in eligible if c["xbrl_tag"] != tag and c["value"] != chosen["value"]}
    if other_tag_values:
        result["other_tag_disagrees"] = True
        notes.append(f"NOTE: lower-priority tags report different value(s) {sorted(other_tag_values)}")

    # Only the SAME tag counts: a different tag in a later filing is a different concept.
    later = [c for c in candidates
             if c["rejected_reason"] == LATER_FILING and c["xbrl_tag"] == tag
             and c["value"] != chosen["value"]]
    if later:
        result["possible_restatement"] = True
        details = ", ".join(f"{c['value']:,} in {c['accession_number']} (filed {c['filed_date']})" for c in later)
        notes.append(f"POSSIBLE RESTATEMENT: later 10-K reports {details}")

    result["selection_reason"] = "; ".join(notes)
    return result


def summarize_rejections(candidates):
    """e.g. 'Rejected: 3 NOT_10K, 1 NOT_ANNUAL' (or 'No facts found' if empty)."""
    if not candidates:
        return "No facts found for any listed tag with this period end."
    counts = {}
    for c in candidates:
        counts[c["rejected_reason"]] = counts.get(c["rejected_reason"], 0) + 1
    return "Rejected: " + ", ".join(f"{n} {reason}" for reason, n in sorted(counts.items()))
