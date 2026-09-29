"""Ticker -> CIK lookup and the list of a company's 10-K filings."""

import logging

logger = logging.getLogger(__name__)


def get_cik(tickers_json, ticker):
    """Return the CIK for a ticker from SEC's company_tickers.json, or None."""
    for entry in tickers_json.values():
        if entry["ticker"].upper() == ticker.upper():
            return entry["cik_str"]
    return None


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


def list_10k_filings(submissions, facts):
    """Return the company's original 10-K filings, newest first.

    Each item: accession_number, form_type, filing_date, report_date, fiscal_year.
    10-K/A amendments are logged and left out.
    """
    recent = submissions["filings"]["recent"]
    fy_by_accn = fiscal_year_by_accession(facts)

    filings = []
    amendments = 0
    for i, form in enumerate(recent["form"]):
        if form == "10-K/A":
            amendments += 1
            continue
        if form != "10-K":
            continue
        accn = recent["accessionNumber"][i]
        filings.append({
            "accession_number": accn,
            "form_type": form,
            "filing_date": recent["filingDate"][i],
            "report_date": recent["reportDate"][i],
            "fiscal_year": fy_by_accn.get(accn),
        })

    if amendments:
        logger.info("%d 10-K/A amendment(s) found; ignored in this version", amendments)
    filings.sort(key=lambda f: f["report_date"], reverse=True)
    return filings


def last_n_10ks(filings, n=3):
    """The n most recent 10-Ks that have XBRL facts (a known fiscal_year)."""
    with_facts = [f for f in filings if f["fiscal_year"] is not None]
    return with_facts[:n]
