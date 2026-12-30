# P6-T03 proof — chat, SSE status, verified answer, and failure states

Branch `feat/p6-t03-chat`, base `6a6140d` (P6-T02). Wire contract consumed unchanged from
P4-T07 `apps/api/services/chat_orchestrator.py` + `apps/api/routers/chat.py`: five stage events
(`rewriting → retrieving → reranking → answering → verifying`, data `{trace_id, stage, attempt?}`)
then exactly one terminal event (`answer` / `refusal` / `failure`). The confidential gate refuses
before any processing; that refusal arrives as the terminal `refusal` event and renders like any
other refusal — no special client path, no fake citations.

## Deliverables

| Area | File | What it does |
|---|---|---|
| Question box | `apps/web/components/chat/question-box.tsx` | textarea + ask/cancel; disabled while a turn is pending; input cleared on submit (empty ⇒ ask stays disabled — honest, not a bug) |
| Scope controls | `apps/web/components/chat/scope-controls.tsx` | collection select (confidential collections labelled "confidential — local models only"), per-document checkboxes with ingestion `StatusBadge`, "none checked = whole collection" |
| Status line | `apps/web/components/chat/status-line.tsx` | merged T01 exports kept verbatim (`ChatUiState`, `STAGE_TEXT`, `statusLineText`); new `StatusLine({completed, stage})` renders `Rewriting ✓ → Retrieving ✓ → …` with `role="status" aria-live="polite"`; unknown stage labels pass through instead of being dropped |
| Answer card | `apps/web/components/answer/answer-card.tsx` | summary, paragraphs with claim sentences as individually-addressable spans (stable 0-based `data-claim-index` across the whole answer), numbered Sources with document/page/quote/verdict and "supports claim N" |
| History | `apps/web/components/chat/history-list.tsx` | persisted turns re-rendered from `GET /conversations/{id}/messages`; strict `parseStoredAnswer` (object, `outcome === "answer"`, string summary, array paragraphs/citations — anything else ⇒ `null` and the stored content renders as a notice, never a fake answer) |
| Message list | `apps/web/components/chat/message-list.tsx` | per-turn state machine: `pending` shows only the status line; `settled` renders answer card, refusal notice, or honest turn notice/error with retry |
| Chat page | `apps/web/app/chat/page.tsx` | collection list + auto-select, conversation creation, per-collection reset, `doc_ids: null` when nothing checked, `AbortController` per turn, cancel marks pending turns cancelled |

## Truthfulness rules (the point of this task)

1. **Original question visible whole turn** — `turn-question` renders immediately on submit and is never removed by streaming.
2. **No answer content before the terminal event.** While `pending`, only the status line renders; the answer DOM (`answer-card`) cannot exist. Asserted in both unit and e2e suites.
3. **Answer content only from the terminal `answer` event.** No token streaming exists in the client; `streamChat` surfaces `answer` as one result.
4. **Every non-answer terminal state is an honest notice, never a silent empty answer:**
   - `refusal` → "Refused: {reason}"
   - `failure` → "The pipeline failed honestly: {error}. No answer was produced."
   - stream ended without terminal → "The stream ended before a verified answer arrived. Nothing was answered — you can retry."
   - disconnect (user cancel) → "Cancelled — no answer was produced."
   - disconnect (not cancel) → "Connection lost mid-stream. The question was not answered."
   - transport failure → "Could not reach the server: {error}"
   - HTTP error → "The server rejected the request (HTTP {status}): {detail}"
5. **Retry only where meaningful** — failed/stream-ended/lost turns offer retry; cancels do not (user asked to stop). Retry replays the same question as a new turn.
6. **Cancel aborts the wire, not just the paint** — `AbortController.abort()` propagates through `streamChat`'s signal; the scripted-stream harness wires `init.signal` abort into the mock stream so a late answer cannot surface. E2e asserts the answer card never appears after cancel even when the server responds late.

## Verification

| Gate | Command | Result |
|---|---|---|
| Unit/component | `npm test` (vitest, 9 files) | 92 passed / 92 (9 files) |
| Typecheck | `npm run typecheck` | 0 errors |
| Lint | `npm run lint` | 0 errors |
| E2E | `npm run test:e2e` (Playwright, real browser, mocked SSE) | 19 passed / 19 (13 prior + 6 chat) |
| Secrets audit | `npm run audit:secrets` | PASS — 76 build files scanned, no credential material |

Full Playwright output: [`proof/P6/sse_ui_tests.log`](sse_ui_tests.log).

### Coverage highlights

- **Scripted SSE (vitest, 24 chat-component tests):** stages-in-order with no answer before
  terminal, refusal reason, failure + retry producing an answer, mid-stream failure, cancel
  (turn notice, cancel button gone, input usable again), stream-ended, malformed frame then
  answer still renders, doc scope (`doc_ids: null` vs `[11]`), history re-render from 4
  persisted messages.
- **Playwright e2e (6 chat specs + 13 prior):** answer happy path with summary/sources and the
  status line retired; refusal with reason and no answer card; failure → retry → answer
  (2 chat calls observed); stream-ended; unreachable API (`route.abort()`) → honest transport
  failure; cancel with a 4 s-delayed server response → cancel notice, late answer never
  surfaces.
- **Known environment note:** jsdom worker startup can time out on a cold OS file cache
  (~22 s first `require("jsdom")` on this HDD); warming the cache fixes it. Not a code fault —
  node-env suites are unaffected.

### Deviations

- None against the task steps. `apps/web/tests/chat.spec.ts` in the task's Files line became
  `tests/chat-components.test.tsx` (unit) + `tests/e2e/chat.spec.ts` (Playwright), matching the
  repo's split from P6-T01/T02.