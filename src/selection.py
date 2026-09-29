"""Pick one value per (company, fiscal year, metric) from its candidates, with a reason."""

from candidates import LATER_FILING

SELECTED = "SELECTED"
MISSING = "MISSING"
AMBIGUOUS = "AMBIGUOUS"


def select(candidates, tags_in_priority):
    """Choose one eligible candidate.

    Rules:
    1. Eligible = rejected_reason is None (own original 10-K, right period, annual if duration).
    2. Go through tags in priority order; the first tag with eligible candidates wins.
    3. If that tag has more than one distinct value -> AMBIGUOUS.
    4. Note (don't act on) lower-priority tags with a different value.
    5. If a later 10-K reports a different value for the same period -> flag POSSIBLE RESTATEMENT.
    """
    result = {
        "status": MISSING,
        "value": None,
        "unit": None,
        "source_tag": None,
        "period_start": None,
        "period_end": None,
        "accession_number": None,
        "candidate_count": len(candidates),
        "possible_restatement": False,
        "selection_reason": "",
    }

    eligible = [c for c in candidates if c["rejected_reason"] is None]
    if not eligible:
        result["selection_reason"] = "No candidate from the year's own 10-K. " + summarize_rejections(candidates)
        return result

    for tag in tags_in_priority:
        tag_candidates = [c for c in eligible if c["xbrl_tag"] == tag]
        if tag_candidates:
            break

    values = sorted({c["value"] for c in tag_candidates})
    if len(values) > 1:
        result["status"] = AMBIGUOUS
        result["source_tag"] = tag
        result["selection_reason"] = f"{tag} has {len(values)} different values in the own 10-K: {values}"
        return result

    chosen = tag_candidates[0]
    result.update({
        "status": SELECTED,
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
        notes.append(f"NOTE: lower-priority tags report different value(s) {sorted(other_tag_values)}")

    later = [c for c in candidates
             if c["rejected_reason"] == LATER_FILING and c["value"] != chosen["value"]]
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
