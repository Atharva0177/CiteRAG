# P1-T05 proof — idempotent, resumable, failure-safe Celery ingestion

Date: 2026-12-15. Branch: `p1-t05-ingest-recovery` (from `p1-t04-parse-postprocess`).
Zero hosted calls / zero live parser: the worker takes an injected parser; proofs
use a scripted fake returning a recorded document. End-to-end runs hit real local
PostgreSQL 16 (`postgresql://postgres@127.0.0.1:55432/citerag_p1_test`) with real
150-dpi renders written under `storage/`.

## Implementation

- `apps/worker/celery_app.py` — `create_celery_app(broker_url=None, eager=False)`;
  broker from `REDIS_URL` (default `redis://localhost:6379/0`), JSON serializers,
  `task_always_eager=eager`; `register_tasks` wires
  `apps.worker.tasks.ingest.ingest_document` with `PsycopgRepository(DATABASE_URL)`
  and `build_parser(PARSE_SERVICE_URL)`.
- `apps/worker/services/checkpoints.py` — deterministic keys
  `job_key(doc)=ingest:doc:{id}`, `page_key=…:page:{n}`; `MAX_PAGE_ATTEMPTS = 3`
  (initial try + two retries, D-F04); `classify_error` maps connection/timeout/
  unavailable/refused to `"outage"`; `ParseServiceOutage`; `should_retry`;
  `pages_done_count`.
- `apps/worker/tasks/ingest.py` — `run_ingestion(repo, document_id, source_path,
  parser_factory, renders_root, …)`: privacy gate first (D-F10, confidential denied
  before any work), `set_document_job` + status `rendering` → render only if no page
  rows (idempotent) → status `parsing` → per page `_run_page_with_retry`. Done pages
  are skipped on rerun; render never repeats. Parse failure: `increment_page_retry`
  per retry, after the 3rd attempt `set_page_parse_result("failed")` — the document
  itself stays `parsing` (page-level isolation, D-F04). Outage: raises
  `ParseServiceOutage` → job pauses, page stays `queued`, retry budget untouched,
  document error recorded, `pages_done` checkpoint written. Completion records
  `pages_done`; status stays `parsing` (chunking+ are later tasks).
- `apps/worker/tasks/parse.py` — `parse_page` raises `ParseError` naming the page on
  any failure and never marks failed itself, so outages are not misclassified as
  page failures; failure marking lives in the retry layer.
- `apps/worker/tasks/render.py` — `persist_pages` now also sets
  `documents.page_count` (required by the `pages_done <= page_count` CHECK).
- `apps/api/db/repository.py` — new protocol + psycopg methods: `list_pages`,
  `set_page_count`, `set_document_status(error=)`, `set_document_job`,
  `set_pages_done`, `increment_page_retry` (all present in `0001_initial`).

## Offline tests — `tests/test_ingestion_recovery.py` (9 passed)

- failed page retried twice then `failed` (`retry_count == 2`), document stays
  `parsing`, `completed=True`
- outage pauses job (`paused=True`), all pages stay `queued` with `retry_count == 0`,
  document `parsing` + error recorded; rerun with healthy parser completes
- resume skips done pages (healthy parser called once for a 2-page doc whose page 1
  was already done), no duplicate blocks
- full rerun is idempotent even with the source file deleted (reconciles from
  checkpoints, no re-render, zero duplicate blocks/pages)
- confidential collection raises `PrivacyPolicyError` before any render/parse
- deterministic key format; `should_retry` boundary at `MAX_PAGE_ATTEMPTS - 1`

Full suite: **323 passed, 1 skipped** offline; **324 passed** with
`CITTERAG_PG_DSN`; `scripts/check.py` clean (ruff + pytest + git diff --check).

## Live-PG end-to-end proof

Command (local PG 16 on port 55432, fresh migrations `0001`+`0002`, scripted
parser, real rendered PNGs):

```
conda run -n cv python storage/tmp_t05_pg.py   # log: proof/P1/restart_recovery.log
```

Scenario 1 — poison page (doc 1, 2 pages; parser raises `ValueError` on page 2):
page 1 `done` with 1 block + raw output + `parse_ms`; page 2 `failed` with
`retry_count=2` and no blocks; document `status=parsing, page_count=2, pages_done=1,
job_id=ingest:doc:1, trace_id=trace-A, error=NULL`. → retry twice, page-level
isolation, document not failed.

Scenario 2 — parse-service outage then "restart" (doc 2; parser raises
`ConnectionError` on page 2): first run `paused=True`, page 2 stays `queued` with
`retry_count=0`, document `parsing` with `error='page 4: connection refused'`,
`pages_done=1`. Second `run_ingestion` call (simulated worker restart, healthy
parser): both pages `done`, `pages_done=2`, exactly one block per page, no
re-render — resume without duplicates.

Scenario 3 — rerun of the completed document: all pages reported `done`/skipped,
block counts unchanged (`[(1,1),(2,1)]`) — idempotent rerun.

Raw log: [`proof/P1/restart_recovery.log`](proof/P1/restart_recovery.log)

## Limitations

- Parser is injected/scripted; the live vLLM parse path remains covered by P0-T03
  smoke, not here. Celery ran eager/in-process in proofs; broker semantics
  (Redis) are config-only at this stage. Retry is in-process per job; Celery-level
  redelivery is a deployment concern for P7.
