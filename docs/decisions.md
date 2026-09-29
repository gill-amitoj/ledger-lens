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
