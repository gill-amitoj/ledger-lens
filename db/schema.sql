-- LedgerLens schema.
-- All tables. Apply with: python src/db.py --init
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
    confidence           NUMERIC,        -- heuristic score, src/confidence.py
    decision             TEXT            -- APPROVE / REVIEW (NULL when there is no value)
        CHECK (decision IN ('APPROVE', 'REVIEW')),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, fiscal_year, metric)
);

-- Added in the Stage 8 catch-up; this line upgrades databases created before it.
ALTER TABLE financial_values ADD COLUMN IF NOT EXISTS decision TEXT
    CHECK (decision IN ('APPROVE', 'REVIEW'));

-- One row per (company, fiscal_year, check). passed = NULL means the check was
-- SKIPPED because an input metric was missing.
CREATE TABLE IF NOT EXISTS validation_results (
    id          SERIAL PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    fiscal_year INTEGER NOT NULL,
    check_name  TEXT    NOT NULL,
    passed      BOOLEAN,
    expected    NUMERIC,
    actual      NUMERIC,
    difference  NUMERIC,
    tolerance   NUMERIC,
    message     TEXT,
    UNIQUE (company_id, fiscal_year, check_name)
);

-- Comparison of each checked value with the pipeline. Two sources, never mixed:
--   'human'   = data/ground_truth.csv, labeled by hand (ground truth)
--   'machine' = data/document_check.csv, read from the printed 10-K by src/document_check.py
-- Fully recomputed by src/evaluate.py; the CSVs are the source of truth.
-- ON DELETE CASCADE: re-running the pipeline replaces financial_values, which
-- removes stale evaluation rows instead of blocking the delete.
CREATE TABLE IF NOT EXISTS ground_truth_results (
    id                 SERIAL PRIMARY KEY,
    financial_value_id INTEGER NOT NULL
        REFERENCES financial_values(id) ON DELETE CASCADE,
    source             TEXT    NOT NULL CHECK (source IN ('human', 'machine')),
    gt_status          TEXT    NOT NULL
        CHECK (gt_status IN ('VALUE', 'NOT_REPORTED', 'NOT_APPLICABLE')),
    label_method       TEXT,             -- READ (printed line) or COMPUTED (added up by hand)
    expected_value     NUMERIC,
    difference         NUMERIC,          -- pipeline value - expected value
    relative_error     NUMERIC,          -- |difference| / |expected value|
    is_correct         BOOLEAN NOT NULL,
    error_type         TEXT,
    UNIQUE (financial_value_id, source)
);
