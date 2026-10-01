# Decisions

Format: date — decision. Alternatives. Reason.

## 2026-09-29 — Postgres settings as 5 separate env vars
- **Decision:** `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` in `.env`.
- **Alternatives:** one `DATABASE_URL` string.
- **Reason:** Docker Compose reads the same `.env` vars to create the database, so there is one source of truth for both the container and `src/db.py`.

## 2026-09-29 — SEC retry/backoff policy (Stage 1)
- **Decision:** retry on 403, 429, 500, 502, 503, 504 and network errors/timeouts; max 3 retries; wait 2s, 4s, 8s (or SEC's `Retry-After` header if sent, capped at 60s).
- **Alternatives:** 1s/2s/4s (faster, less polite); 5s/10s/20s (slower runs when something is truly broken).
- **Reason:** middle ground. Our 0.15s spacing already keeps us ~6-7 req/s, under SEC's 10 req/s limit, so retries should be rare; when they happen, backing off generously avoids making throttling worse.

## 2026-09-29 — On final failure, log and return None
- **Decision:** `fetch_json` logs an ERROR and returns `None` after retries are exhausted.
- **Alternatives:** raise a custom exception.
- **Reason:** matches the rule "log and skip": one failed company should not stop the whole pipeline. Callers must check for `None`.

## 2026-09-29 — 404 is not retried
- **Decision:** 404 (and any other non-retryable status) fails immediately with an ERROR log.
- **Alternatives:** retry every error the same way.
- **Reason:** 404 means the URL or CIK is wrong; retrying cannot fix it and only wastes time.

## 2026-09-29 — Stage 3 metrics
- **Decision:** revenue, operating_income, net_income (duration) + total_assets, stockholders_equity, cash (instant).
- **Alternatives:** include cost_of_revenue and gross_profit instead of equity.
- **Reason:** covers both fact types with tags Apple reports directly. Harder cases (derived liabilities, NCI equity, banks without gross profit) wait for Stage 6.

## 2026-09-29 — net_income uses NetIncomeLoss (parent only)
- **Decision:** `NetIncomeLoss` = net income attributable to the parent company.
- **Alternatives:** `ProfitLoss` (includes noncontrolling interest).
- **Reason:** it's the "net income" headline figure in 10-Ks and what an analyst means by net income. Revisit if a company only reports ProfitLoss.

## 2026-09-29 — Tag priority: first tag in the YAML list wins
- **Decision:** tags in `config/metrics.yaml` are in priority order; the first tag with an eligible candidate is used. If a lower-priority tag reports a different value, that's noted in the reason (not acted on).
- **Alternatives:** mark AMBIGUOUS whenever two tags disagree.
- **Reason:** simple and predictable; the note keeps the disagreement visible for review.

## 2026-09-29 — Restatements: keep the original, flag it
- **Decision:** always select the value from the fiscal year's own original 10-K, status SELECTED. If a later 10-K reports a different value for the same period, set `possible_restatement` and write "POSSIBLE RESTATEMENT: later 10-K reports X" in the reason.
- **Alternatives:** status AMBIGUOUS; or select the latest value.
- **Reason:** ground truth will be read from each year's own 10-K, so the original is what we're measuring. Restatements are legitimate, so blocking them (AMBIGUOUS) would hurt coverage for no accuracy gain. The flag lets confidence scoring (Stage 8) lower the score.

## 2026-09-29 — Annual duration = end − start, 350–380 days
- **Decision:** days = `end - start` (plain date subtraction). Annual if 350 ≤ days ≤ 380.
- **Alternatives:** `end - start + 1` (inclusive count).
- **Reason:** Apple's 52-week year = 363, 53-week year = 370; both inside the range either way. Matches explore.py output.

## 2026-09-29 — Stage 4: create only the tables needed now
- **Decision:** `db/schema.sql` creates companies, filings, candidates, financial_values. validation_results arrives in Stage 5, ground_truth_results in Stage 7.
- **Alternatives:** create all 6 tables up front.
- **Reason:** "don't build ahead": each table arrives with the code that fills it.

## 2026-09-29 — Re-runs replace a company's rows
- **Decision:** companies and filings are upserted (`ON CONFLICT ... DO UPDATE`). A company's candidates and financial_values are deleted and re-inserted in one transaction.
- **Alternatives:** keep history with a runs table and run_id on every row.
- **Reason:** the database always equals the latest run; simple to query and explain. One transaction means a crash can't leave half-saved data.

## 2026-09-29 — Money columns are NUMERIC
- **Decision:** `value` (and later expected/difference) use PostgreSQL `NUMERIC`.
- **Alternatives:** BIGINT (breaks on per-share values), DOUBLE PRECISION (floating-point rounding errors).
- **Reason:** exact decimals with no rounding, the standard for money. Essential in an accuracy project.

## 2026-09-29 — Add financial_values.possible_restatement
- **Decision:** new `BOOLEAN NOT NULL DEFAULT FALSE` column (not in the original CLAUDE.md table list; CLAUDE.md updated).
- **Alternatives:** keep the flag only in selection_reason text.
- **Reason:** lets you query flagged values directly; confidence scoring (Stage 8) can use it.

## 2026-09-29 — companies.sector = SEC SIC description
- **Decision:** fill `sector` from `sicDescription` in the submissions JSON (e.g. Apple = "Electronic Computers").
- **Alternatives:** a hand-written sector map (e.g. GICS sectors).
- **Reason:** comes straight from SEC data, no invented values. Revisit if Stage 6 needs a coarser grouping (e.g. "bank" for NOT_APPLICABLE rules).

## 2026-09-29 — Stage 5 checks
- **Decision:** 6 checks per company-year: balance_sheet_identity (A = L + E incl. NCI), cash <= total_assets, stockholders_equity <= total_assets, operating_income <= revenue, revenue > 0, total_assets > 0.
- **Alternatives:** only A = L + E (would validate nothing on real data until Stage 6); also a year-over-year >50% jump warning (not chosen: legitimate jumps like NVDA revenue would create noise).
- **Reason:** the simple part <= whole and sign checks run on Apple today and catch wrong-tag, wrong-period and sign errors. A = L + E starts running when Stage 6 adds total_liabilities and total_equity.

## 2026-09-29 — Equality tolerance: 0.1% of total assets
- **Decision:** A = L + E passes if |(L + E) − A| <= 0.1% × |A|.
- **Alternatives:** absolute $1M (too strict for giants like JPM); exact 0 (fails on pure rounding).
- **Reason:** scales with company size and absorbs rounding (10-Ks are presented in millions), while real errors are usually billions.

## 2026-09-29 — Skipped checks are stored with passed = NULL
- **Decision:** if an input is missing (or not SELECTED), save the check with passed NULL and message "SKIPPED: missing ...".
- **Alternatives:** don't save a row.
- **Reason:** makes it visible which checks never ran, needed for honest coverage reporting.

## 2026-09-29 — Failed checks don't change financial_values
- **Decision:** failures are only recorded in validation_results.
- **Alternatives:** downgrade involved values to AMBIGUOUS.
- **Reason:** keeps selection and validation separate, and a failed check can't tell which input is wrong. Stage 8 confidence scoring will use check results.

## 2026-09-29 — Stage 6: XOM uses the old CIK 34088
- **Decision:** `config/companies.yaml` overrides XOM → CIK 34088 (Exxon Mobil Corp).
- **Alternatives:** drop or replace XOM.
- **Reason:** in 2026 the XOM ticker moved to a new holding company, ExxonMobil Holdings Corp (CIK 2115436), which has no 10-Ks yet. The FY2023-25 10-Ks were filed by CIK 34088. Lesson: tickers are not stable identifiers; CIKs are.

## 2026-09-29 — Load extra submissions files until 3 10-Ks are found
- **Decision:** if `filings.recent` has fewer than 3 10-Ks, fetch `filings.files` newest-first (cached) and stop as soon as 3 are found.
- **Alternatives:** give JPM only its latest year.
- **Reason:** SEC's filing list is the authoritative source for reportDate. JPM needed 17 extra files (~400 KB each), downloaded once.

## 2026-09-29 — Banks: detection and NOT_APPLICABLE metrics
- **Decision:** a company is a bank if its SEC SIC code is 6020-6029. For banks, cost_of_revenue, gross_profit and operating_income are NOT_APPLICABLE. Cash stays strictly `CashAndCashEquivalentsAtCarryingValue`, so JPM cash = MISSING.
- **Alternatives:** add `CashAndDueFromBanks` as a cash fallback.
- **Reason:** banks have no cost of goods or gross profit by design. "Cash and due from banks" is a different concept from cash and cash equivalents, so filling it in would compare unlike things.

## 2026-09-29 — Gross profit is not derived
- **Decision:** if `GrossProfit` isn't reported (AMZN, WMT, CAT, XOM), status = MISSING.
- **Alternatives:** derive revenue − cost_of_revenue.
- **Reason:** companies that don't report gross profit often define their cost lines differently (e.g. AMZN excludes fulfillment). A derived number would not appear in the 10-K, so ground truth couldn't check it.

## 2026-09-29 — cost_of_revenue tag order: CostOfRevenue first; never CostsAndExpenses
- **Decision:** CostOfRevenue, CostOfGoodsAndServicesSold, CostOfGoodsSold.
- **Alternatives:** CostOfGoodsAndServicesSold first.
- **Reason:** CAT reports both: CostOfRevenue = $44.8B (the real line) and CostOfGoodsAndServicesSold = $49M (a small sub-line). Every other company reports only one of them. CostsAndExpenses is TOTAL costs, never cost of revenue.

## 2026-09-29 — net_income fallback: NetIncomeLossAvailableToCommonStockholdersBasic
- **Decision:** used only when NetIncomeLoss is absent (CAT).
- **Alternatives:** ProfitLoss (includes NCI); no fallback.
- **Reason:** CAT FY2025 = $8,884M = profit attributable to CAT shareholders, same meaning as NetIncomeLoss when there are no preferred dividends. ProfitLoss ($8,882M) includes NCI.

## 2026-09-29 — Equity derivation only when no NCI is reported
- **Decision:** if the company reports no `MinorityInterest` fact for the period, total_equity = stockholders_equity (either direction), is_derived = true. If NCI is reported, the missing one stays MISSING.
- **Alternatives:** leave MISSING always.
- **Reason:** without NCI the two equities are the same number. Needed so A = L + E runs for AAPL, MSFT, AMZN, NVDA, JPM. CAT reports NCI, so its stockholders_equity stays MISSING.

## 2026-09-29 — Liabilities derivation (from CLAUDE.md) and the circular check
- **Decision:** if `Liabilities` is missing: total_liabilities = LiabilitiesAndStockholdersEquity − total_equity (incl. NCI), is_derived = true. The A = L + E message says "partly circular" when liabilities are derived.
- **Alternatives:** skip A = L + E when liabilities are derived.
- **Reason:** follows CLAUDE.md. For derived liabilities the check only proves Assets = LiabilitiesAndStockholdersEquity, so the message says so rather than overclaiming (AMZN, WMT, KO).

## 2026-09-29 — revenue = total revenues: Revenues tag first (changes the Stage 3 order)
- **Decision:** revenue tags: Revenues, RevenueFromContractWithCustomerExcludingAssessedTax, SalesRevenueNet.
- **Alternatives:** keep RevenueFromContract... first (net sales).
- **Reason:** revenue = the income statement's top line. Only WMT reports both: Revenues = $713.2B (total revenues incl. membership income) vs $706.4B net sales. Consistent with NVDA, KO, CAT, JPM, XOM, which report only Revenues.

## 2026-09-29 — Restatement check compares the same tag only (bug fix)
- **Decision:** POSSIBLE RESTATEMENT only if a later 10-K reports a different value under the SAME tag as the chosen one.
- **Alternatives:** (previous behavior) any tag in the metric's list.
- **Reason:** the old rule produced 6 false flags, e.g. CAT's $160M CostOfGoodsAndServicesSold sub-line in a later filing was flagged as a restatement of $42.8B CostOfRevenue. A different tag is a different concept, not a restatement.

## 2026-09-29 — Stage 7: blind labeling
- **Decision:** the ground-truth template contains only keys (ticker, year, metric, period end, which 10-K) and blank label columns. No pipeline values or statuses.
- **Alternatives:** show the pipeline value next to the blank column.
- **Reason:** seeing our answer anchors the labeler and inflates measured accuracy. Blind labeling is standard in annotation studies.

## 2026-09-29 — Values entered as printed + scale
- **Decision:** `value_as_printed` (e.g. `416,161`, parentheses = negative) + `scale` (units/thousands/millions/billions); the code multiplies.
- **Alternatives:** full dollars.
- **Reason:** fewer typing errors (no counting zeros); a missed zero would look like a fake UNIT_MISMATCH.

## 2026-09-29 — Correct = within half a printed unit
- **Decision:** is_correct if |pipeline − expected| <= scale / 2 (e.g. $0.5M when printed in millions). A non-zero difference within that is labeled ROUNDING_DIFFERENCE but still correct.
- **Alternatives:** exact match; within 0.1%.
- **Reason:** anything within half a printed unit is invisible in the 10-K (display rounding). Anything bigger is a real difference.

## 2026-09-29 — Derived values are labeled by hand calculation (COMPUTED)
- **Decision:** when the 10-K doesn't print a line (e.g. AMZN total liabilities), the labeler adds up the lines and sets label_method = COMPUTED. The guide says NOT to use "total liabilities and equity − equity", which would repeat the pipeline's method.
- **Alternatives:** mark NOT_REPORTED and exclude derived values.
- **Reason:** an independent check of the derivations; the report shows READ vs COMPUTED accuracy separately.

## 2026-09-29 — Evaluation is fully recomputed; CSV is the source of truth
- **Decision:** `ground_truth_results.financial_value_id` uses ON DELETE CASCADE; `evaluate.py` deletes and rewrites all results each run. Two extra columns: gt_status and label_method.
- **Alternatives:** link by (company, year, metric) instead of id; keep evaluation history.
- **Reason:** solves the Stage 4 id problem simply: pipeline re-runs can't be blocked, and labels live in the CSV (in git), never only in the database. Re-run evaluate after each pipeline run.

## 2026-09-29 — Automatic error types: clear evidence only
- **Decision:** for a wrong value, in order: SIGN_ERROR (sign flipped), UNIT_MISMATCH (off by 1000x), PERIOD_MISMATCH (expected matches a NOT_ANNUAL candidate), WRONG_XBRL_TAG (matches another tag), RESTATEMENT (matches a later filing / 10-K/A). Otherwise UNCLASSIFIED (added to the taxonomy) for manual review. No value from pipeline: MISSING_VALUE, DUPLICATE_FACT (AMBIGUOUS and the answer was among the candidates), or NOT_APPLICABLE (status mismatch).
- **Alternatives:** label every error by hand.
- **Reason:** automatic where the evidence is unambiguous; UNCLASSIFIED keeps it honest rather than guessing.

## 2026-09-29 — Stage 8: confidence = 1.0 minus fixed penalties, set BEFORE labeling
- **Decision:** start at 1.0, subtract: failed validation check using the metric −0.4, possible restatement −0.3, derived value −0.2, substitute (fallback) tag −0.1, another tag reports a different value −0.1. Floor 0. Only SELECTED values get a score.
- **Alternatives:** HIGH/MEDIUM/LOW tiers; learn weights from labels (logistic regression).
- **Reason:** fully explainable per value. The weights were fixed while 0 of 300 rows were labeled, so the precision-vs-coverage curve can't be tuned to look good. Learning weights needs many more labels and a train/test split (future work).

## 2026-09-29 — "Fallback tag" = explicit substitute tags only
- **Decision:** `metrics.yaml` lists `fallback_tags` per metric (today only NetIncomeLossAvailableToCommonStockholdersBasic). Standard equivalent tags are never penalized.
- **Alternatives:** penalize any tag that isn't first in the list.
- **Reason:** the first version penalized AAPL/MSFT/AMZN/JNJ revenue and cost just because of list order (30 of 38 values at 0.9). List order says which tag to prefer when both exist, not that one is weaker. Changed before any labels existed.

## 2026-09-29 — Review queue: confidence < 0.8, plus every AMBIGUOUS
- **Decision:** `python src/confidence.py --review` lists AMBIGUOUS values and SELECTED values below 0.8.
- **Alternatives:** < 0.9 (includes every derived and fallback value).
- **Reason:** catches failed checks, restatements, and derived values with a second warning. A plain derived value (0.8) alone doesn't need a human.

## 2026-09-29 — Precision-vs-coverage definition
- **Decision:** only labeled rows with a value in the 10-K count. At threshold t, the pipeline answers every SELECTED value with confidence >= t. Coverage = answered / labeled values; precision = correct / answered. Saved to `docs/figures/precision_coverage.png`; the title warns when fewer than 30 labeled values exist (a rule of thumb, not a statistical test). The y-axis is zoomed to the data (floor on a round 10%); tick labels show the range.
- **Alternatives:** count MISSING/NOT_APPLICABLE rows in coverage; always start the y-axis at 0.
- **Reason:** the curve answers "if we only trust values above t, how many do we get and how often are they right?", the core trade-off of the research question.

## 2026-09-29 — Ground truth: a random hand-labeled sample of 30 values
- **Decision:** the ground-truth template will contain a random sample of 30 of the 300 values (fixed seed), labeled by hand from the 10-Ks. Replaces the all-300 template (and a brief plan for 150).
- **Alternatives:** all 300 (~10-12 h of labeling); 150; no accuracy measurement (consistency checks only); machine-read labels (violates the CLAUDE.md rule that only the human fills ground truth, and isn't independent).
- **Reason:** keeps an independent, human-verified accuracy number at ~1 hour of work. The cost is precision of the estimate: with n = 30 the README must report a confidence interval (e.g. 29/30 correct ≈ 83-99%), and per-metric or per-company breakdowns will be too small to draw conclusions from. Exact sampling design is decided in the Stage 7 catch-up.

## 2026-09-29 — Verification: automated document cross-check + small human spot-check (supersedes the 30-value sample)
- **Decision:** Claude builds an automated check of all 300 values against the printed financial statements in each 10-K, stored separately from ground truth and always called "machine-read". The human verifies ~5 Apple values by hand in `data/ground_truth.csv`. CLAUDE.md rule updated with this exception.
- **Alternatives:** 30-value hand sample (~1 h); automated check only (zero human verification); all-human labeling.
- **Reason:** the user chose not to do an hour of labeling. The automated check still tests the risky parts (right line = tag choice, right year = period choice) across all 300 values. Limitation to state in the README: it's an AI checking an AI-built pipeline, and the printed numbers come from the same filing as the XBRL facts; only the Apple spot-check is human-verified.

## 2026-09-29 — Run everything as `python -m src.X` (package style)
- **Decision:** `src/` is a package (`src/__init__.py`); imports are `from src import sec_client` / `from src.candidates import ...`; pytest uses `pythonpath = .`. Commands: `python -m src.pipeline --all`, `python -m src.explore --ticker AAPL --tag ...`, etc.
- **Alternatives:** keep `python src/x.py`.
- **Reason:** matches the project's stage prompts and standard Python practice. The old style no longer works.

## 2026-09-29 — explore.py shows every fact unfiltered, plus period_fy / fy_label_ok
- **Decision:** `explore.py --ticker --tag` prints ALL facts for the tag (all forms, all units), sorted by end date, with two added columns: `period_fy` (fiscal year of the period, from the 10-K period ends) and `fy_label_ok`. A period older than the earliest known 10-K, or more than a year after the latest, is `?` (never guessed).
- **Alternatives:** the earlier filtered sections (fy=2025 10-Ks only, etc.).
- **Reason:** the Stage 2 goal is to see the trap in the raw data; filtering hid most of it. The first version guessed the fiscal year for old periods and mislabeled JNJ's 2017 Q4 as FY2018; fixed and covered by a test.

## 2026-09-29 — Stage 5 catch-up: gross profit check, sign checks, core-metrics check
- **Decision:** add `gross_profit_identity` (revenue − cost_of_revenue = gross_profit, within 0.1% of revenue); `*_not_negative` for cost_of_revenue, total_liabilities, cash; `core_metrics_present` (revenue, net_income, total_assets must be SELECTED; never skipped; its `inputs` lists only the missing metrics so confidence doesn't penalize the ones found). 11 checks per company-year.
- **Alternatives:** exact gross-profit match; a duplicate-values check; a unit-is-USD check (not chosen: the pipeline only collects USD facts, so it could never fail and would inflate pass counts).
- **Reason:** covers the Stage 5 prompt's gross profit and sanity checks. Result on real data: 291 pass, 0 fail, 39 skipped; gross profit matched exactly in all 15 company-years where it could run.

## 2026-09-29 — Validation tests driven by fixture JSON, incl. planted errors
- **Decision:** `tests/fixtures/validation_cases.json` holds named cases (incl. assets 100 / liabilities 80 / equity 10 must fail); `BadCo` fixture (companyfacts + submissions) plants three errors (unbalanced sheet, gross profit mismatch, negative cash) and runs through the real selection + validation code.
- **Alternatives:** inline test dicts only.
- **Reason:** the Stage 5 prompt asks for fixture files with deliberately bad data. Since real data produced 0 failures, these tests are the proof that failures ARE caught.

## 2026-09-29 — Stage 6 catch-up: timing, request counts, status matrix
- **Decision:** `sec_client.stats` counts every real HTTP request (each retry counts) and every cache hit; the pipeline logs seconds, HTTP requests and cache hits per company and adds them to the `--all` summary. `--all` also prints a company x metric table: one letter per year, newest first (S selected, D derived, M missing, N not applicable, A ambiguous).
- **Alternatives:** count only successful downloads; a long-format table with one row per company-metric-year.
- **Reason:** the Stage 6 prompt asks for processing time, number of API requests, and a company x metric x status view. Counting retries shows true load on SEC. Measured: from cache ~0.05 s and 0 requests per company; AAPL with `--refresh` 1.44 s and 3 requests.

## 2026-09-29 — Stage 7 catch-up: machine-read document check (src/document_check.py)
- **Decision:** code reads each value from the printed 10-K: finds the row by label (ordered regex list per metric), takes the column whose HEADER YEAR matches the fiscal year (companies print years in either order: Apple newest first, Amazon oldest first), applies the printed scale (first unit word in the nearest bracket, e.g. "(In millions, except shares, which are in thousands)" = millions). If unsure it writes NOT_FOUND, never a guess. Output `data/document_check.csv`, same columns as the ground-truth file.
- **Alternatives:** Claude reads each statement by hand (not reproducible); reading the iXBRL tags (not independent of the pipeline).
- **Reason:** a different method from the pipeline (label + column vs tag + period), reproducible by anyone. Result: 264/300 read; pipeline agrees on 246/258 = 95.3%; all 18 disagreements triaged in `docs/document_check_triage.md` (16 reader errors, 2 pipeline coverage gaps: WMT gross profit printed only in MD&A).

## 2026-09-29 — Reader NOT tuned after seeing its disagreements
- **Decision:** the reader's known weakness (it takes the first matching label anywhere, including note tables about other entities) is documented and tested, not fixed after seeing results.
- **Alternatives:** restrict the reader to the primary statements now.
- **Reason:** changing the checker until it agrees with the pipeline would bias the result. The fixes made during development (scale bracket, header-year columns, year rows with labels, "(loss)" in labels) were parsing bugs that caused NOT_FOUND, found before any comparison with the pipeline was run.

## 2026-09-29 — ground_truth_results has a source column: 'human' or 'machine'
- **Decision:** one table, `source` column, UNIQUE (financial_value_id, source). `evaluate.py --source human|machine` evaluates, stores and plots each separately (`docs/figures/precision_coverage_<source>.png`), with the report title saying which one. The empty table was dropped and recreated with the new column.
- **Alternatives:** a separate table for machine results.
- **Reason:** one code path, never mixed, always labeled.

## 2026-09-29 — Human spot-check = 5 Apple FY2025 values
- **Decision:** `data/ground_truth.csv` now holds 5 blank rows: AAPL FY2025 revenue, net_income, total_assets, total_liabilities, cash (one 10-K, two statements). Replaced the 300-row template (verified empty before deleting).
- **Alternatives:** 5 random Apple values across years.
- **Reason:** ~10 minutes of human work; also covers the Stage 3 "done when" (Apple's numbers match the 10-K).

## 2026-09-29 — Stage 8 catch-up: APPROVE / REVIEW per value, threshold 0.8
- **Decision:** `financial_values.decision` = APPROVE if SELECTED and confidence >= 0.8, REVIEW if below or AMBIGUOUS, NULL when there is no value (MISSING / NOT_APPLICABLE). Same threshold as the review queue. Result today: 264 APPROVE, 0 REVIEW.
- **Alternatives:** 0.9 (27 derived values to REVIEW); 1.0 (38 to REVIEW).
- **Reason:** on the machine-read check, raising the threshold from 0.8 to 0.9 costs 8.3 points of coverage (97.7% → 89.4%) for 1.3 points of precision (95.3% → 96.6%), and triage traced all 4 derived-value disagreements to reader errors, not the pipeline. With only 3 score levels and a checker that has its own errors, these differences are too small to justify sending values to a human.

## 2026-09-29 — Confidence signals NOT extended after seeing results
- **Decision:** keep the pre-registered 5 penalties; don't add candidate count or a duration signal (both listed in the Stage 8 prompt).
- **Alternatives:** add both with small weights.
- **Reason:** duration can't discriminate: every selected value already passed the 350-380 day rule. Candidate count mostly measures how many later filings repeated a value (the newest year always has fewer), not reliability. And the machine-check results were already visible, so changing the score now would be tuning to them.

## 2026-09-29 — Precision/coverage at fixed thresholds 0.50-0.95; plot in docs/
- **Decision:** report every threshold 0.50, 0.55 ... 0.95 (as the Stage 8 prompt asks), with a note that the score has only 3 distinct values so many thresholds are identical; the plot groups identical points ("conf >= 0.50-0.80"). Plots move to `docs/precision_coverage_<source>.png` (was docs/figures/).
- **Alternatives:** only the distinct score levels.
- **Reason:** matches the prompt while being honest that the extra thresholds add no information.

## 2026-09-29 — Pin exact dependency versions
- **Decision:** `requirements.txt` pins the versions installed in `.venv` (requests 2.34.2, psycopg[binary] 3.3.6, python-dotenv 1.2.3, PyYAML 6.0.3, pandas 3.0.6, pytest 9.1.1, matplotlib 3.11.2). Verified with a fresh venv: installs cleanly and all tests pass.
- **Alternatives:** unpinned.
- **Reason:** reproducibility: a later release (e.g. pandas) could change behaviour or break the code.

## 2026-09-29 — Fix: noncontrolling interest reported as 0 counts as "no NCI" (fixed AFTER seeing check results)
- **Decision:** `derive_equity` fills stockholders_equity from total_equity (and vice versa) when NCI is not reported OR reported as exactly 0.
- **Alternatives:** leave the original rule; also compute parent equity = total − NCI when NCI > 0.
- **Reason:** NCI = 0 means there is no NCI, so the two equities are equal; the old rule was a logic bug (CAT FY2025). Disclosure: found by the machine-read check and fixed after seeing its results. Only CAT FY2025 changed (MISSING → 21,318M, now agreeing with the balance sheet). The total − NCI rule was not added (new rule, not decided).

## 2026-09-29 — Adjudicated accuracy (no confidence interval)
- **Decision:** `data/document_check_adjudication.csv` records each resolved disagreement (verdict, the value confirmed on the statement, evidence). `evaluate --source machine` reports raw agreement AND adjudicated accuracy: a value counts as correct if the checker agreed, or an adjudication says PIPELINE_CORRECT and the pipeline value still equals the confirmed value (stale verdicts stop counting automatically). Result: 259/259; of the 12 disagreements, all were parser errors.
- **Alternatives:** report only raw agreement (understates the pipeline: most disagreements were the checker's errors); add a Wilson 95% confidence interval (first version did: 98.5%-100%).
- **Reason / correction:** the confidence interval was removed after review. It assumes a random sample of independent values checked against ground truth, and this is none of those: the 259 are the values the parser could locate (likely the easier ones), they cluster in 30 filings, and 247 count as correct only because two readings of the same filing agreed. Also, 4 of the 259 (AMZN, KO derived liabilities) aren't printed; they were confirmed with the same subtraction the pipeline uses (a check of the inputs, not an independent match). Wilson interval code kept for a future random, hand-labeled sample.

## 2026-10-01 — Expand to 50 companies BEFORE the README (overrides "only if 0-9 are done")
- **Decision:** add 40 companies drawn at random from the S&P 500 (Wikipedia list, snapshot `config/sp500_snapshot_2026-10-01.csv`, one share class per CIK, seed 42; `python -m src.sample_companies --n 40 --seed 42 --snapshot ...`). Original 10 kept.
- **Alternatives:** README first; 25 or 100 companies; hand-picked by sector.
- **Reason:** with 10 companies the pipeline made no errors, so the confidence score couldn't be tested. A random sample avoids cherry-picking easy companies. Wikipedia is not an official S&P file; the dated snapshot makes the sample reproducible.

## 2026-10-01 — Fiscal-year label: company tag, fixed only when inconsistent
- **Decision:** keep the company's own fiscal-year label (SEC `fy` = the company's `dei:DocumentFiscalYearFocus`). If a company's last 3 labels are not exactly one year apart (duplicate or skipped), relabel that company's 10-Ks by the calendar year the period ends, keep the original in `fy_label_original`, and say so in every selection reason.
- **Alternatives:** always period-end year (breaks Home Depot's own convention: it calls the year ending Feb 1, 2026 "fiscal 2025"); key everything by period end.
- **Reason:** Salesforce tagged two different 10-Ks as 2025; CrowdStrike's labels go 2026, 2024, 2023. Both relabeled to 2026/2025/2024. No original-10 company affected.

## 2026-10-01 — Insurers: cost of revenue, gross profit, operating income NOT_APPLICABLE
- **Decision:** company type `insurer` = SIC 6300-6399 (carriers). Same not-applicable metrics as banks. Brokers (SIC 6411, e.g. Marsh McLennan) stay `standard`.
- **Alternatives:** MISSING.
- **Reason:** these concepts don't exist in an insurer's income statement (AIG, Prudential, Assurant).

## 2026-10-01 — Two more total-revenue tags (lowest priority)
- **Decision:** append `RevenueFromContractWithCustomerIncludingAssessedTax` (CrowdStrike) and `RegulatedAndUnregulatedOperatingRevenue` (DTE, a utility) to the revenue list.
- **Alternatives:** leave those revenues MISSING.
- **Reason:** both are total-revenue tags; lowest priority, so no effect on the other companies. Rejected as substitutes (different concepts): pre-tax income for operating income; cash incl. restricted cash for cash.

## 2026-10-01 — Fixes for the 50-company findings (made AFTER seeing results; disclosed)
The user delegated these choices ("do everything"); each took the recommended option. Results are reported both as found and after the fixes.
- **Restatement tolerance:** a later 10-K value counts as a possible restatement only if it differs by more than $0.5M (half a printed $1M). Removed the rounding-only false flags (AEP, CoStar): 59 → 36 flags. Alternative: no tolerance (old behaviour).
- **Mezzanine equity:** new helper tags (TemporaryEquity... / RedeemableNoncontrollingInterestEquityCarryingAmount). Derived liabilities = L&E − equity − mezzanine; balance check = liabilities + mezzanine + equity. Fixed Bunge's 3 derived-liability errors and Prudential's 2 false check failures. Alternative: leave as documented limitation.
- **Rounded narrative facts:** if the selected value is ≥ $1B and an exact multiple of $100M, and other filings report a precise value for the same tag and period within that rounding, use the precise value (`precision_corrected`, −0.1 confidence). The $1B floor was added after the first version wrongly "corrected" a genuine $100M value in a test (it would have swapped in a restated value). Fixed CoStar FY2024 cash; CoStar FY2023 cash can't be fixed (no precise value exists in SEC's data).
- **Later-filing fallback (last resort):** if the own 10-K has no fact and nothing can be derived, use the earliest later 10-K's value for that period (`from_later_filing`, −0.1 confidence). Runs AFTER derivations: the first version ran before them and replaced CoStar's exact derived equity with a rounded later value (caught by the document check). Fills 4 values (KEYS FY2023 net income, CVNA FY2023 operating income, PCAR FY2023 cost of revenue, REG FY2023 operating income). Alternative: keep MISSING (strict "own 10-K" rule).
- **Gross-profit check with another cost line:** passes if revenue − cost of revenue = gross profit, or if it matches after also subtracting `OtherCostOfOperatingRevenue` / `ExciseAndSalesTaxes` (Altria's excise taxes). Removed Altria's 3 false failures.
- **Two confidence penalties added** for the new flags (precision_corrected, from_later_filing). The original 5 penalties are unchanged.

## 2026-10-01 — Scope, accuracy and confidence intervals for the random sample
- **Decision:** the project's population is S&P 500 companies × 10 metrics × last 3 fiscal years. Coverage and accuracy with 95% intervals are reported for the 40 randomly drawn companies only (`python -m src.sample_accuracy`); the 10 hand-picked companies are reported separately. Intervals: cluster bootstrap over companies, 10,000 resamples, seed 0.
- **Every selected value has a verdict:** the parser agreed, or a recorded verdict in `data/document_check_adjudication.csv` (243 values the parser couldn't locate in the random 40, and 6 in the original 10, were each located in the own 10-K: matching labelled rows, unlabeled total rows, or the printed inputs of derived values).
- **Alternatives:** Wilson interval treating values as independent (too narrow: values in one company share filings and tagging habits); no interval (the earlier decision, when the compared values were not a random sample).
- **Reason:** a random sample of companies makes an interval meaningful; resampling whole companies respects that values within a company are correlated. Result: coverage 89.6% (86.0-93.0%), accuracy 99.6% (98.9-100.0%).
- **Disclosures:** (1) Regency Centers tags property NOI as OperatingIncomeLoss: 3 errors, open. (2) Walmart's derived liabilities (original 10) were off by ~$293M of redeemable NCI before the mezzanine fix; the earlier "0 pipeline errors in the original 10" covered only the values the parser compared. (3) The fixes were designed on the same 40 companies, so the accuracy estimate is optimistic.
