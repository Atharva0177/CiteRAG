# P6-T01 Proof — Secret Bundle Audit

**Date:** 2026-12-29 · **Branch:** `feat/p6-t01-web-shell`

Two layers keep provider credentials out of the browser (PRD §12, D-F09).

## Layer 1 — built-bundle scan (`scripts/audit-secrets.mjs`)

`npm run audit:secrets` walks the production build output (`.next/`) and fails
(exit 1) on any of:

- `nvapi-` style NIM keys (regex `nvapi-[A-Za-z0-9]{8,}`)
- literal identifiers `NVIDIA_API_KEY`, `DATABASE_URL`
- `NIM_*` environment references (`NIM_[A-Z_]{3,}`)
- `sk-`/`pk-`/`key-` style secret literals

Exit 2 if no build output exists (never silently passes).

**Result (2026-12-29, after `npm run build`):**

```
audit:secrets: PASS — 73 build files scanned, no credential material
```

The only build-time environment reference in the client bundle is
`NEXT_PUBLIC_API_BASE_URL`; the API base URL defaults to `http://127.0.0.1:8000`
and privileged calls (parse, embed, rerank, LLM) happen only in `apps/api`,
which is never bundled into `.next`.

## Layer 2 — source-level guard (`tests/secret.test.ts`)

Runs with every `npm test`. Scans all `lib/`, `app/`, `components/` sources and
fails on:

- `process.env.NVIDIA_*`, `process.env.NIM_*`, `process.env.DATABASE_URL`
  access (regex-enforced)
- any `nvapi-` literal
- `any` public env reads beyond `NEXT_PUBLIC_API_BASE_URL`

`lib/config.ts` is the single exempted file: it *names* the forbidden env keys
(`FORBIDDEN_PUBLIC_ENV_PREFIXES`/`FORBIDDEN_PUBLIC_ENV_NAMES`) as data for
defense-in-depth tests, never reads them.

## Runtime check

Playwright e2e (`tests/e2e/smoke.spec.ts`) drives the built app against mocked
API/SSE fixtures; no test ever loads `.env`, and no fixture contains
credential-shaped strings (the OpenAPI snapshot was scanned before commit).