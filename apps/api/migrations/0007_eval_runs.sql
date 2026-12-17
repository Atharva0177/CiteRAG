-- 0007_eval_runs: P3-T07 evaluation runs (PRD §8, D-F11 reproducibility).
-- One row per evaluation: the frozen config hash, the git SHA the code ran
-- from, the full metrics JSON (Recall@k/MRR, denominators, per-item
-- diagnostics, slices), and the creation timestamp. Applied transactionally
-- by apps/api/db/migrate.py.

CREATE TABLE eval_runs (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    config_hash  TEXT NOT NULL,
    git_sha      TEXT NOT NULL,
    metrics_json JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX eval_runs_created_at_idx ON eval_runs (created_at);