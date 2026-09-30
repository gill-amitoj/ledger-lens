# Ground-truth labeling guide

**Current scope (2026-09-29):** 5 rows, all from Apple's FY2025 10-K (revenue, net income,
total assets, total liabilities, cash). Open the `filing_url`, then `aapl-20250927.htm`.
Revenue and net income are on the Consolidated Statements of Operations; the other three on
the Consolidated Balance Sheets. About 10 minutes.

You fill in `data/ground_truth.csv` by hand, from the 10-K documents. The pipeline never
writes to this file. Label **blind**: don't look at the pipeline's output while labeling.

You don't have to label everything at once. Unlabeled rows (blank `gt_status`) are
skipped, never counted as wrong. Run `python -m src.evaluate` any time.

## Which document
Each row names its 10-K: `source_accession` and `filing_url`. Open the URL, then the main
10-K `.htm` file (the largest document, usually named after the company/date).
Always label a row from **its own** 10-K (the one in the row), even though later 10-Ks
also show that year: that is what the pipeline is measured against.

## Columns you fill

| column | what to write |
|---|---|
| `gt_status` | `VALUE`, `NOT_REPORTED` (the concept exists but the 10-K doesn't show it), or `NOT_APPLICABLE` (doesn't exist for this kind of business, e.g. gross profit for a bank) |
| `value_as_printed` | exactly as printed, e.g. `416,161`. Parentheses = negative: `(1,234)` |
| `scale` | from the table header: `millions` ("In millions"), `thousands`, `billions`, or `units` |
| `label_method` | `READ` (one printed line) or `COMPUTED` (you added lines up yourself) |
| `source_location` | where you found it, e.g. `Income statement, "Total net sales"` |
| `notes` | anything unusual (which line you chose and why, items you excluded, ...) |

Leave `gt_status` empty for rows you haven't done yet.

## What each metric means

| metric | line to use |
|---|---|
| revenue | the income statement's top line: total revenues / total net sales (if the company shows "total revenues and other income" as its top line, use that and add a note) |
| cost_of_revenue | total cost of sales / cost of revenue. NOT total costs and expenses |
| gross_profit | only if a gross profit / gross margin line is printed; otherwise `NOT_REPORTED` (don't compute it) |
| operating_income | only if an operating income line is printed; otherwise `NOT_REPORTED` |
| net_income | net income **attributable to the company** (excludes noncontrolling interest) |
| total_assets | "Total assets" |
| total_liabilities | "Total liabilities" if printed (`READ`). If not printed: add up the liability lines/subtotals yourself (`COMPUTED`). Do **not** compute it as "total liabilities and equity − equity", that is the pipeline's own method and wouldn't be an independent check. Note anything between liabilities and equity (e.g. redeemable noncontrolling interest) |
| total_equity | "Total equity" **including** noncontrolling interest. If there's no NCI, this is the total shareholders' equity line |
| stockholders_equity | total shareholders' equity **excluding** noncontrolling interest (e.g. "Total Company shareholders' equity"). If there's no NCI, same line as total_equity |
| cash | the balance-sheet line "Cash and cash equivalents". If there's no such line, `NOT_REPORTED`, and write in notes what line exists instead |

## After labeling
```
python -m src.evaluate
```
The report shows accuracy on selected values, coverage, breakdowns by metric/company/
READ vs COMPUTED/derived, and each error. Re-run it after every pipeline run.
