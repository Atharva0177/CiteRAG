DROP TRIGGER IF EXISTS chunks_tsv_before_write ON chunks;
DROP FUNCTION IF EXISTS chunks_tsv_set();
DROP INDEX IF EXISTS chunks_tsv_idx;