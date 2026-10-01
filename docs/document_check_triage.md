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
| pipeline selected a value for | 259 of those 264 (258 before the CAT NCI = 0 fix) |
| pipeline and reader agree (within half a printed unit) | **247 of 259 = 95.4%** (246 of 258 before the fix) |
| disagreements | 17 now (12 on selected values + 5 where the pipeline says MISSING); 18 before the fix |
| **adjudicated accuracy** (disagreements resolved against the filing) | **259 of 259** (`data/document_check_adjudication.csv`); no confidence interval, see "What this shows" |

**Timeline, for honesty:** the triage below was done on the first run (18 disagreements). It
found a pipeline logic bug (CAT NCI = 0, see below), which was fixed AFTER seeing these
results; that turned CAT FY2025 stockholders' equity from MISSING into a value that agrees
with the statement. Nothing else changed.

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
| CAT | stockholders_equity (2025) | 21,318M ("Total shareholders' equity") | **pipeline coverage gap (logic bug), FIXED**: CAT tagged noncontrolling interest = **0** for 2025, so parent equity = total equity = 21,318. The derivation rule treated "an NCI fact exists" as "NCI present"; it now treats NCI = 0 as no NCI, and the pipeline agrees with the statement |
| CAT | stockholders_equity (2024, 2023) | 19,494M; 19,503M (the total INCLUDING NCI of 3M and 9M) | both sides wrong: the reader's number includes NCI; the true parent equity (19,491; 19,494) isn't printed, and the pipeline doesn't compute total − NCI, so it's a **coverage gap** |

## What this shows

- **Of the 258 selected values the reader could compare, no disagreement was traced to a
  wrong pipeline value** (12 disagreements, all 12 confirmed on the company's own statements).
- **Coverage gaps found: 5** (WMT gross profit x2, CAT stockholders' equity x3), including one
  logic bug (NCI = 0 treated as NCI present), now fixed; 4 gaps remain (see docs/problems_log.md).
- **Adjudicated result: of 259 selected values the reader could locate, 247 agreed and all 12
  disagreements were parser errors, none pipeline errors.** 255 of the 259 are printed lines; 4
  (AMZN, KO derived liabilities) aren't printed and were confirmed with the same subtraction the
  pipeline uses, which checks the inputs, not the method.
- **Why no confidence interval:** the 259 are the values the parser could find (not a random
  sample), they cluster in 30 filings (not independent), and the 247 agreements are two readings
  of the same filing (not ground truth). An interval would look rigorous but not hold up.
- Not covered: 6 selected values the reader couldn't locate, and any error the company made in
  both the XBRL and the printed table.
- **What agreement does NOT prove:** the printed tables and the XBRL facts come from the same
  filing, so an error the company made in both would be invisible here. The reader reads only
  the displayed table text (it never reads the `ix:` XBRL tags), but it was written by the
  same assistant that wrote the pipeline.
- **Known reader weakness:** it doesn't know which table is the balance sheet or income
  statement, so it can take a matching label from a note about another entity. Not fixed after
  seeing these results, to avoid tuning the checker until it agrees.


---

# Expansion to 50 companies (2026-10-01)

| | |
|---|---|
| values the reader found in the documents | 1,062 of 1,500 |
| pipeline selected a value for | 1,050 of those |
| raw agreement | **982 of 1,050 = 93.5%** |
| disagreements on selected values | 68 (12 from the first 10 companies + 56 new), all adjudicated |
| **adjudicated** | **1,045 correct, 5 confirmed pipeline errors** (`data/document_check_adjudication.csv`) |

## The 56 new disagreements

**51 parser errors**, pipeline value confirmed on the company's own statement:
- segment tables instead of consolidated totals: Bunge (revenue, cost, gross profit), Keysight and PRU (revenue), DTE and Veralto (operating income), PACCAR (Financial Services revenue)
- notes about other entities: Bunge and Cardinal Health (equity-method investees / small notes), Constellation (VIEs), UHS
- a different line than the metric's definition: net income including NCI (AEP, DuPont), after preferred dividends (AIG, Regency), the EPS note (Coinbase); equity including NCI (Carvana); a sub-line instead of the total (Lam Research); unrelated tables (Altria, Philip Morris)
- sign: AES and Veralto print costs in parentheses

**5 pipeline errors:**
| company | metric (years) | pipeline | correct | cause |
|---|---|---|---|---|
| CoStar | cash (2024, 2023) | 4,700M; 5,200M | 4,681.0M; 5,215.9M | the 10-K tags cash twice; SEC kept the rounded narrative fact ("$4.7 billion", precision -8) |
| Bunge | total_liabilities (2025, 2024, 2023) | derived | derived − 53M, 4M, 1M | the printed total includes redeemable NCI (mezzanine), so the derivation includes it too |

## Did the confidence score catch them?
1 of 5 went to REVIEW (CoStar 2024 cash, via its restatement flag). Bunge's 3 scored 0.8 (derived) and were approved; CoStar 2023 cash scored 1.0. The REVIEW queue has 74 values, of which 1 is a confirmed error; most are rounding-only restatement flags (AEP, CoStar) and genuine recasts. **On this data the score is weak.**


## After the fixes (2026-10-01, made after seeing the errors above; see decisions.md)

| | as first measured | after fixes |
|---|---|---|
| values compared | 1,050 | 1,051 |
| raw agreement | 982 (93.5%) | 984 (93.6%) |
| disagreements that were parser errors | 63 | 66 |
| confirmed pipeline errors | 5 | 1 (CoStar FY2023 cash: no precise value exists in SEC's data) |

Fixed: CoStar FY2024 cash (precise value from other filings), Bunge FY2023-25 derived
liabilities (mezzanine equity subtracted). Bunge's 3 still appear as disagreements because the
parser still reads an investee note; the adjudication file records the confirmed correct value,
which the pipeline now outputs. These numbers are measured on the same data the fixes were
designed on; a fresh sample of companies would be the real test.

## Full verification of every selected value (2026-10-01)

Every SELECTED value now has a verdict (`python -m src.sample_accuracy`):
- Random 40 companies: 1,035 of 1,035 verified; 4 incorrect (CoStar FY2023 cash; Regency Centers
  operating income FY2023-25, which is really NOI tagged as OperatingIncomeLoss).
- Original 10: 265 of 265 verified; 0 incorrect after the mezzanine fix (Walmart's derived
  liabilities were ~$293M too high before it; they had never been compared by the parser).
- The 243 + 6 values the parser couldn't locate were found in the own 10-K: on rows with
  unusual labels (Abbott "Shareholders' Investment", Keysight "Total costs", AES "Operating
  margin"), on unlabeled total rows (Marriott, MRSH, PACCAR total assets; DTE revenue), or, for
  derived values, via the printed totals they're computed from.
