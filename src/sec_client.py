"""SEC EDGAR HTTP client: User-Agent, rate limiting, retries, and a JSON file cache.

Every request to SEC goes through fetch_json(). It reads from the cache in
data/raw/ when possible and only hits the network when the file is missing
(or when refresh=True).
"""

import argparse
import json
import logging
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

MIN_SECONDS_BETWEEN_REQUESTS = 0.15  # keeps us under SEC's 10 requests/second limit
MAX_RETRIES = 3
BACKOFF_SECONDS = [2, 4, 8]  # wait before retry 1, 2, 3
MAX_RETRY_AFTER_SECONDS = 60
RETRY_STATUS_CODES = {403, 429, 500, 502, 503, 504}
REQUEST_TIMEOUT_SECONDS = 30

_last_request_time = 0.0

# Counters for reporting (pipeline logs them per company).
stats = {"http_requests": 0, "cache_hits": 0}


def get_user_agent():
    """Return SEC_USER_AGENT from the environment, or refuse to run without it."""
    load_dotenv()
    user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not user_agent:
        raise RuntimeError(
            "SEC_USER_AGENT is not set. Add it to .env, e.g. "
            'SEC_USER_AGENT="Firstname Lastname email@example.com"'
        )
    return user_agent


def _wait_for_rate_limit():
    """Sleep so that consecutive requests are at least MIN_SECONDS_BETWEEN_REQUESTS apart."""
    global _last_request_time
    elapsed = time.monotonic() - _last_request_time
    if elapsed < MIN_SECONDS_BETWEEN_REQUESTS:
        time.sleep(MIN_SECONDS_BETWEEN_REQUESTS - elapsed)
    _last_request_time = time.monotonic()


def _retry_wait_seconds(response, attempt):
    """How long to wait before the next retry. Honors SEC's Retry-After header if present."""
    retry_after = response.headers.get("Retry-After") if response is not None else None
    if retry_after and retry_after.isdigit():
        return min(int(retry_after), MAX_RETRY_AFTER_SECONDS)
    return BACKOFF_SECONDS[attempt]


def _download(url):
    """GET a URL from SEC with retries. Returns the successful response, or None on failure."""
    headers = {"User-Agent": get_user_agent()}

    for attempt in range(MAX_RETRIES + 1):
        _wait_for_rate_limit()
        response = None
        try:
            stats["http_requests"] += 1
            response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
        except (requests.ConnectionError, requests.Timeout) as error:
            problem = f"network error: {error}"
        else:
            if response.status_code == 200:
                return response
            if response.status_code not in RETRY_STATUS_CODES:
                logger.error("HTTP %s for %s (not retrying)", response.status_code, url)
                return None
            problem = f"HTTP {response.status_code}"

        if attempt == MAX_RETRIES:
            logger.error("Giving up on %s after %d retries (%s)", url, MAX_RETRIES, problem)
            return None

        wait = _retry_wait_seconds(response, attempt)
        logger.warning("%s for %s, retry %d/%d in %ss", problem, url, attempt + 1, MAX_RETRIES, wait)
        time.sleep(wait)


def _save(cache_path, write):
    """Write to a temp file first, then rename, so an interrupted run never
    leaves a half-written file that later looks like a valid cache hit."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".tmp")
    write(tmp_path)
    os.replace(tmp_path, cache_path)
    logger.info("Saved %s", cache_path)


def fetch_json(url, cache_path, refresh=False):
    """Return JSON for url, reading from cache_path if it exists (unless refresh=True).

    Downloads are saved to cache_path. Returns None if the download fails.
    """
    cache_path = Path(cache_path)
    if cache_path.exists() and not refresh:
        stats["cache_hits"] += 1
        logger.info("Cache hit: %s", cache_path)
        with open(cache_path) as f:
            return json.load(f)

    logger.info("Downloading %s", url)
    response = _download(url)
    if response is None:
        return None
    data = response.json()
    _save(cache_path, lambda path: path.write_text(json.dumps(data)))
    return data


def fetch_text(url, cache_path, refresh=False):
    """Like fetch_json, for HTML/text documents (e.g. a 10-K). Returns str or None."""
    cache_path = Path(cache_path)
    if cache_path.exists() and not refresh:
        stats["cache_hits"] += 1
        logger.info("Cache hit: %s", cache_path)
        return cache_path.read_bytes().decode("utf-8", errors="replace")

    logger.info("Downloading %s", url)
    response = _download(url)
    if response is None:
        return None
    _save(cache_path, lambda path: path.write_bytes(response.content))
    return response.content.decode("utf-8", errors="replace")


def cik_to_str(cik):
    """Zero-pad a CIK to 10 digits, e.g. 320193 -> '0000320193'."""
    return f"{int(cik):010d}"


def get_company_tickers(refresh=False):
    url = "https://www.sec.gov/files/company_tickers.json"
    return fetch_json(url, RAW_DIR / "company_tickers.json", refresh)


def get_submissions(cik, refresh=False):
    cik10 = cik_to_str(cik)
    url = f"https://data.sec.gov/submissions/CIK{cik10}.json"
    return fetch_json(url, RAW_DIR / "submissions" / f"CIK{cik10}.json", refresh)


def get_submissions_file(name, refresh=False):
    """Extra (older) filing list, e.g. 'CIK0000019617-submissions-001.json'.

    Heavy filers have more filings than fit in submissions['filings']['recent'];
    the rest are in these files, listed in submissions['filings']['files'].
    """
    url = f"https://data.sec.gov/submissions/{name}"
    return fetch_json(url, RAW_DIR / "submissions" / name, refresh)


def get_company_facts(cik, refresh=False):
    cik10 = cik_to_str(cik)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
    return fetch_json(url, RAW_DIR / "companyfacts" / f"CIK{cik10}.json", refresh)


def get_filing_document(cik, accession_number, document_name, refresh=False):
    """The HTML of one document inside a filing (e.g. a 10-K's main document)."""
    folder = accession_number.replace("-", "")
    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{folder}/{document_name}"
    return fetch_text(url, RAW_DIR / "documents" / f"{accession_number}_{document_name}", refresh)


def main():
    parser = argparse.ArgumentParser(description="Download (or read cached) SEC JSON for one company.")
    parser.add_argument("--cik", type=int, required=True, help="Company CIK, e.g. 320193 for Apple")
    parser.add_argument("--refresh", action="store_true", help="Re-download even if cached")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    tickers = get_company_tickers(args.refresh)
    submissions = get_submissions(args.cik, args.refresh)
    facts = get_company_facts(args.cik, args.refresh)

    if tickers is not None:
        logger.info("company_tickers: %d companies", len(tickers))
    if submissions is not None:
        recent = submissions["filings"]["recent"]
        logger.info("submissions: %s, %d recent filings", submissions["name"], len(recent["form"]))
    if facts is not None:
        us_gaap = facts["facts"].get("us-gaap", {})
        logger.info("companyfacts: %s, %d us-gaap tags", facts["entityName"], len(us_gaap))


if __name__ == "__main__":
    main()
