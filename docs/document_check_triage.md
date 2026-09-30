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

A disagreement means one side is wrong. For each, I opened the table the reader used.

| company | metric (years) | pipeline | reader read | reader's table was... | verdict |
|---|---|---|---|---|---|
| AMZN | gross_profit (2023) | MISSING | −1,424M | summarized financials of **Rivian** (an Amazon investee), "Nine Months Ended Sept 30, 2023" | reader error |
| AMZN | total_liabilities (2023) | 325,979M (derived) | 5,904M | Rivian's balance sheet (same note) | reader error |
| JNJ | cash (2025) | 19,709M | 0.2B | purchase-price allocation of an acquisition ("Assets acquired: Cash $0.2") | reader error |
| JNJ | cash (2023) | 21,859M | 1,238M | table 195, in the notes (same pattern as 2025; not individually opened) | reader error (likely) |
| JPM | total_liabilities (2023-25) | 3.5-4.1T | 23-29B | assets/liabilities of consolidated VIEs (a note) | reader error |
| JPM | stockholders_equity (2023-25) | 328-362B | 300-342B | capital **allocated to business lines**, common equity only (excludes preferred stock) | reader error |
| KO | total_liabilities (2023-25) | 70-74B (derived) | 0.96-1.3B | fair values of hedging derivatives (a note) | reader error |
| CAT | stockholders_equity (2023-25) | MISSING | 19.5-21.3B | the balance sheet, but the line is "Total shareholders' equity", which **includes** noncontrolling interest (it equals the pipeline's total_equity) | reader error (wrong concept); pipeline's MISSING follows the documented NCI rule |
| WMT | gross_profit (2025, 2026) | MISSING | 162.8B, 171.0B | MD&A "Consolidated Results of Operations", footnoted "Gross profit(2)" | **pipeline coverage gap**: Walmart prints gross profit in MD&A but doesn't tag it in XBRL, and the pipeline only uses the `GrossProfit` tag |

Tables marked "same pattern" were not opened one by one; one example per company was.

## What this shows

- **No disagreement was traced to a wrong value selected by the pipeline.** 16 of 18 are the
  reader taking the first matching label anywhere in the document, including notes about
  other entities (Rivian, VIEs, an acquisition, derivatives). 2 are a real pipeline gap
  (WMT gross profit printed only in MD&A).
- **What agreement does NOT prove:** the printed tables and the XBRL facts come from the same
  filing, so an error the company made in both would be invisible here. And the reader was
  written by the same assistant that wrote the pipeline.
- **Known reader weakness:** it doesn't know which table is the balance sheet or income
  statement. Restricting it to the primary statements would remove most false alarms. That
  change was NOT made after seeing these results, to avoid tuning the checker until it agrees.
