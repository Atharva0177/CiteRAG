-- 0001_initial: P1-T01 initial schema for users, collections, documents, pages, blocks.
-- PRD §8 key columns plus additive fields (confidential flag, page/state counts,
-- job checkpoint, trace ID, per-page retry counter). Applied transactionally by
-- apps/api/db/migrate.py.

CREATE TABLE users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE collections (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    confidential BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT collections_user_name_unique UNIQUE (user_id, name)
);

CREATE TABLE documents (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    collection_id BIGINT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
    filename      TEXT NOT NULL,
    sha256        CHAR(64) NOT NULL,
    page_count    INTEGER NOT NULL DEFAULT 0 CHECK (page_count >= 0),
    pages_done    INTEGER NOT NULL DEFAULT 0 CHECK (pages_done >= 0 AND pages_done <= page_count),
    lang_hint     TEXT,
    status        TEXT NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'rendering', 'parsing', 'chunking', 'embedding', 'indexed', 'failed')),
    job_id        TEXT,
    trace_id      TEXT,
    error         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT documents_collection_sha256_unique UNIQUE (collection_id, sha256)
);

CREATE TABLE pages (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id  BIGINT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    page_no      INTEGER NOT NULL CHECK (page_no >= 1),
    render_dpi   INTEGER,
    render_w     INTEGER,
    render_h     INTEGER,
    scale_to_pdf DOUBLE PRECISION,
    parse_status TEXT NOT NULL DEFAULT 'queued'
                 CHECK (parse_status IN ('queued', 'rendering', 'parsing', 'done', 'failed')),
    retry_count  INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    raw_output   TEXT,
    parse_ms     INTEGER,
    CONSTRAINT pages_document_page_no_unique UNIQUE (document_id, page_no)
);

CREATE TABLE blocks (
    id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    page_id   BIGINT NOT NULL REFERENCES pages (id) ON DELETE CASCADE,
    order_idx INTEGER NOT NULL CHECK (order_idx >= 0),
    class     TEXT NOT NULL,
    bbox_norm JSONB NOT NULL,
    bbox_px   JSONB NOT NULL,
    bbox_pdf  JSONB NOT NULL,
    text      TEXT NOT NULL,
    html      TEXT,
    CONSTRAINT blocks_page_order_unique UNIQUE (page_id, order_idx)
);
