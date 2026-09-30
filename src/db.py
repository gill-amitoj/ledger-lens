"""Database connection, schema setup, and inserts for LedgerLens (plain SQL, no ORM).

Usage:
    python -m src.db          # connection test: prints the Postgres version
    python -m src.db --init   # create tables from db/schema.sql
"""

import argparse
import logging
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "db" / "schema.sql"


def get_connection():
    """Open a connection to PostgreSQL using settings from .env.

    Use it as `with get_connection() as conn:`. Everything inside the block is
    one transaction: committed at the end, rolled back if an error happens.
    """
    load_dotenv()
    return psycopg.connect(
        host=os.environ["POSTGRES_HOST"],
        port=os.environ["POSTGRES_PORT"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
    )


def get_postgres_version():
    """Return the PostgreSQL server version string."""
    with get_connection() as conn:
        row = conn.execute("SELECT version();").fetchone()
    return row[0]


def init_schema():
    """Create any missing tables from db/schema.sql (existing tables are left alone)."""
    with get_connection() as conn:
        conn.execute(SCHEMA_PATH.read_text())
    logger.info("Schema applied from %s", SCHEMA_PATH)


def upsert_company(conn, cik, ticker, name, sector):
    """Insert the company, or update it if the CIK already exists. Returns its id."""
    row = conn.execute(
        """
        INSERT INTO companies (cik, ticker, name, sector)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (cik) DO UPDATE
            SET ticker = EXCLUDED.ticker, name = EXCLUDED.name, sector = EXCLUDED.sector
        RETURNING id
        """,
        (cik, ticker, name, sector),
    ).fetchone()
    return row[0]


def upsert_filing(conn, company_id, filing):
    """Insert the filing, or update it if the accession number exists. Returns its id."""
    row = conn.execute(
        """
        INSERT INTO filings (company_id, accession_number, form_type, filing_date,
                             report_date, fiscal_year)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (accession_number) DO UPDATE
            SET form_type = EXCLUDED.form_type, filing_date = EXCLUDED.filing_date,
                report_date = EXCLUDED.report_date, fiscal_year = EXCLUDED.fiscal_year
        RETURNING id
        """,
        (company_id, filing["accession_number"], filing["form_type"], filing["filing_date"],
         filing["report_date"], filing["fiscal_year"]),
    ).fetchone()
    return row[0]


def replace_company_results(conn, company_id, candidate_rows, value_rows, validation_rows):
    """Delete a company's old candidates, financial_values and validation_results,
    then insert the new ones.

    Call inside one `with get_connection() as conn:` block so the delete and the
    inserts succeed or fail together.
    """
    conn.execute("DELETE FROM candidates WHERE company_id = %s", (company_id,))
    conn.execute("DELETE FROM financial_values WHERE company_id = %s", (company_id,))
    conn.execute("DELETE FROM validation_results WHERE company_id = %s", (company_id,))

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO candidates (company_id, fiscal_year, metric, xbrl_tag, value, unit,
                                    period_start, period_end, form, accession_number,
                                    filed_date, rejected_reason)
            VALUES (%(company_id)s, %(fiscal_year)s, %(metric)s, %(xbrl_tag)s, %(value)s,
                    %(unit)s, %(period_start)s, %(period_end)s, %(form)s,
                    %(accession_number)s, %(filed_date)s, %(rejected_reason)s)
            """,
            candidate_rows,
        )
        cur.executemany(
            """
            INSERT INTO financial_values (company_id, filing_id, fiscal_year, metric, value,
                                          unit, period_start, period_end, source_tag,
                                          is_derived, status, selection_reason,
                                          candidate_count, possible_restatement, confidence,
                                          decision)
            VALUES (%(company_id)s, %(filing_id)s, %(fiscal_year)s, %(metric)s, %(value)s,
                    %(unit)s, %(period_start)s, %(period_end)s, %(source_tag)s,
                    %(is_derived)s, %(status)s, %(selection_reason)s,
                    %(candidate_count)s, %(possible_restatement)s, %(confidence)s,
                    %(decision)s)
            """,
            value_rows,
        )
        cur.executemany(
            """
            INSERT INTO validation_results (company_id, fiscal_year, check_name, passed,
                                            expected, actual, difference, tolerance, message)
            VALUES (%(company_id)s, %(fiscal_year)s, %(check_name)s, %(passed)s,
                    %(expected)s, %(actual)s, %(difference)s, %(tolerance)s, %(message)s)
            """,
            validation_rows,
        )
    logger.info("Saved %d candidates, %d financial values, %d validation results for company_id=%s",
                len(candidate_rows), len(value_rows), len(validation_rows), company_id)


def main():
    parser = argparse.ArgumentParser(description="Database utilities.")
    parser.add_argument("--init", action="store_true", help="Create tables from db/schema.sql")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.init:
        init_schema()
    logger.info("Connected. %s", get_postgres_version())


if __name__ == "__main__":
    main()
