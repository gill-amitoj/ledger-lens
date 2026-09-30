"""Automated cross-check: read each value from the PRINTED statements of the 10-K.

This is a machine-read check, NOT ground truth (see docs/decisions.md). It uses a
different method from the pipeline: the pipeline picks XBRL tags and periods; this
reader finds a statement row by its printed LABEL (e.g. "Total net sales"), takes the
FIRST number column after confirming the table's header starts with the right year,
and applies the table's printed scale (e.g. "In millions").

If it can't find a line confidently it leaves the row blank with a NOT_FOUND note
instead of guessing. Output: data/document_check.csv (same columns as the ground-truth
file), evaluated with:  python -m src.evaluate --source machine

Usage:
    python -m src.document_check              # all companies in the database
    python -m src.document_check --ticker AAPL
"""

import argparse
import csv
import logging
import re
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import yaml
from psycopg.rows import dict_row

from src import companies, db, sec_client
from src.evaluate import KEY_COLUMNS, LABEL_COLUMNS

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT / "data" / "document_check.csv"

# Printed row labels per metric, tried in order (full match after normalize_label).
# The first pattern that is found anywhere in the document wins.
LABELS = {
    "revenue": [r"total net sales", r"total revenues?", r"total net revenues?",
                r"total revenues and other income", r"net operating revenues",
                r"total sales and revenues", r"sales to customers", r"net sales", r"revenues?"],
    "cost_of_revenue": [r"total cost of sales", r"total cost of revenues?", r"cost of sales",
                        r"cost of revenues?", r"cost of goods sold", r"cost of products sold"],
    "gross_profit": [r"total gross margin", r"gross margin", r"gross profit"],
    "operating_income": [r"operating income", r"total operating income", r"operating income \(loss\)",
                         r"operating profit", r"income from operations"],
    "net_income": [r"(consolidated )?net (income|earnings)( \(loss\))? attributable to "
                   r"(?!noncontrolling|non-controlling).+",
                   r"profit attributable to common (share|stock)holders", r"profit",
                   r"net (income|earnings)( \(loss\))?"],
    "total_assets": [r"total assets"],
    "total_liabilities": [r"total liabilities"],
    "total_equity": [r"total equity", r"total (share|stock)(holders|owners)'? equity"],
    "stockholders_equity": [r"total (?!liabilities)\S.* (share|stock)(holders|owners)'? equity",
                            r"(total )?equity attributable to .*(share|stock)(holders|owners).*",
                            r".+ share of equity",
                            r"total (share|stock)(holders|owners)'? equity"],
    "cash": [r"cash and cash equivalents", r"cash and equivalents"],
}

SCALES = {"thousands": "thousands", "millions": "millions", "billions": "billions"}
SCALE_PATTERN = re.compile(r"\(([^()]*\b(thousands|millions|billions)\b[^()]*)\)", re.I)
NUMBER_PATTERN = re.compile(r"^\(?\$?\s*\d[\d,]*(\.\d+)?\)?$")
YEAR_PATTERN = re.compile(r"\b(19|20)\d\d\b")


# ---------- reading HTML tables ----------

class TableReader(HTMLParser):
    """Collect every <table> as a list of rows (each row = list of cell texts),
    plus the character offset where the table starts (to find its scale)."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.line_starts = [0]
        for line in html.splitlines(keepends=True):
            self.line_starts.append(self.line_starts[-1] + len(line))
        self.tables = []   # list of {"start": offset, "rows": [[cell, ...], ...]}
        self.open = []     # stack of tables being read (tables can be nested)
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            line, column = self.getpos()
            self.open.append({"start": self.line_starts[line - 1] + column, "rows": []})
        elif tag == "tr" and self.open:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if any(self.row):
                self.open[-1]["rows"].append([c for c in self.row if c])
            self.row = None
        elif tag == "table" and self.open:
            self.tables.append(self.open.pop())

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def read_tables(html):
    reader = TableReader(html)
    reader.feed(html)
    return sorted(reader.tables, key=lambda t: t["start"])


# ---------- small parsing helpers ----------

def normalize_label(text):
    """'Total shareholders’ equity (1)' -> "total shareholders' equity"."""
    label = text.replace("’", "'").replace(" ", " ").lower()
    label = " ".join(label.split()).rstrip(":").strip()
    label = re.sub(r"\s*\(\d\)$", "", label)   # footnote marker "(1)"
    label = re.sub(r"\s+\d$", "", label)       # footnote marker " 1"
    return label


def parse_numbers(cells):
    """Printed amounts in a row, left to right. Skips '$', ')' and percentages;
    '(1,234)' -> -1234; a dash means zero."""
    numbers = []
    for i, cell in enumerate(cells):
        text = cell.replace("$", "").replace(" ", "")
        if text in ("", ")", "%"):
            continue
        if text in ("—", "–", "-"):
            numbers.append(Decimal(0))
            continue
        if not NUMBER_PATTERN.match(text):
            continue
        is_percent = text.endswith("%") or (i + 1 < len(cells) and cells[i + 1].strip() in ("%", ")%"))
        if is_percent:
            continue
        negative = text.startswith("(") or (i + 1 < len(cells) and cells[i + 1].strip() == ")")
        value = Decimal(text.strip("()").replace(",", ""))
        numbers.append(-value if negative else value)
    return numbers


def header_years(rows):
    """Years printed in the table's header rows (the rows before the first row that
    has both a label and numbers), in printed order, without repeats."""
    years = []
    for row in rows:
        amounts = [c for c in row[1:] if NUMBER_PATTERN.match(c.replace("$", "").replace(" ", ""))]
        is_year_row = amounts and all(YEAR_PATTERN.fullmatch(c.strip()) for c in amounts)
        if amounts and not is_year_row:
            break  # first data row: the header is over
        for match in YEAR_PATTERN.finditer(" ".join(row)):
            year = int(match.group(0))
            if year not in years:
                years.append(year)
    return years


def pick_column(numbers, years, report_year):
    """The number in the report year's column. Companies print years in either order
    (Apple newest first, Amazon oldest first), so use the header, not the position.
    Returns None if the header doesn't line up with the numbers."""
    if report_year not in years or len(numbers) != len(years):
        return None
    return numbers[years.index(report_year)]


