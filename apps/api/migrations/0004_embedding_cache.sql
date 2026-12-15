-- 0004_embedding_cache: P2-T06 — chunk provenance persistence and cached
-- embeddings (PRD §8 via D-F09; vector dimension/reference per D-P0-03).
-- chunks: one indexable chunk with full provenance; chunk_blocks: ordered
-- many-to-many provenance to parse blocks; embed_cache: vectors keyed by
-- normalized-text hash AND model, so vectors are never mixed across models.
-- Additive fields (marked in apps/api/db/models.py REQUIRED_COLUMNS):
-- chunk_id natural key for idempotent reingestion, html for table chunks,
-- embed audit columns, and the cached vector itself.

CREATE TABLE chunks (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id    BIGINT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    chunk_id       TEXT NOT NULL,
    chunk_type     TEXT NOT NULL CHECK (chunk_type IN ('text', 'table', 'chart')),
    text           TEXT NOT NULL,
    embed_text     TEXT NOT NULL,
    token_count    INTEGER NOT NULL CHECK (token_count >= 0),
    section_path   TEXT,
    page_start     INTEGER NOT NULL CHECK (page_start >= 1),
    page_end       INTEGER NOT NULL CHECK (page_end >= page_start),
    continues_from BIGINT REFERENCES chunks (id) ON DELETE SET NULL,
    html           TEXT,
    embed_sha256   CHAR(64),
    embed_model    TEXT,
    vector_dim     INTEGER CHECK (vector_dim > 0),
    vector_ref     TEXT,
    embed_status   TEXT NOT NULL DEFAULT 'pending'
                   CHECK (embed_status IN ('pending', 'embedded', 'failed')),
    embed_error    TEXT,
    tsv            TSVECTOR,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT chunks_document_chunk_id_unique UNIQUE (document_id, chunk_id)
);

CREATE INDEX chunks_document_id_idx ON chunks (document_id);
CREATE INDEX chunks_embed_sha256_idx ON chunks (embed_sha256);

CREATE TABLE chunk_blocks (
    chunk_id  BIGINT NOT NULL REFERENCES chunks (id) ON DELETE CASCADE,
    block_id  BIGINT NOT NULL REFERENCES blocks (id) ON DELETE CASCADE,
    order_idx INTEGER NOT NULL CHECK (order_idx >= 0),
    CONSTRAINT chunk_blocks_pkey PRIMARY KEY (chunk_id, block_id)
);

CREATE INDEX chunk_blocks_block_id_idx ON chunk_blocks (block_id);

CREATE TABLE embed_cache (
    text_sha256 CHAR(64) NOT NULL,
    model       TEXT NOT NULL,
    vector_dim  INTEGER NOT NULL CHECK (vector_dim > 0),
    vector_ref  TEXT NOT NULL,
    vector      JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT embed_cache_pkey PRIMARY KEY (text_sha256, model)
);