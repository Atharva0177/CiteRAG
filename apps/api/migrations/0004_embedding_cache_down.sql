-- 0004_embedding_cache_down: roll back P2-T06 tables in reverse dependency
-- order (chunk_blocks -> chunks -> embed_cache).

DROP TABLE IF EXISTS chunk_blocks;
DROP TABLE IF EXISTS chunks;
DROP TABLE IF EXISTS embed_cache;