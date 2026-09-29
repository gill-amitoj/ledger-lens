"""Database connection helpers for LedgerLens."""

import logging
import os

import psycopg
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def get_connection():
    """Open a connection to PostgreSQL using settings from .env."""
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


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logger.info("Connected. %s", get_postgres_version())


if __name__ == "__main__":
    main()
