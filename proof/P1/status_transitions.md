# P1-T06 proof — document status API + ingestion trace propagation

Date: 2026-12-15. Branch: `p1-t06-progress-trace` (from `p1-t05-ingest-recovery`).
Zero hosted calls / zero live parser: scripted parser, real local PostgreSQL 16,
FastAPI `TestClient` over `PsycopgRepository`.

## Implementation

- `GET /documents/{document_id}` (`apps/api/routers/documents.py`) — dev-identity
  ownership via new `repo.get_document(document_id, user_id)` (JOIN on collections);
  404 for unknown or other-user documents. Response schema
  `apps/api/schemas/documents.py`: `status` (one of the seven PRD states),
  `page_count`, `pages_done`, `pages_failed`, `job_id`, `trace_id`, `error`,
  timestamps, and per-page entries (`page_no`, `parse_status`, `retry_count`,
  `parse_ms`, render geometry, sanitized `error`). No stack traces or secrets.
- Migration `0003_pages_error` adds `pages.error` (cleared on success); repo
  selects it in `get_page`/`list_pages`; `set_page_parse_result(..., error=)` and
  new `set_page_error`; new `get_document_by_id` for the worker side.
- Upload stamps a fresh `trace_id` (`new_trace_id()`) via `set_document_job`;
  `run_ingestion` keeps an existing API trace ID, else mints one — one trace ID per
  job flows API → Celery task → parser-stage logs.
- `apps/worker/observability.py` — `JobTrace` accumulates stage events
  (`job`/`render`/`parse` start/done/error with `latency_ms`, per-page `parse_ms`,
  `retry`/`failed`/`outage` with sanitized messages) and emits single-line JSON
  logs (`log_event`) on logger `citerag.worker`, all correlated by `trace_id`.
  `run_ingestion` returns `summary["trace"]` for proofs.

## Offline tests — `tests/test_document_status.py` (9 tests, all passed)

- upload response carries a 32-hex `trace_id` persisted on the document
- zero-page document: `queued`, `page_count=0`, `pages=[]`
- all seven document states exposed via GET (parametrized over `DOCUMENT_STATES`)
- unknown document → 404; other user's document → 404
- in-flight `parsing`: `pages_done=1`, `pages_failed=1`, page-level `error`/`retry_count`
  present, `"Traceback"` absent from the whole response
- terminal `indexed` with `job_id`
- `run_ingestion` without explicit trace reuses the API-stamped one; structured JSON
  log lines all carry it; trace events cover `job`/`render`/`parse`
- trace minted when absent; failed page records `error` in PG-model and trace has
  exactly 2 `retry` events + 1 `failed` event
- observability units: JSON log shape, stage timer `latency_ms`, unique trace IDs

Full suite: **340 passed, 1 skipped** offline; **341 passed** with
`CITTERAG_PG_DSN`; `scripts/check.py` clean.

## Live-PG proof

```
conda run -n cv python storage/tmp_t06_pg.py
# -> proof/P1/status_transitions.log, proof/P1/ingestion_trace.json
```

- migrations `0001`–`0003` applied fresh; `pages.error` present; 0003 down/up safe
  (covered by `tests/test_migrations.py` under `CITTERAG_PG_DSN`)
- ownership: `get_document` returns the doc for its owner, `None` for another user
- real 2-page render + scripted parser with poison page 2: page 1 `done`
  (`error=None`, `parse_ms` set), page 2 `failed` with `retry_count=2` and
  `error='page 2: poison page 2'` persisted in `pages.error`; document stays
  `parsing`, `pages_done=1`
- trace: `summary["trace_id"]` persisted on the document; full event list written to
  [`proof/P1/ingestion_trace.json`](proof/P1/ingestion_trace.json)
- API over real PG: upload returns 201 with `trace_id`; GET walks all seven states
  (`queued → rendering → parsing → chunking → embedding → indexed → failed`),
  `page_count`/`pages_done`/`pages_failed` correct, trace ID stable across states;
  poisoned doc shows `pages_failed=1` + page error through the API; unknown id → 404

Raw log: [`proof/P1/status_transitions.log`](proof/P1/status_transitions.log)

## Limitations

- Stage latencies are in-process timings; broker/queue wait time is a P7 deployment
  concern. Document-level `error` is a sanitized message; page `error` likewise.
- Trace events live in structured logs + job summary; a `trace_json` column for
  query-time traces is P3/P4 scope per PRD §8.
