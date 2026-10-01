# LedgerLens

**Automatically extracting and validating financial metrics from SEC filings, and measuring how often it gets them right.**

Every US public company files its annual report (10-K) with the SEC in a machine-readable
format called XBRL. In principle, "Apple's revenue for fiscal 2025" is one lookup away. In
practice, one company's data holds hundreds of facts for the same concept: different years,
quarters, repeated values from later filings, different tag names, and labels that can be
wrong at the source. LedgerLens picks the right fact, explains why, checks it with accounting
rules, and is evaluated against the numbers printed in the 10-K itself.

**Research question:** how reliably can standardized financial metrics be automatically
selected and validated from SEC XBRL data?

## Scope and headline results

**Population:** S&P 500 companies × 10 metrics × the last 3 fiscal years.
**Random sample:** 40 companies drawn at random (seed 42) from the S&P 500, plus the 10
hand-picked companies the project started with (reported separately, since they aren't random).
In total 50 companies, 150 10-K filings, 1,500 values.

| random sample: 40 S&P 500 companies | estimate | 95% confidence interval |
|---|---|---|
| **Coverage**: applicable values the pipeline produced | **89.6%** (1,035 of 1,155) | 86.0% – 93.0% |
| **Accuracy**: produced values that match the company's own 10-K | **99.6%** (1,031 of 1,035) | 98.9% – 100.0% |

- Every one of the 1,035 values has a recorded verdict (none excluded).
- Intervals are a **cluster bootstrap over companies** (10,000 resamples): values from the same
  company aren't independent, so whole companies are resampled. `python -m src.sample_accuracy`
- "Accuracy" is measured against the printed 10-K by a parser plus a recorded verdict for every
  disagreement, not by hand-labeling; see [Limitations](#limitations).
- Original 10 companies: coverage 91.1% (265 of 291), accuracy 100% (265 of 265).

| other numbers (all 50 companies) | |
|---|---|
| Candidate XBRL facts considered | 4,347, each kept with the reason it was accepted or rejected |
| Not applicable (banks, insurers) / missing | 54 / 146 |
| Accounting checks | 1,650 runs: 1,429 pass, 3 fail (one bank with no revenue tag), 218 skipped |
| Raw agreement with the printed-table parser | 93.6% (984 of 1,051 compared); almost all differences were the parser's mistakes |
| Tests | 106 offline pytest tests |

## The core problem: the fiscal-year trap

SEC's `fy` field is the fiscal year of the **filing**, not of the number. Apple's FY2025 10-K
contains three years of revenue, all labelled `fy = 2025`:

| period | days | revenue | fy |
|---|---|---|---|
| 2022-09-25 → 2023-09-30 | 370 | 383,285,000,000 | 2025 |
| 2023-10-01 → 2024-09-28 | 363 | 391,035,000,000 | 2025 |
| 2024-09-29 → 2025-09-27 | 363 | 416,161,000,000 | 2025 ← the real FY2025 |

Across all 117 Apple revenue facts, 62 carry an `fy` that isn't the fiscal year of their
period. Selecting by `fy` returns the wrong year. LedgerLens matches each fact's **period end
date** to the 10-K's report date instead, and requires 350-380 days for annual figures
(52/53-week years exist: Apple's FY2023 had 370 days). Full walk-through with real rows:
[docs/fy_trap.md](docs/fy_trap.md) and [docs/selection_walkthrough.md](docs/selection_walkthrough.md).

## Architecture

```mermaid
flowchart LR
    SEC[(SEC EDGAR API)] -->|rate-limited, cached| C[sec_client]
    C --> F[companies<br/>10-K list, fiscal year]
    C --> K[candidates<br/>every fact for the period]
    F --> K
    K --> S[selection<br/>pick one + reason]
    S --> D[derivations<br/>liabilities, equity]
    D --> V[validation<br/>11 accounting checks]
    V --> Q[confidence<br/>score, APPROVE / REVIEW]
    Q --> DB[(PostgreSQL)]
    DOC[(printed 10-K HTML)] --> P[document_check<br/>reads printed tables]
    DB --> E[evaluate]
    P --> E
```

| module | what it does |
|---|---|
| `src/sec_client.py` | Every SEC request: User-Agent, ≤ 6.7 requests/s (limit is 10), retries with backoff, local cache |
| `src/companies.py` | Ticker → CIK, the last 3 10-Ks (incl. older filing lists for heavy filers like JPMorgan), fiscal-year labels, bank/insurer detection |
| `src/candidates.py` | All facts whose period matches the 10-K, each with a rejection reason (`NOT_10K`, `AMENDMENT`, `NOT_ANNUAL`, `LATER_FILING`) |
| `src/selection.py` | Picks one value by tag priority; flags tag conflicts and possible restatements |
| `src/derivations.py` | Fills liabilities and equity when not reported directly (always marked `is_derived`) |
| `src/validation.py` | Balance sheet identity, gross-profit identity, sign and part-whole checks |
| `src/confidence.py` | Score 0-1 from warning signs; APPROVE ≥ 0.8, else REVIEW |
| `src/document_check.py` | Independent-method check: reads values from the printed 10-K tables |
| `src/evaluate.py` | Compares pipeline vs checks, precision-vs-coverage curve |
| `src/sample_accuracy.py` | Coverage and accuracy with cluster-bootstrap 95% CIs for the random sample |

## Data source

- SEC EDGAR APIs: `company_tickers.json`, `submissions/CIK##########.json`,
  `api/xbrl/companyfacts/CIK##########.json`, and the 10-K documents themselves.
- Companies: AAPL, MSFT, AMZN, WMT, NVDA, JPM, JNJ, XOM, CAT, KO, plus 40 drawn at random
  (seed 42) from an S&P 500 member list (Wikipedia, snapshot saved in
  `config/sp500_snapshot_2026-10-01.csv`).
- Last 3 completed fiscal years per company, as of 2026-10-01.

## Metric mapping

Tag lists live in [config/metrics.yaml](config/metrics.yaml); the first tag with a valid fact wins.

| metric | main tags | notes |
|---|---|---|
| revenue | `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, ... | top line of the income statement |
| cost_of_revenue | `CostOfRevenue`, `CostOfGoodsAndServicesSold` | order matters: Caterpillar reports both ($44.8B vs a $49M sub-line) |
| gross_profit | `GrossProfit` | never derived |
| operating_income | `OperatingIncomeLoss` | pre-tax income is NOT accepted as a substitute |
| net_income | `NetIncomeLoss` | attributable to the parent company |
| total_assets | `Assets` | |
| total_liabilities | `Liabilities` | else derived: L&E − equity − mezzanine equity |
| total_equity | incl. noncontrolling interest | derived from parent equity when NCI is zero/absent |
| stockholders_equity | `StockholdersEquity` | parent only |
| cash | `CashAndCashEquivalentsAtCarryingValue` | strict: "cash incl. restricted cash" is not accepted |

Banks (SIC 6020-6029) and insurers (SIC 6300-6399): cost of revenue, gross profit and
operating income are `NOT_APPLICABLE`, which is reported separately from `MISSING`.

## Validation

11 checks per company-year, e.g. assets = liabilities + mezzanine equity + equity (0.1%
tolerance), revenue − cost of revenue = gross profit, cash ≤ assets, revenue > 0, core
metrics present. A failed check never changes a value; it lowers its confidence.
Bad-data tests (`tests/fixtures/validation_cases.json`, "BadCo") prove failures are caught.
On real data: 1,429 pass, 3 fail (all one bank with no revenue tag), 218 skipped.

## Evaluation

There's no free answer key, so every selected value was checked against the company's own 10-K:

1. **Printed-table parser.** `document_check.py` reads the *printed* 10-K tables: it finds a
   row by its label ("Total net sales"), takes the column whose header year matches, and
   applies the printed scale ("In millions"). It reads only the displayed text, never the XBRL
   tags, so it's a different method from the pipeline. It located 1,062 of 1,500 values.
2. **A recorded verdict for everything else.** Every disagreement, and every selected value the
   parser couldn't locate (unusual labels, unlabeled total rows, derived values), was traced in
   the filing. Each verdict and its evidence is in
   [data/document_check_adjudication.csv](data/document_check_adjudication.csv); details in
   [docs/document_check_triage.md](docs/document_check_triage.md).
3. **Confidence intervals** use only the 40 randomly drawn companies, resampling whole companies.

![Precision vs coverage](docs/precision_coverage_machine.png)

## Error analysis

**Where the parser went wrong (most disagreements):** it took the first matching label
anywhere in the document, including segment tables, notes about *other* companies (e.g.
Amazon's note on its investee Rivian), and EPS notes. Its known weakness is documented and
was deliberately not tuned after seeing results.

**Real pipeline errors found, and what happened to them:**

| company | metric | cause | status |
|---|---|---|---|
| CoStar | cash FY2024 | the 10-K tags cash twice ("4,681.0" and "$4.7 billion"); SEC kept the rounded one | fixed: use the precise value from other filings |
| CoStar | cash FY2023 | same, but no precise value exists anywhere in SEC's data | **not fixable**, documented |
| Bunge | liabilities FY2023-25 | the printed total includes redeemable noncontrolling interest ("mezzanine" equity), so the derivation did too | fixed: subtract mezzanine equity |
| Walmart | liabilities FY2024-26 | same mezzanine issue (~$293M); never compared by the parser, so it surfaced only when the fix was applied | fixed by the same rule |
| Regency Centers | operating income FY2023-25 | the company tags property **NOI** as `OperatingIncomeLoss`; its income statement has no operating-income line | **open**: counted as 3 errors |

**Other traps found by scaling from 10 to 50 companies:**
- Companies mislabel their own fiscal year (Salesforce tagged two different 10-Ks as 2025;
  CrowdStrike's labels skip a year). Fixed: relabel by period-end year when labels are broken.
- A ticker moved to a new company ID (ExxonMobil's 2026 holding-company reorganization).
- JPMorgan files ~2,000 documents a month, so its older 10-Ks are in extra filing lists.
- 23 false "restatements" were only rounding (own 10-K 2,967.1M, later 10-K 2,967M). Fixed with
  a $0.5M tolerance. The 36 flags that remain (8 companies) are real differences beyond rounding,
  several of them large and consistent with later recasts after divestitures (e.g. DuPont,
  News Corp); their causes were not individually verified. The pipeline keeps the originally
  reported value and shows the later one in the reason.

**Did the confidence score catch the errors?** Weakly. As first measured it sent 1 of the 5
errors to REVIEW; most REVIEW items were false flags. Details in the triage doc.

## Limitations

- **No hand-labeled ground truth.** "Correct" means the value matches the company's own 10-K, as
  read by a parser and resolved by recorded verdicts. Both read the same filing, so an error the
  company made in both the XBRL and the printed table is invisible.
- The parser and the verdicts were made in the same project as the pipeline.
- **The fixes were designed on the same 40 companies** used to measure accuracy, so 99.6% is
  optimistic. A fresh random sample of companies would be the clean test.
- 40 companies is a modest sample: the coverage interval is about ±3.5 points.
- 146 values are missing (e.g. companies that don't report gross profit); 4 come from a later
  10-K because the original lacks the fact (marked in their reason).
- 10-K/A amendments are ignored; only the last 3 fiscal years are covered.

## How to run

Requirements: Python 3.11, Docker.

```bash
git clone https://github.com/gill-amitoj/ledger-lens.git
cd ledger-lens
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`: set `SEC_USER_AGENT="Your Name your@email.com"` (SEC requires it) and a database password. Then:

```bash
docker compose up -d
python -m src.db --init
python -m src.pipeline --all
python -m src.document_check
python -m src.evaluate --source machine
python -m src.sample_accuracy
pytest
```

The first run downloads ~1 GB from SEC (cached in `data/raw/`, rate-limited); later runs take seconds.

Other useful commands:

```bash
python -m src.explore --ticker AAPL --tag RevenueFromContractWithCustomerExcludingAssessedTax
python -m src.pipeline --ticker CAT --show-candidates cost_of_revenue
python -m src.confidence --review
```

## Project docs

- [docs/decisions.md](docs/decisions.md): every judgment call (tolerances, tag choices, rules), with alternatives and reasons
- [docs/problems_log.md](docs/problems_log.md): every problem found and its status
- [docs/fy_trap.md](docs/fy_trap.md), [docs/selection_walkthrough.md](docs/selection_walkthrough.md), [docs/document_check_triage.md](docs/document_check_triage.md)
