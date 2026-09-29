-- LedgerLens schema (Stage 4).
-- validation_results is added in Stage 5, ground_truth_results in Stage 7.
-- Money values use NUMERIC: exact decimals, never rounded.

CREATE TABLE IF NOT EXISTS companies (
    id      SERIAL PRIMARY KEY,
    cik     INTEGER NOT NULL UNIQUE,
    ticker  TEXT    NOT NULL,
    name    TEXT    NOT NULL,
    sector  TEXT             -- SEC's SIC description, e.g. 'Electronic Computers'
);

CREATE TABLE IF NOT EXISTS filings (
    id               SERIAL PRIMARY KEY,
    company_id       INTEGER NOT NULL REFERENCES companies(id),
    accession_number TEXT    NOT NULL UNIQUE,
    form_type        TEXT    NOT NULL,
    filing_date      DATE    NOT NULL,
    report_date      DATE    NOT NULL,   -- fiscal period end
    fiscal_year      INTEGER NOT NULL
);

-- Every fact considered for a (company, fiscal_year, metric), including rejected ones.
CREATE TABLE IF NOT EXISTS candidates (
    id               SERIAL PRIMARY KEY,
    company_id       INTEGER NOT NULL REFERENCES companies(id),
    fiscal_year      INTEGER NOT NULL,
    metric           TEXT    NOT NULL,
    xbrl_tag         TEXT    NOT NULL,
    value            NUMERIC NOT NULL,
    unit             TEXT    NOT NULL,
    period_start     DATE,               -- NULL for instant (balance-sheet) facts
    period_end       DATE    NOT NULL,
    form             TEXT    NOT NULL,
    accession_number TEXT    NOT NULL,
    filed_date       DATE    NOT NULL,
    rejected_reason  TEXT                -- NULL = eligible
);

-- One chosen value (or a status explaining why there is none) per company, year, metric.
CREATE TABLE IF NOT EXISTS financial_values (
    id                   SERIAL PRIMARY KEY,
    company_id           INTEGER NOT NULL REFERENCES companies(id),
    filing_id            INTEGER NOT NULL REFERENCES filings(id),
    fiscal_year          INTEGER NOT NULL,
    metric               TEXT    NOT NULL,
    value                NUMERIC,        -- NULL unless status = SELECTED
    unit                 TEXT,
    period_start         DATE,
    period_end           DATE,
    source_tag           TEXT,
    is_derived           BOOLEAN NOT NULL DEFAULT FALSE,
    status               TEXT    NOT NULL
        CHECK (status IN ('SELECTED', 'MISSING', 'NOT_APPLICABLE', 'AMBIGUOUS')),
    selection_reason     TEXT,
    candidate_count      INTEGER NOT NULL,
    possible_restatement BOOLEAN NOT NULL DEFAULT FALSE,
    confidence           NUMERIC,        -- filled in Stage 8
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, fiscal_year, metric)
);
