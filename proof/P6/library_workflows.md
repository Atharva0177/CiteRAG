# P6-T02 Proof — Collections, Library, Upload, Delete, Live Progress

**Task:** P6-T02 (`feat/p6-t02-library`, cut from `feat/p6-t01-web-shell` @ f1182fb)
**Closed:** 2026-12-29
**PRD:** §7.7 FR-UI-1, §7.1 FR-ING-7, §9 | **Decisions:** D-F09, D-P1-03

## Deliverables

| Surface | File(s) | What it does |
|---|---|---|
| Backend DELETE | `apps/api/routers/documents.py`, `apps/api/db/repository.py` | `DELETE /documents/{id}` → 204 / 404 / 502 (commit 74bd38a, TDD red-first) |
| Backend listing | `apps/api/routers/documents.py` | `GET /collections/{id}/documents` → `DocumentSummaryOut[]` incl. `pages_failed` |
| OpenAPI fixture | `apps/web/tests/fixtures/openapi.json` | Regenerated from live app; secret-scanned; contract test maps `DocumentSummaryOut` |
| Typed client | `apps/web/lib/api.ts`, `apps/web/lib/types.ts` | `listDocuments(collectionId)`, `deleteDocument(documentId)`; `DocumentSummary` type |
| Library UI | `apps/web/app/library/page.tsx`, `components/collections/`, `components/documents/` | Picker + create, upload, list with 7-state badges, page progress, two-step delete, polling |
| Unit tests | `apps/web/tests/library-components.test.tsx` (15), `api.test.ts` (+2), `contract.test.ts` | Component behaviour, upload error mapping, client surface |
| E2E | `apps/web/tests/e2e/library.spec.ts` (8) | All Playwright scenarios below |
| Backend tests | `tests/test_document_delete.py` (7+1 PG), `tests/test_list_documents.py` (4+1 PG), `tests/test_upload.py` FakeRepo extensions | Red-first, then implementation |

## Backend design notes

### DELETE /documents/{id} — retry-safe ordering

1. **Qdrant first** — scoped filter delete (`citterag_chunks`, collection_id, document_id). On
   `VectorStoreError` → **502 "index delete failed; document not deleted, retry is safe"** with
   nothing half-deleted.
2. **DB row second** — `DELETE ... USING collections WHERE d.id = %s AND c.user_id = %s
   RETURNING d.id`; FK cascades remove pages/blocks/embedding-cache chunks (verified in
   migrations 0001+0004). `False` → **404** (unknown *or* foreign — never 403, per ownership
   non-disclosure convention).
3. **Stored original last** — `uploads/<sha[:2]>/<sha>.*` glob unlink, `missing_ok`.

### GET /collections/{collection_id}/documents

Ownership join (404 on unknown/foreign collection), ordered by document id. `pages_failed`
computed per document via `repo.list_pages` — deliberate dev-scale N+1 with an in-code comment;
collapses to a single grouped COUNT query when scale demands.

### Polling deviation (documented)

TASKS step names `GET /documents/{id}` polling. The library instead polls
`GET /collections/{id}/documents` every 2.5 s while any document is non-terminal
(`queued`/`rendering`/`parsing`/`chunking`/`embedding`): one call returns status *and*
page counts for every row, and the existing P1-T06 `GET /documents/{id}` status route
remains available for single-document inspection. Same data, one request per tick instead
of N.

## Frontend behaviour

- **Collection picker**: list with `aria-current`, confidential suffix, create form
  (trimmed name, confidential checkbox), auto-select first, empty state.
- **Upload**: multi-file, `accept=".pdf,.png,.jpg,.jpeg"`, disabled while in flight; errors
  mapped by `uploadErrorText` — 415 type, 413 size (50 MiB default matching
  `upload_max_bytes`), 409 duplicate rendered per D-P1-03 with `existing_document_id`
  ("...already exists in this collection (document #7)."). Input value reset so the same
  file can be re-picked after a failure.
- **Status badges**: all seven states labelled; unknown states pass through verbatim;
  terminal = `indexed`/`failed` (stops polling).
- **Page progress**: "N/M pages (K failed)"; `pages_failed > 0` → row-scoped `role="alert"`.
- **Delete**: two-step confirm (arm → confirm/cancel), both disabled while the request is
  pending (`busy` prop), row kept on failure with the error surfaced; success refreshes.
- **No success before server confirmation**: delete/remove only after 204; upload only
  appears after 201 round-trip.

## Verification

| Gate | Result |
|---|---|
| Python offline suite | **1164 passed, 10 skipped** (ruff clean) |
| PG-gated delete + list | pass on `citerag_pg_test` (CITTERAG_PG_DSN, self-managed migrate down/up) |
| `npm test` (vitest) | **68/68** (53 T01 + 15 library components) |
| `npm run typecheck` | 0 errors |
| `npm run lint` | 0 errors, 0 warnings |
| `npm run build` | clean (part of e2e preflight) |
| `npm run audit:secrets` | PASS — 76 build files |
| `npm run test:e2e` | **13/13** (5 smoke + 8 library) — [`library_playwright.log`](library_playwright.log) |

### E2E coverage (library.spec.ts)

1. All seven ingestion states render with truthful badges.
2. Collection isolation: switching collections swaps the document list.
3. Partial page failure shows an accessible row-scoped alert.
4. Unsupported upload shows the server-enforced 415 type error.
5. Duplicate upload shows the D-P1-03 reject message with the existing id.
6. Ingestion progress polls: a queued document updates to indexed live.
7. Delete requires confirmation: cancel keeps the row, confirm removes it (204).
8. A failed delete (502) surfaces the error and keeps the row; Retry restores the list.

Fixtures use `page.route` mocks against `http://127.0.0.1:8000` — no live backend, no
provider credentials, fully offline.

## Notes

- Strict-mode alert collision: Next.js injects `__next-route-announcer` with `role="alert"`;
  page-failure assertions scope to `getByTestId("document-row")`.
- `vitest.config.ts` gained an `@` alias mirroring tsconfig paths (Next resolves natively).
- Later-registered `context.route` handlers win for the same URL — used by the delete and
  polling specs to override the shared `summary()` fixture.