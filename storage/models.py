"""
SQLite schema definitions.
Tables: jobs, prompts, outputs, logs, cost_logs.
"""

SCHEMA = """
-- ── Jobs ─────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS jobs (
    job_id              TEXT PRIMARY KEY,
    campaign            TEXT NOT NULL,
    mode                TEXT NOT NULL DEFAULT 'dev',
    policy              TEXT NOT NULL DEFAULT 'cheap',
    status              TEXT NOT NULL DEFAULT 'pending',
    current_step        TEXT NOT NULL DEFAULT 'init',
    artifacts           TEXT NOT NULL DEFAULT '{}',      -- JSON
    metadata            TEXT NOT NULL DEFAULT '{}',      -- JSON
    error               TEXT,
    budget_usd          REAL,                            -- estimated max spend
    cost_actual_usd     REAL NOT NULL DEFAULT 0.0,       -- running total
    cost_by_provider    TEXT NOT NULL DEFAULT '{}',      -- JSON: provider → USD
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

-- ── Prompts ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS prompts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       TEXT NOT NULL REFERENCES jobs(job_id),
    step         TEXT NOT NULL,
    provider     TEXT NOT NULL,
    system       TEXT,
    prompt       TEXT NOT NULL,
    response     TEXT,
    tokens_in    INTEGER,
    tokens_out   INTEGER,
    created_at   TEXT NOT NULL
);

-- ── Outputs ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS outputs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       TEXT NOT NULL REFERENCES jobs(job_id),
    step         TEXT NOT NULL,
    file_path    TEXT NOT NULL,
    file_type    TEXT,              -- image | video | audio | final
    size_bytes   INTEGER,
    created_at   TEXT NOT NULL
);

-- ── Cost logs ─────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cost_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       TEXT NOT NULL REFERENCES jobs(job_id),
    step         TEXT NOT NULL,
    provider     TEXT NOT NULL,
    amount_usd   REAL NOT NULL,
    meta         TEXT DEFAULT '{}',  -- JSON: tokens, units, model, etc.
    created_at   TEXT NOT NULL
);

-- ── Logs ──────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       TEXT REFERENCES jobs(job_id),
    level        TEXT NOT NULL,     -- INFO | WARNING | ERROR
    step         TEXT,
    message      TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

-- ── Indexes ───────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_jobs_campaign ON jobs(campaign);
CREATE INDEX IF NOT EXISTS idx_jobs_status   ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_prompts_job   ON prompts(job_id);
CREATE INDEX IF NOT EXISTS idx_outputs_job   ON outputs(job_id);
CREATE INDEX IF NOT EXISTS idx_cost_logs_job ON cost_logs(job_id);
CREATE INDEX IF NOT EXISTS idx_logs_job      ON logs(job_id);
"""
