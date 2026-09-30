# Machine-read cross-check: results and triage

**What this is:** `src/document_check.py` reads each value from the *printed* 10-K
(row label + year column + printed scale) and `python -m src.evaluate --source machine`
compares it with the pipeline. This is a machine-read cross-check, **not ground truth**:
the reader is code written by the same assistant that built the pipeline, and the printed
tables come from the same filing as the XBRL facts. Only `data/ground_truth.csv` (the Apple
spot-check) is human-verified.

Numbers below are real output from 2026-09-29.

## Raw result

| | |
|---|---|
| values the reader found in the document | 264 of 300 (36 NOT_FOUND: the line isn't printed, e.g. bank cost of revenue, AMZN total liabilities) |
| pipeline selected a value for | 258 of those 264 |
| pipeline and reader agree (within half a printed unit) | **246 of 258 = 95.3%** |
| disagreements | 18 (12 on selected values + 6 where the pipeline said MISSING) |

## Triage of all 18 disagreements

18 = 12 disagreements on values the pipeline SELECTED + 6 where the pipeline said MISSING
but the reader found a number. Every one was opened individually (the reader's table, and
the company's own statement line).

### The 12 selected values: 0 pipeline errors

For each, the reader's number came from a note or another entity, and the pipeline's number
was confirmed on the company's own statement:

| company | metric (years) | pipeline | reader's table was... | pipeline value confirmed by |
|---|---|---|---|---|
| AMZN | total_liabilities (2023) | 325,979M (derived) | **Rivian's** summarized balance sheet (an Amazon investee) | printed total liabilities & equity 527,854 − total equity 201,875 = 325,979 |
| JNJ | cash (2025, 2023) | 19,709M; 21,859M | acquisition purchase-price allocation (2025); discontinued-operations note (2023) | balance-sheet line "Cash and cash equivalents (Notes 1 and 2)"; the "(Notes 1 and 2)" suffix is why the reader missed it |
| JPM | total_liabilities (2023-25) | 3.55T, 3.66T, 4.06T | assets/liabilities of consolidated VIEs (a note) | "Total liabilities(a)" on the Consolidated balance sheets |
| JPM | stockholders_equity (2023-25) | 327.9B, 344.8B, 362.4B | capital allocated to business lines (common equity only) | "Total stockholders' equity" in the consolidated highlights and capital tables |
| KO | total_liabilities (2023-25) | 70.2B, 74.2B, 70.5B (derived) | fair values of hedging derivatives (a note) | printed total liabilities & equity − total equity (97,703 − 27,480; 100,549 − 26,372; 104,816 − 34,275) |

For the 4 derived values (AMZN, KO) the confirmation uses the same arithmetic as the
pipeline, on printed totals; it shows the inputs are right, not an independent sum of lines.

### The 6 MISSING values: 5 pipeline coverage gaps, 1 correct MISSING

| company | metric (years) | reader read | verdict |
|---|---|---|---|
| AMZN | gross_profit (2023) | −1,424M from **Rivian's** financials | reader error; AMZN prints no gross profit, pipeline's MISSING is correct |
| WMT | gross_profit (2025, 2026) | 162,785M; 171,018M from MD&A "Consolidated Results of Operations" | **pipeline coverage gap**: printed in MD&A, not tagged in XBRL; pipeline uses only the `GrossProfit` tag |
| CAT | stockholders_equity (2025) | 21,318M ("Total shareholders' equity") | **pipeline coverage gap (logic bug)**: CAT tagged noncontrolling interest = **0** for 2025, so parent equity = total equity = 21,318. The derivation rule treats "an NCI fact exists" as "NCI present" and refuses; it should treat NCI = 0 as no NCI |
| CAT | stockholders_equity (2024, 2023) | 19,494M; 19,503M (the total INCLUDING NCI of 3M and 9M) | both sides wrong: the reader's number includes NCI; the true parent equity (19,491; 19,494) isn't printed, and the pipeline doesn't compute total − NCI, so it's a **coverage gap** |

## What this shows

- **Of the 258 selected values the reader could compare, no disagreement was traced to a
  wrong pipeline value** (12 disagreements, all 12 confirmed on the company's own statements).
- **Coverage gaps found: 5** (WMT gross profit x2, CAT stockholders' equity x3), including one
  logic bug (NCI = 0 treated as NCI present). Not fixed yet; see docs/problems_log.md.
- **What agreement does NOT prove:** the printed tables and the XBRL facts come from the same
  filing, so an error the company made in both would be invisible here. The reader reads only
  the displayed table text (it never reads the `ix:` XBRL tags), but it was written by the
  same assistant that wrote the pipeline.
- **Known reader weakness:** it doesn't know which table is the balance sheet or income
  statement, so it can take a matching label from a note about another entity. Not fixed after
  seeing these results, to avoid tuning the checker until it agrees.
