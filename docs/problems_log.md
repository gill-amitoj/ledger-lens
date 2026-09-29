# Problems log

## 2026-09-29 — Submissions JSON is paginated for long filing histories
- **What:** `filings.recent` in `submissions/CIK##########.json` holds at least the last year of filings or 1,000 filings, whichever is more. Older filings are in extra files listed under `filings.files`.
- **Impact:** probably none for most of our 10 companies. But heavy filers (e.g. JPM files thousands of 424B2 prospectuses) may have 10-Ks from 2-3 years ago outside `recent`.
- **Status:** not handled yet. Check when expanding to 10 companies (Stage 6); if a 10-K is missing, also load the extra files.

## 2026-09-29 — Replace-on-rerun will conflict with ground_truth_results (Stage 7)
- **What:** re-running the pipeline deletes and re-inserts financial_values, so their ids change. ground_truth_results (Stage 7) will reference financial_value_id.
- **Impact now:** none (the table doesn't exist yet).
- **Status:** decide in Stage 7, e.g. recompute evaluation after every run, or link ground truth by (company, fiscal_year, metric) instead of by id.

## 2026-09-29 — Two 10-Ks with the same fiscal_year label would collide
- **What:** `pipeline.save_company_run` maps filings by fiscal_year. If a company changes its fiscal year-end, two 10-Ks could share a label and one would overwrite the other.
- **Impact now:** none for Apple.
- **Status:** check for duplicates across the 10 companies in Stage 6; if found, key by accession number instead.
