# Problems log

## 2026-09-29 — Submissions JSON is paginated for long filing histories
- **What:** `filings.recent` in `submissions/CIK##########.json` holds at least the last year of filings or 1,000 filings, whichever is more. Older filings are in extra files listed under `filings.files`.
- **Impact:** probably none for most of our 10 companies. But heavy filers (e.g. JPM files thousands of 424B2 prospectuses) may have 10-Ks from 2-3 years ago outside `recent`.
- **Status:** not handled yet. Check when expanding to 10 companies (Stage 6); if a 10-K is missing, also load the extra files.
