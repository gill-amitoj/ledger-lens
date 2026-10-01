# Problems log

## 2026-09-29 — Submissions JSON is paginated for long filing histories
- **What:** `filings.recent` in `submissions/CIK##########.json` holds at least the last year of filings or 1,000 filings, whichever is more. Older filings are in extra files listed under `filings.files`.
- **Impact:** probably none for most of our 10 companies. But heavy filers (e.g. JPM files thousands of 424B2 prospectuses) may have 10-Ks from 2-3 years ago outside `recent`.
- **Status:** RESOLVED in Stage 6. Confirmed: JPM had only 1 of 3 10-Ks in `recent`. `companies.find_last_n_10ks` now loads extra files until 3 are found (17 files for JPM).

## 2026-09-29 — Replace-on-rerun will conflict with ground_truth_results (Stage 7)
- **What:** re-running the pipeline deletes and re-inserts financial_values, so their ids change. ground_truth_results (Stage 7) will reference financial_value_id.
- **Impact now:** none (the table doesn't exist yet).
- **Status:** RESOLVED in Stage 7: ON DELETE CASCADE + evaluation fully recomputed from the CSV each run.

## 2026-09-29 — Two 10-Ks with the same fiscal_year label would collide
- **What:** `pipeline.save_company_run` maps filings by fiscal_year. If a company changes its fiscal year-end, two 10-Ks could share a label and one would overwrite the other.
- **Impact now:** none for Apple.
- **Status:** checked in Stage 6: no duplicate fiscal_year labels among the 10 companies' 10-Ks. Not fixed; revisit if new companies are added.

## 2026-09-29 — XOM ticker points to a new CIK with no 10-Ks
- **What:** `company_tickers.json` maps XOM → CIK 2115436 (ExxonMobil Holdings Corp, created in a 2026 reorganization). It has only 10-Qs/8-Ks so far.
- **Status:** RESOLVED with a CIK override (34088) in `config/companies.yaml`.
- **Future:** XOM's FY2026 10-K will likely be filed under the NEW CIK, so "last 3 years" will then span two CIKs. Not handled.

## 2026-09-29 — Restatement flag compared different tags (bug, found in Stage 6)
- **What:** the Stage 3 restatement check compared the chosen value with later filings under ANY tag in the metric's list. With 10 companies it produced 6 false flags (CAT cost of revenue, JPM net income, WMT revenue).
- **Status:** FIXED: same tag only. Test `test_restatement_only_compares_same_tag` added. After the fix: 0 flags across 10 companies.

## 2026-09-29 — XOM "revenue" includes other income (watch in ground truth)
- **What:** XOM's `Revenues` tag = "Total revenues and other income" (includes equity-affiliate income and other income), not only sales. XOM doesn't tag RevenueFromContractWithCustomer for its own periods.
- **Status:** not a bug; the tag is what XOM reports as its top line. When filling ground truth, record which line you used.

## 2026-09-29 — Some metrics are genuinely not reported
- **What:** JNJ and XOM report no operating income; AMZN, WMT, CAT, XOM no gross profit; XOM no cost of revenue; CAT no parent-only stockholders' equity (NCI exists); JPM no CashAndCashEquivalentsAtCarryingValue.
- **Status:** correct MISSING (27 values). Counts against coverage, not accuracy.

## 2026-09-29 — Equity derivation treats NCI = 0 as "NCI present" (found by the document check)
- **What:** `derivations.derive_equity` only fills stockholders_equity from total_equity when NO MinorityInterest fact exists. CAT tagged MinorityInterest = 0 for 2025-12-31, so the pipeline left CAT FY2025 stockholders_equity MISSING although parent equity = total equity = 21,318M. For FY2024/2023 CAT's NCI was 3M / 9M; parent equity (total − NCI) isn't printed and isn't computed by the pipeline.
- **Impact:** 3 MISSING values that could be filled (1 by treating NCI = 0 as no NCI, 2 by computing total − NCI).
- **Status:** PARTLY FIXED (after seeing the check results, disclosed): NCI reported as exactly 0 now counts as no NCI, so CAT FY2025 stockholders_equity = 21,318M (derived), matching the balance sheet. Test `test_nci_reported_as_zero_counts_as_no_nci`. CAT FY2024/2023 (NCI 3M / 9M) stay MISSING: computing total − NCI would be a new derivation rule, not decided.

## 2026-09-29 — WMT gross profit printed only in MD&A
- **What:** Walmart prints gross profit in MD&A ("Consolidated Results of Operations") but doesn't tag GrossProfit in XBRL. The pipeline (tag-based) reports MISSING for all 3 years.
- **Status:** by design (decision: gross profit is not derived). Counted as a coverage gap.

## 2026-10-01 — Findings from the 50-company expansion (status updated after the fixes, see decisions.md)
1. **Rounded narrative facts (CoStar cash FY2024/2023): 2 pipeline errors. FY2024 FIXED; FY2023 NOT fixable (no precise value in SEC data, both 10-Ks carry the rounded fact).** The 10-K tags cash twice: "4,681.0" (balance sheet) and "$4.7 billion" (narrative, decimals=-8). SEC companyfacts keeps one fact per filing/period and kept the rounded one. Off by 19M / 16M (~0.4%).
2. **Derived liabilities include mezzanine equity (Bunge): 3 small pipeline errors. FIXED.** Bunge's total is "Total liabilities, redeemable noncontrolling interest and equity", so L&E − equity includes redeemable NCI (1M, 4M, 53M).
3. **Balance check ignores mezzanine equity (Prudential): 2 false check failures. FIXED.** Assets = liabilities + mezzanine (redeemable NCI 2,794M / 1,939M) + equity; the check omits the middle term.
4. **Restatement check has no tolerance: ~23 false flags (AEP 11, CoStar 12). FIXED ($0.5M tolerance).** Own 10-K reports e.g. 2,967.1M, later 10-Ks round to 2,967M. Real recasts (DuPont, News Corp, AIG, Coinbase, Hubbell, CrowdStrike, Prudential) are correctly flagged.
5. **Gross-profit identity doesn't fit companies with excise taxes (Altria): 3 false check failures. FIXED.** Altria subtracts excise taxes as a separate line, so revenue − cost of sales ≠ gross profit by 3-4B.
6. **Own 10-K lacks the fact (Keysight FY2023 net income): coverage gap. FIXED by the last-resort later-filing rule (marked in the reason).** Only later 10-Ks report it (1,057M); the pipeline correctly doesn't use them for the original year.
7. **Banks without a total-revenue tag (Regions): coverage gap, OPEN,** making the core-metrics check fail 3 times.
8. **SEC `fy` labels wrong at the source (Salesforce, CrowdStrike):** FIXED by the label rule (see decisions.md).
