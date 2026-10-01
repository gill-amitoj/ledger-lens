# LedgerLens — Project Instructions for Claude Code

## What this project is
LedgerLens extracts standardized financial metrics (revenue, net income, assets, etc.)
from SEC EDGAR XBRL data, selects the correct fact among many candidates, validates it
with accounting checks, scores confidence, and evaluates accuracy against a
HUMAN-labeled ground truth set.

Research question: How reliably can standardized financial metrics be automatically
selected and validated from SEC XBRL data?

## How to work with me (read this first)
I am learning. I must be able to explain every part of this project in an interview.
- Work on ONE stage at a time (see Roadmap). Do not build ahead.
- Before writing code for a stage, give me a short plan (5-10 lines) and wait for "go".
- Whenever you make a judgment call (a tolerance, a tag choice, a threshold, a tie-break
  rule), STOP and show me the options with trade-offs. I decide. Record the decision in
  `docs/decisions.md` (date, decision, alternatives, reason).
- After finishing a stage, explain what you built in plain language, list the files you
  changed, and tell me how to run and check it myself.
- Keep code simple and readable. No clever abstractions. Prefer plain functions.
- Never invent financial values, expected results, or accuracy numbers. If something is
  unknown, say so.
- NEVER create, fill, or edit values in `data/ground_truth.csv`. Only I fill that file,
  by reading the actual 10-K documents. You may create the empty template and the code
  that reads it.
- Exception (decided 2026-09-29): Claude may build an AUTOMATED cross-check of pipeline
  values against the printed 10-K statements, stored separately (e.g.
  `data/document_check.csv`) and always described as machine-read, never as ground truth.
  Human ground truth = a small Apple spot-check that I do myself.

## Tech stack
- Python 3.11+, virtual environment in `.venv`
- `requests` for HTTP, `psycopg[binary]` for PostgreSQL (plain SQL, no ORM),
  `python-dotenv`, `pyyaml`, `pandas`, `pytest`, `matplotlib`
- PostgreSQL 16 via Docker Compose
- Python `logging` module, never bare `print()` for pipeline status

## SEC access rules (mandatory)
- Every request sends header `User-Agent` from env var `SEC_USER_AGENT`
  (format: "Firstname Lastname email@example.com"). Refuse to run if it's missing.
- Max 10 requests/second. Use a simple limiter (sleep >= 0.15s between requests).
- Retry with exponential backoff on 429/403/5xx, max 3 retries, then log and skip.
- Cache every downloaded JSON in `data/raw/`. Always read from cache if it exists.
  Add a `--refresh` flag to force re-download.

Endpoints:
- Ticker → CIK: `https://www.sec.gov/files/company_tickers.json`
- Filing list: `https://data.sec.gov/submissions/CIK##########.json` (CIK zero-padded to 10 digits)
- XBRL facts: `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`

## Known data traps (the core of this project)
1. **The `fy` field is the fiscal year of the FILING, not of the fact.** A FY2025 10-K
   contains FY2025, FY2024, and FY2023 values, all tagged `fy=2025`. Never select by
   `fy` alone. Select by the fact's `end` date (and `start` for durations) matching the
   10-K's period end (`reportDate` in the submissions JSON).
2. **Instant vs duration facts.** Balance-sheet items (assets, liabilities, equity, cash)
   are instant facts (only `end`). Income-statement items are duration facts
   (`start` + `end`). Annual duration = 350-380 days (52/53-week years exist).
   Quarterly or YTD durations must be rejected.
3. **Same value appears in multiple filings.** Prefer the fact from the fiscal year's
   own original 10-K. If a later filing reports a different value for the same period,
   flag it as a possible RESTATEMENT; don't silently pick one.
4. **Different tags for the same metric.** Revenue may be
   `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`,
   `SalesRevenueNet` (older filings), etc. Tag lists live in `config/metrics.yaml`.
5. **`Liabilities` is often not reported.** It may be derived as
   `LiabilitiesAndStockholdersEquity - total equity (incl. NCI)`. Mark derived values
   with `is_derived = true`.
6. **Two kinds of equity.** `StockholdersEquity` excludes noncontrolling interest;
   `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest` includes it.
   The balance check Assets = Liabilities + Equity must use equity INCLUDING NCI.
