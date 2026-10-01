"""Ticker -> CIK lookup, company type, and the list of a company's 10-K filings."""

import logging
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

COMPANIES_CONFIG = Path(__file__).resolve().parent.parent / "config" / "companies.yaml"
BANK_SIC_CODES = range(6020, 6030)       # 6020-6029: commercial banks, savings institutions
INSURER_SIC_CODES = range(6300, 6400)    # 6300-6399: insurance carriers (not brokers, 6411)


def load_company_config():
    """{ticker: cik_override or None} from config/companies.yaml."""
    with open(COMPANIES_CONFIG) as f:
        return {c["ticker"]: c.get("cik") for c in yaml.safe_load(f)["companies"]}


def resolve_cik(ticker, tickers_json):
    """CIK for a ticker: the override in config/companies.yaml if any, else SEC's lookup."""
    override = load_company_config().get(ticker.upper())
    if override:
        return override
    return get_cik(tickers_json, ticker) if tickers_json else None


def get_cik(tickers_json, ticker):
    """Return the CIK for a ticker from SEC's company_tickers.json, or None."""
    for entry in tickers_json.values():
        if entry["ticker"].upper() == ticker.upper():
            return entry["cik_str"]
    return None


def company_type(submissions):
    """'bank' for SIC 6020-6029, 'insurer' for SIC 6300-6399, otherwise 'standard'."""
    sic = submissions.get("sic")
    if sic and int(sic) in BANK_SIC_CODES:
        return "bank"
    if sic and int(sic) in INSURER_SIC_CODES:
        return "insurer"
    return "standard"


def fiscal_year_by_accession(facts):
    """Map each 10-K accession number to the 'fy' its facts carry.

    All facts inside one 10-K share the same fy (the filing's fiscal year),
    which is exactly the fiscal year label we want for that 10-K's own period.
    """
    fy_by_accn = {}
    for tag_data in facts["facts"].get("us-gaap", {}).values():
        for unit_rows in tag_data["units"].values():
            for row in unit_rows:
                if row.get("form") == "10-K" and row.get("fy") and row["accn"] not in fy_by_accn:
                    fy_by_accn[row["accn"]] = row["fy"]
    return fy_by_accn


def parse_10k_filings(block, fy_by_accn):
    """Read one filing list block (column lists: form, accessionNumber, ...).

    Returns (10-K filings, number of 10-K/A amendments skipped).
    """
    filings = []
    amendments = 0
    for i, form in enumerate(block["form"]):
        if form == "10-K/A":
            amendments += 1
            continue
        if form != "10-K":
            continue
        accn = block["accessionNumber"][i]
        filings.append({
            "accession_number": accn,
            "form_type": form,
            "filing_date": block["filingDate"][i],
            "report_date": block["reportDate"][i],
            "fiscal_year": fy_by_accn.get(accn),
            "primary_document": block.get("primaryDocument", [None] * len(block["form"]))[i],
        })
    return filings, amendments


def list_10k_filings(submissions, facts):
    """10-K filings from the main submissions file only, newest first."""
    filings, amendments = parse_10k_filings(submissions["filings"]["recent"],
                                            fiscal_year_by_accession(facts))
    if amendments:
        logger.info("%d 10-K/A amendment(s) found; ignored in this version", amendments)
    filings.sort(key=lambda f: f["report_date"], reverse=True)
    return filings


def last_n_10ks(filings, n=3):
    """The n most recent 10-Ks that have XBRL facts (a known fiscal_year)."""
    with_facts = [f for f in filings if f["fiscal_year"] is not None]
    with_facts.sort(key=lambda f: f["report_date"], reverse=True)
    return with_facts[:n]


def find_last_n_10ks(submissions, facts, n, fetch_extra_file):
    """The n most recent 10-Ks, loading older filing-list files only if needed.

    fetch_extra_file(name) returns one extra filing-list block (or None on failure).
    Extra files are listed newest first; we stop as soon as n 10-Ks are found.
    """
    fy_by_accn = fiscal_year_by_accession(facts)
    filings, amendments = parse_10k_filings(submissions["filings"]["recent"], fy_by_accn)

    for extra in submissions["filings"].get("files", []):
        if len(last_n_10ks(filings, n)) >= n:
            break
        block = fetch_extra_file(extra["name"])
        if block is None:
            logger.error("Could not load extra filing list %s", extra["name"])
            break
        more, more_amendments = parse_10k_filings(block, fy_by_accn)
        filings += more
        amendments += more_amendments

    if amendments:
        logger.info("%d 10-K/A amendment(s) found; ignored in this version", amendments)
    found = last_n_10ks(filings, n)
    if len(found) < n:
        logger.warning("Only %d of %d 10-Ks found", len(found), n)
    return fix_fiscal_year_labels(found)


def fix_fiscal_year_labels(filings):
    """Keep the company's own fiscal-year labels unless they are broken.

    The label comes from the company's own tag (dei:DocumentFiscalYearFocus, copied by
    SEC into 'fy'). Some companies tag it wrong: Salesforce tagged two different 10-Ks
    as 2025; CrowdStrike's labels skip 2025. If labels (newest first) are not one year
    apart, relabel this company's 10-Ks by the calendar year each period ENDS, and keep
    the original in 'fy_label_original' so it stays auditable.
    """
    labels = [f["fiscal_year"] for f in filings]
    consistent = all(labels[i] - labels[i + 1] == 1 for i in range(len(labels) - 1))
    if consistent:
        return filings
    logger.warning("Inconsistent fiscal-year labels %s; relabeling by period-end year", labels)
    for f in filings:
        f["fy_label_original"] = f["fiscal_year"]
        f["fiscal_year"] = int(str(f["report_date"])[:4])
    return filings
