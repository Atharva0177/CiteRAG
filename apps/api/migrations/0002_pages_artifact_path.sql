-- 0002_pages_artifact_path: P1-T03 additive field — reference to the stored
-- rendered PNG artifact for each page (geometry provenance, D-F04).

ALTER TABLE pages ADD COLUMN artifact_path TEXT;
