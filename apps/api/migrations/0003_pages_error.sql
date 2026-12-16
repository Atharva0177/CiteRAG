-- 0003_pages_error: P1-T06 additive field — last error message per page so the
-- status API can expose page-level failure detail (P1-T06, PRD §7.1 FR-ING-7)
-- without stack traces. Cleared on success by set_page_parse_result.

ALTER TABLE pages ADD COLUMN error TEXT;
