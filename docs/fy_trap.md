# The fiscal-year trap, in real data

All rows below are copied from real output of `src/explore.py` (SEC companyfacts JSON,
downloaded 2026-09-29). Reproduce them with:

```
python -m src.explore --ticker AAPL --tag RevenueFromContractWithCustomerExcludingAssessedTax
python -m src.explore --ticker JNJ --tag RevenueFromContractWithCustomerExcludingAssessedTax
```

Two columns are added by the script, not by SEC:
- `period_fy`: the fiscal year the fact's **period** belongs to, worked out from the
  company's 10-K period end dates (Apple's fiscal years end in late September).
- `fy_label_ok`: does SEC's `fy` field equal `period_fy`? `?` = can't tell, because the
  period is outside the 10-Ks in SEC's main filing list.

## 1. `fy` is the fiscal year of the FILING, not of the fact

Every Apple revenue fact labelled `fy = 2025` (13 of Apple's 117 revenue facts):

| val | start | end | days | fy | fp | form | period_fy | fy_label_ok |
|---|---|---|---|---|---|---|---|---|
| 383,285,000,000 | 2022-09-25 | 2023-09-30 | 370 | 2025 | FY | 10-K | 2023 | **NO** |
| 119,575,000,000 | 2023-10-01 | 2023-12-30 | 90 | 2025 | Q1 | 10-Q | 2024 | **NO** |
| 210,328,000,000 | 2023-10-01 | 2024-03-30 | 181 | 2025 | Q2 | 10-Q | 2024 | **NO** |
| 90,753,000,000 | 2023-12-31 | 2024-03-30 | 90 | 2025 | Q2 | 10-Q | 2024 | **NO** |
| 296,105,000,000 | 2023-10-01 | 2024-06-29 | 272 | 2025 | Q3 | 10-Q | 2024 | **NO** |
| 85,777,000,000 | 2024-03-31 | 2024-06-29 | 90 | 2025 | Q3 | 10-Q | 2024 | **NO** |
| 391,035,000,000 | 2023-10-01 | 2024-09-28 | 363 | 2025 | FY | 10-K | 2024 | **NO** |
| 124,300,000,000 | 2024-09-29 | 2024-12-28 | 90 | 2025 | Q1 | 10-Q | 2025 | yes |
| 219,659,000,000 | 2024-09-29 | 2025-03-29 | 181 | 2025 | Q2 | 10-Q | 2025 | yes |
| 95,359,000,000 | 2024-12-29 | 2025-03-29 | 90 | 2025 | Q2 | 10-Q | 2025 | yes |
| 313,695,000,000 | 2024-09-29 | 2025-06-28 | 272 | 2025 | Q3 | 10-Q | 2025 | yes |
| 94,036,000,000 | 2025-03-30 | 2025-06-28 | 90 | 2025 | Q3 | 10-Q | 2025 | yes |
| 416,161,000,000 | 2024-09-29 | 2025-09-27 | 363 | 2025 | FY | 10-K | 2025 | yes |

**Why selecting by `fy` alone gives wrong answers:**
- `fy = 2025` is attached to **13 different numbers**, from $85.8B (one quarter) to
  $416.2B (the year). 7 of them describe FY2023 or FY2024.
- Even "`fy = 2025` AND `form = 10-K` AND `fp = FY`" still leaves **3 rows**: FY2023
  ($383.3B), FY2024 ($391.0B) and FY2025 ($416.2B). A naive filter could return any of
  them, and "take the first one" would return FY2023's revenue as FY2025's.
- Across all 117 Apple revenue facts, **62 have an `fy` label that is not the fiscal year of
  their period**. JNJ: 51 of 106 known. XOM (`Revenues`): 37 of 75 known.
- The only correct rule: match the fact's **period** (`end`, plus `start` for durations)
  to the 10-K's `reportDate`. For FY2025 that is `end = 2025-09-27`, `start = 2024-09-29`:
  exactly one row, $416,161,000,000.

## 2. Why does one 10-K contain three years of revenue?

SEC rules (Regulation S-X) require a 10-K's financial statements to show the income
statement for the **current and two prior fiscal years** (and the balance sheet for two
year-ends), so readers can compare. XBRL tags every number in those statements, and
every tagged number in the FY2025 10-K gets that filing's `fy = 2025`. Result: FY2023 and
FY2024 revenue show up again with `fy = 2025` (rows 1 and 7 above).

The same happens in 10-Qs: each quarterly report repeats the same quarter of the prior
year, labelled with the new filing's `fy` (e.g. Q1 of FY2024, $119,575M, appears with
`fy = 2025` from the FY2025 Q1 10-Q).

And because each value is repeated by later filings, the same number appears many times:
FY2023 revenue ($383,285M) appears in the FY2023, FY2024 and FY2025 10-Ks, labelled
`fy` 2023, 2024 and 2025. That's why the pipeline prefers the fiscal year's **own original
10-K** and treats the repeats as restatement checks.

## 3. What's a quarterly fact doing in a 10-K?

Companies don't file a 10-Q for their fourth quarter; the 10-K covers it. Many (like JNJ)
still report fourth-quarter numbers inside the 10-K. JNJ's FY2023 10-K has **two** revenue
facts that end on 2023-12-31:

| val | start | end | days | fy | fp | form | accn |
|---|---|---|---|---|---|---|---|
| 85,159,000,000 | 2023-01-02 | 2023-12-31 | 363 | 2023 | FY | 10-K | 0000200406-24-000013 |
| 21,395,000,000 | 2023-10-02 | 2023-12-31 | 90 | 2023 | FY | 10-K | 0000200406-24-000013 |

Same filing, same end date, same `fy`, same `fp = FY`, but the second one is **only Q4**.
Note `fp = FY` on a 90-day fact: like `fy`, `fp` describes the filing, not the fact.
Matching on the end date alone would find both; only the **duration check** (annual =
350-380 days) rejects the Q4 fact (`NOT_ANNUAL` in `candidates.py`). Older JNJ 10-Ks
(FY2018, FY2019) contain all four quarters this way.

## 4. Other things the table shows

- **52/53-week years:** Apple's FY2023 is 370 days (53 weeks); FY2024 and FY2025 are 363.
  An "exactly 365 days" rule would reject real annual facts.
- **`frame` is calendar-based and assigned to only one copy of each value:** FY2023 revenue
  has `frame = CY2023` only on the FY2025 10-K's copy, not on the original. Apple's fiscal
  year-end balance sheet is framed `CY2024Q3I` (calendar Q3). Don't select by `frame`.
- **Limitation of `fy_label_ok`:** it only knows 10-Ks in SEC's main filing list. For JPM
  (thousands of filings a month) that list holds just its newest 10-K, so almost every JPM
  row shows `?`.
