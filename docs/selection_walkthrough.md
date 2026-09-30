# How one value is chosen: Apple FY2024 revenue, step by step

All rows are real output (SEC data downloaded 2026-09-29). Reproduce with:

```
python -m src.pipeline --ticker AAPL --no-db --show-candidates revenue
python -m src.explore --ticker AAPL
```

## Step 1: find the 10-K and its period end (`companies.py`)

From Apple's filing list (`submissions` JSON), the three most recent 10-Ks:

| fiscal_year | report_date | filing_date | accession_number |
|---|---|---|---|
| 2025 | 2025-09-27 | 2025-10-31 | 0000320193-25-000079 |
| 2024 | **2024-09-28** | 2024-11-01 | **0000320193-24-000123** |
| 2023 | 2023-09-30 | 2023-11-03 | 0000320193-23-000106 |

So FY2024 = the period ending **2024-09-28**, and its own 10-K is **0000320193-24-000123**.
`fiscal_year` = the `fy` carried by the facts inside that 10-K (2024). We never use `fy` to
pick facts, only to *label* the 10-K.

## Step 2: try the metric's tags in order (`config/metrics.yaml`)

revenue tags, in priority order: `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`,
`SalesRevenueNet`. Apple has no `Revenues` or `SalesRevenueNet` facts ending 2024-09-28, so
every candidate comes from `RevenueFromContractWithCustomerExcludingAssessedTax`.

## Step 3: collect candidates by PERIOD END, not by `fy` (`candidates.py`)

Apple has **117** facts for that tag (see `docs/fy_trap.md`). Only **2** end on 2024-09-28:

| xbrl_tag | value | start | end | days | form | accession | filed | fy | rejected_reason |
|---|---|---|---|---|---|---|---|---|---|
| RevenueFromContract... | 391,035,000,000 | 2023-10-01 | 2024-09-28 | 363 | 10-K | 0000320193-24-000123 | 2024-11-01 | 2024 | *(eligible)* |
| RevenueFromContract... | 391,035,000,000 | 2023-10-01 | 2024-09-28 | 363 | 10-K | 0000320193-25-000079 | 2025-10-31 | 2025 | LATER_FILING |

The other 115 facts (other years, quarters, YTD periods, FY2024 facts labelled `fy = 2025`...)
never become candidates because their end date is different.

## Step 4: reject what can't be the answer (`candidates.py`, in this order)

1. `AMENDMENT` if from a 10-K/A; `NOT_10K` if from a 10-Q/8-K. Both rows are 10-Ks: pass.
2. `NOT_ANNUAL` if a duration isn't 350-380 days. Both are 363 days (52-week year): pass.
3. `LATER_FILING` if not from the year's own 10-K. Row 2 comes from the FY2025 10-K: rejected
   (but kept, for the restatement check).

Result: **1 eligible candidate**. The pipeline prints `2 candidates: 1 eligible, 1 LATER_FILING`.

## Step 5: pick one (`selection.py`)

- First tag with an eligible candidate: `RevenueFromContractWithCustomerExcludingAssessedTax`.
- It has one distinct value, so not AMBIGUOUS: **SELECTED, 391,035,000,000**.
- Lower-priority tags with a different value? None.
- Restatement check: the later 10-K reports the **same** value under the **same** tag, so no flag.

Reason stored: `RevenueFromContractWithCustomerExcludingAssessedTax from own 10-K 0000320193-24-000123`.

## Step 6: derive, validate, score

- Derivations (`derivations.py`): not needed; revenue was reported.
- Validation (`validation.py`): revenue > 0 passes; operating_income <= revenue passes.
- Confidence (`confidence.py`): no warning signs, **1.0**.

## Contrast: the duration check doing real work (JNJ FY2023 revenue)

JNJ's FY2023 10-K (period end 2023-12-31) has 4 candidates:

| value | start | end | days | form | accession | fy | rejected_reason |
|---|---|---|---|---|---|---|---|
| 85,159,000,000 | 2023-01-02 | 2023-12-31 | 363 | 10-K | 0000200406-24-000013 | 2023 | *(eligible)* |
| 85,159,000,000 | 2023-01-02 | 2023-12-31 | 363 | 10-K | 0000200406-25-000038 | 2024 | LATER_FILING |
| 85,159,000,000 | 2023-01-02 | 2023-12-31 | 363 | 10-K | 0000200406-26-000016 | 2025 | LATER_FILING |
| 21,395,000,000 | 2023-10-02 | 2023-12-31 | 90 | 10-K | 0000200406-24-000013 | 2023 | **NOT_ANNUAL** |

The fourth row is Q4 only, from the same 10-K, same end date, same `fy`. Matching on end date
alone would give two different values (AMBIGUOUS, or worse, the wrong one). The 350-380 day
check removes it, and the selection is 85,159,000,000.

## Across all 10 companies

`python -m src.pipeline --all` totals: **872 candidates** for the 10 metrics:
245 eligible, 404 `NOT_10K`, 220 `LATER_FILING`, 3 `NOT_ANNUAL`.
