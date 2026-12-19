# P4-T07 — SSE event contract proof (`POST /chat`)

PRD §7.7 FR-UI-2, §8–9, §12 Observability; decisions D-F08/D-F09/D-F10.
Suite state at proof time: **879 passed / 8 skipped**, ruff clean, zero
hosted calls (every gateway call goes through the scripted fake; conftest
blocks the network — the ASGI TestClient restores only loopback sockets,
the same pattern as `tests/test_citation_resolution.py`).

Tests: `tests/test_chat_sse.py` (21 tests). Wire formatter:
`apps/api/schemas/events.py::sse_format` — one `event:` line, one `data:`
line of compact single-line JSON (deterministic key order), one blank line.

## 1. Event order — statuses, then exactly one terminal event, always last

Contract: `rewriting → retrieving → reranking → answering → verifying →
answer`. `reranking` is emitted only when RRF fusion produced candidates
(an empty scope refuses right after `retrieving`). Exactly one terminal
event (`answer` | `refusal` | `failure`) is ever emitted, and it is last.

- `test_happy_path_streams_statuses_then_one_final_answer_event` — exact
  order on the happy path; one terminal event; `answer` last; `trace_id`
  on every frame.
- `test_router_streams_sse_wire_format_with_answer_last` — the real HTTP
  wire format via `TestClient`: `content-type: text/event-stream`,
  `Cache-Control: no-cache`, `X-Accel-Buffering: no`; every `event:`/`data:`
  line pair parses; `summary` appears only in the final payload.
- `test_strict_regeneration_streams_both_rounds_then_answers` — the one
  permitted strict regeneration (D-F08) streams
  `answering/verifying` **twice** before the single `answer`; the persisted
  trace shows `pipeline.regenerations == 1` and two verifier records.

## 2. No answer tokens, no unverified claims, ever

- `test_no_answer_text_before_the_answer_event` — every pre-terminal frame
  carries only `{trace_id, stage, attempt}`; no summary/paragraphs/chunk
  text appears anywhere before the answer event (FR-UI-2: no token
  streaming, nothing unverified displays).
- `test_answer_event_carries_display_and_citation_chips` — the answer
  event carries the complete display-safe payload: summary, paragraphs
  (text/type/badge/chunk_ids/quote/claim_index), and resolved citation
  chips (`single_block`, page number, `bbox_pdf`, `class`, verdict) —
  emitted only after the removal policy **and** citation resolution passed.
- `test_all_claims_removed_streams_refusal_without_answer_text` — all
  claims removed → `refusal` with the honest reason
  ("verification removed all 2 factual claims…"), zero answer text.
- `test_partial_claim_survives_with_visible_badge` — partial claims keep
  their visible badge (FR-UI-5) and the chip carries `verdict: partial`.
- `test_verifier_invalid_output_streams_failure_without_answer_text` and
  `test_answer_generation_failure_streams_failure_event` (initial + the
  one bounded repair call = exactly 2 `answer` calls) — verifier/generation
  failures stream `failure` with an error string and no answer text.
- `test_rerank_failure_streams_failure_event` — retrieval/rerank outage →
  `failure`, no answer text.

## 3. Abstention and confidential refusals

- `test_empty_scope_refuses_with_zero_hosted_calls` — empty eligible scope
  refuses after `retrieving` with **zero** gateway calls (the query is
  never even embedded; P3-T02 structural scope).
- `test_below_threshold_abstention_refuses_before_generation` — with a
  threshold override above the rerank logit, the turn refuses before any
  answer/verify call (P3-T05 gate; frozen config threshold is NULL =
  disabled until calibrated, D-P5-01).
- `test_confidential_collection_refuses_with_zero_calls_and_no_rows` —
  confidential collection → single `refusal` frame before any processing,
  zero hosted calls, **nothing persisted** (privacy policy / D-F10).

## 4. Durable traces and persistence (PRD §8 audit columns)

- `test_turn_persists_rewrite_user_row_and_full_assistant_trace` — the
  user row (original question + `rewritten_query`) is written after the
  rewrite stage so it survives a mid-pipeline disconnect; retrieval used
  the standalone query (embed `input`), never the anaphoric original; the
  assistant row carries `answer_json`, `verifier_json`, and `trace_json`
  with: `trace_id`, model IDs for all five roles, per-role + total gateway
  call counts, per-stage latency (`rewriting/retrieving/reranking/
  answering/verifying/total`), retrieved chunk IDs with dense/lexical/
  rerank ranks + scores + pages, the abstention decision, the rewrite
  decision, query trace, context budget usage, pipeline audit, and the
  citation chips.
- `test_trace_is_redacted_of_planted_secrets` — a secret planted in
  verifier output is `[REDACTED]` in the persisted verifier records and
  appears nowhere in answer/verifier/trace JSON (observability.redact).
- `test_disconnect_persists_honest_disconnected_outcome` — closing the
  stream mid-pipeline persists the user row plus an assistant row with
  empty content ("nothing displayed"; `messages.content` is NOT NULL) and
  `trace_json.outcome == "disconnected"`; no answer event, ever.
- `proof/P4/chat_trace_example.json` — a complete persisted turn captured
  from a **real** offline `stream_chat` run (the test-module fakes), not
  hand-written: SSE frames, user row, assistant `answer_json`,
  `verifier_json`, and the full redacted `trace_json`. Latency values are
  measured; all other fields are deterministic.

## 5. Scope, ownership, malformed requests

- `test_router_missing_question_is_422` — malformed body → 422 before any
  streaming.
- `test_router_unknown_conversation_is_404`,
  `test_router_conversation_collection_mismatch_is_404`,
  `test_router_doc_outside_collection_is_404` — ownership/scope violations
  are 404 (never 403, the repo-wide convention) and spend zero gateway
  calls.

## 6. Citation provenance degradation

- `test_missing_block_provenance_degrades_honestly` — a cited chunk with
  no stored blocks resolves to `all_chunk_blocks` with an explicit reason
  and empty highlight blocks — never a guessed region (P4-T06 FR-VER-5).

## Implementation notes

- `apps/api/services/chat_orchestrator.py::stream_chat` yields
  `{"event", "data"}` dicts; `apps/api/routers/chat.py` renders them with
  `sse_format` into a `StreamingResponse` (`text/event-stream`,
  `no-cache`, `X-Accel-Buffering: no`). With no `chat_services` injected
  the route emits one honest `failure` (`chat_services_not_configured`).
- `apps/api/services/regenerate.py` was refactored additively: the P4-T05
  pipeline is now `iter_pipeline_events` (a generator yielding
  `{stage, attempt}` before each stage, returning the `PipelineDecision`
  as its `StopIteration` value); `generate_verified_answer` is a thin
  wrapper — the P4-T05 public API and all 20+ T05 tests are unchanged.
  Additive `PipelineDecision` fields: `verifier_records` (redacted
  entailment record per verified attempt) and `gateway_calls`.
- `apps/api/verifier/policy.py::DisplaySentence` gained the additive
  `claim_index` field (enumerate_claims document order) so chips can be
  keyed to verifier verdicts.
- `apps/api/repositories/chunks.py` gained `list_chunk_blocks` (protocol +
  psycopg): chunk → ordered block provenance joined through
  `chunk_blocks`/`blocks`/`pages`, ordered by (page_no, order_idx).
- The trace's per-role call counts come from a transparent counting
  gateway proxy, so they are correct in production too (the real
  `HostedCallGateway` exposes no call log).