def find_scale(text):
    """The unit word in the last bracket that mentions one, e.g. '(In millions, except
    shares, which are in thousands)' -> 'millions' (the FIRST unit inside the bracket)."""
    matches = list(SCALE_PATTERN.finditer(text))
    if not matches:
        return None
    return re.search(r"thousands|millions|billions", matches[-1].group(1), re.I).group(0).lower()


def scale_for_table(html, table):
    """The printed scale: from the table's own header text if it has one, else from the
    nearest bracket in the 20,000 characters of HTML before the table."""
    header_text = " ".join(" ".join(row) for row in table["rows"][:6])
    scale = find_scale(header_text)
    if scale:
        return scale
    window = re.sub(r"<[^>]+>", " ", html[max(0, table["start"] - 20000):table["start"]])
    return find_scale(window)


# ---------- finding one metric ----------

def find_value(tables, html, metric, report_year):
    """Search the document for the metric's printed line. Returns a dict with
    either status 'VALUE' (+ printed value, scale, label, table) or 'NOT_FOUND' (+ reason)."""
    reasons = []
    for pattern in LABELS[metric]:
        regex = re.compile(pattern)
        for table_index, table in enumerate(tables):
            rows = table["rows"]
            for row_index, row in enumerate(rows):
                if not row or not regex.fullmatch(normalize_label(row[0])):
                    continue
                numbers = parse_numbers(row[1:])
                if not numbers:
                    continue
                years = header_years(rows[:row_index])
                value = pick_column(numbers, years, report_year)
                if value is None:
                    reasons.append(f"'{row[0]}' in table {table_index}: header years {years} "
                                   f"vs {len(numbers)} numbers")
                    continue
                scale = scale_for_table(html, table)
                if scale is None:
                    reasons.append(f"'{row[0]}' in table {table_index}: no scale found")
                    continue
                return {"status": "VALUE", "printed": value, "scale": scale,
                        "label": row[0], "table": table_index}
    reason = "; ".join(reasons[:3]) if reasons else "no row with a matching label"
    return {"status": "NOT_FOUND", "reason": reason}


# ---------- running ----------

def check_company(ticker, keys, refresh=False):
    """keys: [(fiscal_year, metric, report_date, accession)] for one company. Returns CSV rows."""
    cik = companies.resolve_cik(ticker, sec_client.get_company_tickers(refresh))
    submissions = sec_client.get_submissions(cik, refresh)
    facts = sec_client.get_company_facts(cik, refresh)
    filings = companies.find_last_n_10ks(
        submissions, facts, 3, lambda name: sec_client.get_submissions_file(name, refresh))
    documents = {f["accession_number"]: f["primary_document"] for f in filings}

    rows = []
    for accession in sorted({k[3] for k in keys}):
        html = sec_client.get_filing_document(cik, accession, documents[accession], refresh)
        tables = read_tables(html) if html else []
        for fiscal_year, metric, report_date, _ in [k for k in keys if k[3] == accession]:
            row = {"ticker": ticker, "fiscal_year": fiscal_year, "metric": metric,
                   "period_end": report_date, "source_accession": accession,
                   "filing_url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"}
            if html is None:
                row["notes"] = "NOT_FOUND: document could not be downloaded"
            else:
                found = find_value(tables, html, metric, int(str(report_date)[:4]))
                if found["status"] == "VALUE":
                    row.update({"gt_status": "VALUE", "value_as_printed": str(found["printed"]),
                                "scale": found["scale"], "label_method": "READ",
                                "source_location": f"table {found['table']}: {found['label']}",
                                "notes": "machine-read"})
                else:
                    row["notes"] = f"NOT_FOUND: {found['reason']}"
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description="Machine-read values from the printed 10-K statements.")
    parser.add_argument("--ticker", help="Only this company (default: all in the database)")
    parser.add_argument("--refresh", action="store_true", help="Re-download documents")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    with open(ROOT / "config" / "metrics.yaml") as f:
        metric_order = list(yaml.safe_load(f))
    with db.get_connection() as conn:
        keys = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT c.ticker, v.fiscal_year, v.metric, f.report_date, f.accession_number
            FROM financial_values v
            JOIN companies c ON c.id = v.company_id
            JOIN filings f ON f.id = v.filing_id
            """).fetchall()
    tickers = sorted({k["ticker"] for k in keys})
    if args.ticker:
        tickers = [args.ticker.upper()]

    all_rows = []
    for ticker in tickers:
        company_keys = [(k["fiscal_year"], k["metric"], k["report_date"], k["accession_number"])
                        for k in keys if k["ticker"] == ticker]
        all_rows += check_company(ticker, company_keys, args.refresh)

    all_rows.sort(key=lambda r: (r["ticker"], -r["fiscal_year"], metric_order.index(r["metric"])))
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=KEY_COLUMNS + LABEL_COLUMNS)
        writer.writeheader()
        writer.writerows(all_rows)

    found = sum(1 for r in all_rows if r.get("gt_status") == "VALUE")
    logger.info("Wrote %s: %d of %d values read from the documents, %d NOT_FOUND",
                OUTPUT_PATH, found, len(all_rows), len(all_rows) - found)


if __name__ == "__main__":
    main()
