-- 0006_conversations: P3-T01 conversations + messages (PRD §8, D-F09).
-- conversations carry collection ownership; messages carry the original
-- question (content), the standalone rewritten query, and the
-- answer/verifier/trace JSON audit columns with timestamps. Applied
-- transactionally by apps/api/db/migrate.py.

CREATE TABLE conversations (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    collection_id BIGINT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE messages (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id BIGINT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    rewritten_query TEXT,
    answer_json     JSONB,
    verifier_json   JSONB,
    trace_json      JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX messages_conversation_id_idx ON messages (conversation_id);