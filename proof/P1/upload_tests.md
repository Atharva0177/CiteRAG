# P1-T02 proof — collections, validated upload, duplicates, privacy block

Date: 2026-12-14. Branch: `p1-t02-upload-privacy` (from `p1-t01-db-migrations`).
Zero hosted calls: full suite runs with sockets blocked (tests/conftest.py);
`tests/test_upload.py` restores socket attrs only for the in-process ASGI
transport's event-loop self-pipe — no route performs outbound I/O, and the
hosted-indexing block is asserted by `plan_ingestion` raising before any
gateway import.

## Implementation

- `apps/api/main.py` — FastAPI factory `create_app(settings, repo, storage_root=...)`; production wiring needs `DATABASE_URL` + `PsycopgRepository`; tests inject a fake repo.
- `apps/api/routers/collections.py` — `GET /collections`, `POST /collections` (201, 409 on duplicate name), dev-identity scoped (`apps/api/identity.py`, environment development/test only — D-F09: not multi-user auth).
- `apps/api/routers/documents.py` — `POST /collections/{id}/documents` multipart; 404 foreign collection; 415 unsupported extension / magic mismatch / empty; 413 over `upload_max_bytes`; 409 duplicate SHA-256 with `existing_document_id` (D-P1-03 REJECT selection); 201 with document ID otherwise.
- `apps/api/services/storage.py` — extension allowlist PDF/PNG/JPG/JPEG + magic prefix (`%PDF-`, `\x89PNG\r\n\x1a\n`, `\xff\xd8\xff`), filename sanitize (basename, safe chars, no leading dots, ≤128 chars), streaming SHA-256, size cap, stored under `storage/uploads/<sha[:2]>/<sha><ext>` (refuses web-public root names).
- `apps/api/db/repository.py` — `Repository` protocol + lazy-psycopg `PsycopgRepository` over P1-T01 schema.
- `apps/worker/tasks/ingest.py` — `plan_ingestion(confidential=...)` calls `PrivacyPolicy.assert_hosted_allowed` BEFORE any chunk leaves the machine (D-F10); raises `PrivacyPolicyError` for confidential collections.
- Config: `upload_max_bytes: 52428800` added to `apps/api/config.py` (strict Settings + defaults + validation) and `config/settings.yaml`.
- Deps pinned: fastapi==0.115.14, starlette==0.46.2, pydantic==2.14.1, pydantic_core==2.50.1, annotated-types==0.8.0, uvicorn==0.27.1, click==8.5.0, python-multipart==0.0.34 in `pyproject.toml` + `requirements-dev.lock`.
- DECISION.md D-P1-03: REJECT selection recorded 2026-12-14 (status stays open until P1 gate).

## Test evidence

`tests/test_upload.py` — 17 tests: create/list collections; duplicate name 409;
PDF/PNG/JPG/JPEG accepted + bytes stored under uploads; unsupported ext 415;
bad magic 415; oversized 413; empty 415; duplicate SHA-256 in collection → 409
with `existing_document_id`, no second row; same bytes in another collection →
201; foreign collection → 404; traversal filename sanitized; sanitize/validate
unit tests; confidential collection uploads fine but `plan_ingestion` raises
`PrivacyPolicyError`, non-confidential passes.

```
$ conda run -n cv python -m pytest tests/test_upload.py -q
17 passed, 1 warning in 0.56s

$ conda run -n cv python -m pytest tests/ -q
285 passed, 1 skipped, 1 warning in 30.13s

$ conda run -n cv python scripts/check.py
Offline checks passed; no hosted model procedure was invoked.
```

(1 skipped = PG-gated migration test without CITTERAG_PG_DSN.)