7. **Banks don't have some metrics** (gross profit, cost of revenue). Use status
   `NOT_APPLICABLE`, which is different from `MISSING`.
8. **Non-calendar fiscal years** (Apple ends ~late Sept, Microsoft June, Walmart Jan).
   Do not rely on the `frame` field (calendar-aligned) for fiscal-year selection.
9. Ignore 10-K/A amendments in the first version; log that they exist.

## Fiscal year convention
`fiscal_year` = the fiscal year label the company uses in its own 10-K for that period
(the `fy` of the 10-K whose `reportDate` equals the period end). Always also store
`period_start` and `period_end` so the label can be audited.

## Scope (do NOT expand without my approval)
Companies (50, approved 2026-10-01): the original 10 (AAPL, MSFT, AMZN, WMT, NVDA, JPM, JNJ,
XOM, CAT, KO) + 40 drawn at random (seed 42) from the S&P 500 snapshot
`config/sp500_snapshot_2026-10-01.csv`; full list in `config/companies.yaml`.
Fiscal years: last 3 completed fiscal years per company
Metrics (10): revenue, cost_of_revenue, gross_profit, operating_income, net_income,
total_assets, total_liabilities, total_equity (incl. NCI), stockholders_equity (parent),
cash (CashAndCashEquivalentsAtCarryingValue)

## Repository layout (create files only when a stage needs them)
```
ledgerlens/
  CLAUDE.md  README.md  requirements.txt  .env.example  .gitignore  docker-compose.yml
  config/metrics.yaml
  db/schema.sql
  docs/decisions.md  docs/problems_log.md
  src/
    sec_client.py      # HTTP, User-Agent, rate limit, cache
    companies.py       # ticker -> CIK, 10-K list with reportDate
    candidates.py      # all candidate facts for (company, year, metric)
    selection.py       # pick one candidate + reason
    validation.py      # accounting + sanity checks
    confidence.py      # heuristic score
    db.py              # connection + inserts
    evaluate.py        # compare to data/ground_truth.csv
    pipeline.py        # CLI entry point
  tests/  (use small fixture JSON files in tests/fixtures/, never hit the network)
  data/raw/  (gitignored cache)   data/ground_truth.csv (human-filled)
```

## Database tables (db/schema.sql)
- companies(id, cik, ticker, name, sector)
- filings(id, company_id, accession_number, form_type, filing_date, report_date, fiscal_year)
- candidates(id, company_id, fiscal_year, metric, xbrl_tag, value, unit, period_start,
  period_end, form, accession_number, filed_date, rejected_reason)
- financial_values(id, company_id, filing_id, fiscal_year, metric, value, unit,
  period_start, period_end, source_tag, is_derived, status, selection_reason,
  candidate_count, possible_restatement, confidence, decision, created_at)
  decision ∈ {APPROVE, REVIEW} (NULL when there is no value)
  status ∈ {SELECTED, MISSING, NOT_APPLICABLE, AMBIGUOUS}
- validation_results(id, company_id, fiscal_year, check_name, passed, expected, actual,
  difference, tolerance, message)
- ground_truth_results(id, financial_value_id, gt_status, label_method, expected_value,
  difference, relative_error, is_correct, error_type)

## Error taxonomy
PERIOD_MISMATCH, UNIT_MISMATCH, DUPLICATE_FACT, WRONG_XBRL_TAG, MISSING_VALUE,
SIGN_ERROR, ROUNDING_DIFFERENCE, ACCOUNTING_INCONSISTENCY, RESTATEMENT, NOT_APPLICABLE,
UNCLASSIFIED (wrong, but no clear automatic cause; review by hand)

## Roadmap (one stage at a time)
0. Setup (repo, venv, Docker Postgres, .env, .gitignore)
1. SEC client with caching
2. Exploration script: print raw candidates so I can SEE the fiscal-year trap
3. Candidate listing + selection for 6 metrics, AAPL only
4. Database schema + storing results
5. Validation checks + unit tests
6. Expand to 10 companies and 10 metrics
7. Ground-truth template + evaluation (I fill the values by hand)
8. Confidence score, review queue, precision-vs-coverage curve
9. README with real results and limitations
Later (only if 0-9 are done): more companies/metrics, dashboard.

Current stage: 9 done (README written 2026-10-01, after expanding to 50 companies). Next: "Later" items only with my approval.
