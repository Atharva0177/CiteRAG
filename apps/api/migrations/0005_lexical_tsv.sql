-- P2-T07 (FR-IDX-3): lexical tsvector over chunk text.
-- The `simple` configuration tokenizes without stemming or stopword removal,
-- so Hindi/Marathi (Devanagari) tokens are preserved verbatim.

CREATE FUNCTION chunks_tsv_set() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.tsv := to_tsvector('simple', coalesce(NEW.text, ''));
    RETURN NEW;
END;
$$;

CREATE TRIGGER chunks_tsv_before_write
    BEFORE INSERT OR UPDATE OF text ON chunks
    FOR EACH ROW EXECUTE FUNCTION chunks_tsv_set();

CREATE INDEX chunks_tsv_idx ON chunks USING GIN (tsv);

-- Backfill rows written before this migration existed.
UPDATE chunks SET tsv = to_tsvector('simple', coalesce(text, '')) WHERE tsv IS NULL;