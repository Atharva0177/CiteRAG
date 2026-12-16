# P0-T04 hosted NIM gateway and five-role smoke — design

**Date:** 2026-12-01
**Status:** written spec approved 2026-12-02; implementation plan written
**Requirements authority:** `PRD.md` §§5–6, 7.5–7.6, 10–12, and 17; `TASKS.md` P0-T04; `DECISION.md` D-F03 and D-P0-02
**Base at design time:** `df3a87b529abc78e2c7dc8918dda7f4421357531` on `p0-t03-parse-samples`

## 1. Goal and gates

Build one Python gateway for hosted embed, rerank, rewrite, answer, and verify calls. Configure exact provider IDs and request contracts from current official NVIDIA pages, validate them with synthetic offline fixtures, then run one explicitly authorized minimal live request per primary role and preserve sanitized evidence.

The live procedure is bounded to **at most five hosted requests**, one per primary role, with zero retries and zero fallback calls. Its authorized reason is exactly:

```text
P0-T04 provider availability and contract validation
```

The user authorized those five primary calls on 2026-12-01, conditional on design approval, implementation, and passing offline checks. The user will set `NVIDIA_API_KEY` locally before the live run. This authorization does not include fallback calls, additional probes, commits, pushes, or P0-T05.

A role that fails or is not attempted prevents P0-T04 completion until a primary succeeds or a separately authorized, evidenced fallback succeeds. D-P0-02 remains open until the P0 gate; P0-T07 and P0-T08 retain their terms and final-config responsibilities.

## 2. Scope

### Included

- Strict, versioned provider contracts with official source provenance.
- One shared synchronous `httpx` transport and five narrow role adapters.
- Environment-only credential handling, explicit live gates, safe JSON serialization, timeouts, redaction, and response metadata.
- Hand-written synthetic fixtures and socket-blocked offline replay.
- A separate five-call live smoke and sanitized proof artifacts.
- Answer JSON-schema support and per-model reasoning-control findings.
- Explicit fallback-trigger recording without fallback execution.

### Excluded

- FastAPI routes, browser code, production chat/ingestion wiring, and production prompts.
- Embedding dimension/limit/tokenizer/multilingual measurements owned by P0-T05.
- Retry, token-bucket, circuit-breaker, caching, credit-ledger, and burst work owned by P0-T06.
- Endpoint terms/privacy verification owned by P0-T07.
- Final `config/models.yaml`, production generation values, and P0 decision resolution owned by P0-T08.
- Full answer prompting, JSON repair, citation policy, verification policy, and streaming owned by later phases.
- Local parser or GPU changes.

## 3. Selected approach and components

Use pinned `httpx` with small role-specific adapters. This was selected over stdlib `urllib`, which would require more project-owned HTTP behavior, and an OpenAI SDK plus a separate rerank client, which would create two request paths without covering the model-specific rerank route.

### `apps/api/nim_gateway/contracts.yaml`

Versioned provider data, not remembered model identifiers:

- Five unique role names and exact requested model IDs.
- Exact HTTPS method/route for each role.
- Overview and API-reference URLs, access date, source update timestamps, and documented checkpoint/version.
- Supported answer JSON and reasoning controls.
- Request-contract options needed by the adapters.

This is P0 provider-contract data. It does not replace or preempt final `config/models.yaml` in P0-T08.

### `apps/api/nim_gateway/contracts.py`

Strict loader and frozen typed contracts. It rejects duplicate/unknown roles, missing provenance, non-HTTPS or unexpected hosts/routes, unsupported control declarations, and malformed values. Callers cannot inject an arbitrary model or endpoint through the public role methods.

### `apps/api/nim_gateway/roles.py`

Five request builders and response validators:

- `embed`
- `rerank`
- `rewrite`
- `answer`
- `verify`

Builders allowlist every serialized field. Chat roles share transport only; they do not share model-specific reasoning or structured-output fields. Response validators distinguish requested model, observed response model when supplied, and documented checkpoint/version. A response-model alias mismatch is recorded and flagged rather than overwritten or hidden.

### `apps/api/nim_gateway/transport.py`

Two explicit sender implementations behind one narrow interface:

- **Live HTTPX sender:** checks live authorization before every send, constructs the authorization header internally, disables redirects, applies explicit timeouts, and normalizes HTTP/transport failures.
- **Fixture sender:** matches committed synthetic request/response fixtures and cannot open sockets.

Offline tests may also use `httpx.MockTransport` beneath the live sender to verify authorization and HTTP behavior without network access. Authorization denial must occur before the mock handler is invoked.

### `apps/api/nim_gateway/gateway.py`

Single role-dispatch and result-metadata boundary. It owns serial execution support, monotonic timing, sanitized success/error envelopes, and role-validation outcomes. It performs no retry or fallback routing in P0-T04.

### `apps/api/smoke_models.py`

- Defaults to offline replay.
- Uses the same contract loader, builders, gateway, and parsers for replay and live runs.
- Requires `--live` plus every environment/config gate for hosted use.
- Executes primary roles serially, at most once each.
- Writes live evidence only beneath the selected proof output directory.
- Returns nonzero if any primary role fails or is not attempted.

## 4. Official provider contracts

All pages below were accessed read-only on 2026-12-01. No credential or inference request was sent during documentation review.

### Embed

- **Model:** `nvidia/nemotron-3.5-embed-8b`
- **Route:** `POST https://integrate.api.nvidia.com/v1/embeddings`
- **Documented checkpoint:** `Nemotron-3.5-Embed-8B-BF16`
- **Sources:** [overview](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b), [API reference](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference)
- **API-reference update:** 2026-11-24T21:49:39.466Z

Minimal smoke body:

```json
{
  "input": ["What makes a citation verifiable?"],
  "model": "nvidia/nemotron-3.5-embed-8b",
  "input_type": "query",
  "modality": "text",
  "encoding_format": "float",
  "truncate": "NONE"
}
```

The builder also supports the documented `query` and `passage` modes, but this task sends only the one query request. It omits `dimensions` to avoid preselecting a vector size. The response validator requires an indexed numeric vector and records its observed length and usage. That length is input to P0-T05, not a final dimension, consistency, input-limit, or quality decision.

### Rerank

- **Model:** `nvidia/nemotron-3.5-rerank-8b`
- **Route:** `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`
- **Documented checkpoint:** `Nemotron-3.5-Rerank-8B-BF16`
- **Sources:** [overview](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b), [API reference](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference)
- **Overview update:** 2026-10-20T23:06:40.172Z
- **API-reference update:** 2026-11-18T15:18:52.303Z

Minimal smoke body contains one query, two synthetic text passages, the exact model, and `truncate: "NONE"`. The authoritative hosted-endpoint example uses `query` and `passages`; the generic `messages` prototype elsewhere on the overview is not used.

The response validator requires two unique original-input indices, finite numeric logits, complete coverage of both inputs, and the documented descending-logit order. This is a minimal shape check, not score-range calibration, capacity verification, or ranking-quality evidence.

### Rewrite

- **Model:** `nvidia/nemotron-3.5-lightning-30b-a3b`
- **Route:** `POST https://integrate.api.nvidia.com/v1/chat/completions`
- **Documented checkpoint:** `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4`
- **Documented overview version:** `1.0-preview (08/11/2026)`
- **Sources:** [overview](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b), [API reference](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference)
- **API-reference update:** 2026-11-19T19:39:24.245Z

The smoke supplies a synthetic prior turn and an underspecified follow-up, so rewrite execution is consistent with D-F03. Its body contains `model`, `messages`, smoke-only `temperature` and `max_tokens`, `stream: false`, and:

```json
"chat_template_kwargs": {"enable_thinking": false}
```

`top_p` is omitted because temperature is explicitly set. Lightning documents a separate `reasoning_budget`; it is recorded as available but not sent with reasoning disabled. The response validator requires one choice, nonempty text content, finish reason, and usage. Reasoning-field presence is recorded without assuming that every response supplies it.

The API-reference descriptive text mentions Nano while its exact model default/example and operation identify Lightning. The exact Lightning model ID is therefore taken from the request schema/example, and the documentation inconsistency is preserved in the smoke report rather than silently substituting Nano.

### Answer

- **Model:** `nvidia/nemotron-3.5-super-vl-120b-a12b`
- **Route:** `POST https://integrate.api.nvidia.com/v1/chat/completions`
- **Documented checkpoint:** `NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4 (GA)`
- **Sources:** [overview](https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b), [API reference](https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference)
- **Overview update:** 2026-10-15T14:13:52.977Z
- **API-reference update:** 2026-11-30T17:44:12.401Z

The request uses `temperature: 0`, `stream: false`, smoke-only `max_tokens`, and:

```json
"reasoning_effort": "none"
```

The current schema documents `none`, `low`, and `high`; `none` disables reasoning tokens. The request also uses `response_format.type: "json_schema"` with a named strict schema covering the PRD answer fields:

- Root: `abstain`, `abstain_reason`, `summary`, and `paragraphs`.
- Paragraphs: arrays of sentence objects.
- Sentence object: `text`, `type` (`claim` or `connective`), `chunk_ids`, and nullable `quote`.
- All used objects disallow additional properties and require every declared field.

The synthetic prompt asks for one tiny answer from labeled non-confidential context. The smoke validates JSON parsing and the declared schema only. It does not claim production citation correctness, quote quality, connective-sentence safety, abstention quality, repair behavior, or verification policy.

The overview description still says early access while its model-version entry says GA. This label discrepancy is documented. It is not treated as model withdrawal or as grounds to hide a primary result; current availability and behavior come from the live call and P0-T07 source review.

### Verify

- **Model:** `nvidia/nemotron-3-ultra-550b-a55b`
- **Route:** `POST https://integrate.api.nvidia.com/v1/chat/completions`
- **Documented checkpoint:** `NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4`
- **Sources:** [overview](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b), [API reference](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference)
- **Overview update:** 2026-06-04T11:22:41.002Z
- **API-reference update:** 2026-11-24T11:13:40.560Z

One request batches two tiny synthetic claims. It uses `stream: false`, smoke-only overall `max_tokens`, and:

```json
"reasoning_effort": "high"
```

Ultra documents `none`, `medium`, and `high`. Its current request schema has no dedicated `reasoning_budget` or `response_format` field, and the overview marks structured output unsupported. The overall `max_tokens` cap bounds completion usage; it is not mislabeled as a dedicated reasoning-token budget.

The prompt asks for raw verifier-shaped JSON with a root `results` array. Each item has `claim_index`, `verdict` (`supported`, `partial`, or `unsupported`), and a one-line `reason`. The smoke manually parses and validates two unique result indices. It does not send Super-only fields and does not strip Markdown fences or repair malformed output. Full entailment quality and policy remain later work.

## 5. Smoke-only numeric bounds

These values bound the authorized P0 smoke. They are not represented as PRD-mandated values, production tuning, latency SLOs, or final P0-T08 configuration.

| Setting | Value |
| --- | ---: |
| Rewrite temperature | `0.1` |
| Rewrite maximum output tokens | `128` |
| Answer maximum output tokens | `512` |
| Verify maximum completion tokens | `2048` |
| Connect timeout | `10` seconds |
| Read timeout | `180` seconds |
| Write timeout | `30` seconds |
| Pool timeout | `10` seconds |
| Retained provider error-body text | maximum `16 KiB` before redaction |

Verify omits temperature and `top_p`; the recorded request makes that choice explicit. Answer and rewrite omit `top_p`. An actual read timeout is fallback-review evidence for Ultra, but a successful response below the cutoff is not relabeled as too slow using an invented threshold.

## 6. Data flow and live authorization

### Offline replay

1. Load tracked `config/settings.yaml`, which keeps `fixtures_only: true`.
2. Load and validate provider contracts.
3. Build each synthetic request through its role adapter.
4. Send it through the fixture sender and validate the synthetic response.
5. Print a sanitized summary; do not write live-looking proof or require a credential/live flag.

The autouse socket blocker remains active in pytest. Replay is also safe when invoked directly: the fixture sender has no network implementation.

### Authorized live run

1. Pass `--live` and a local, ignored settings file containing `fixtures_only: false`. The tracked safe-default config is not rewritten.
2. Require `CITERAG_ALLOW_LIVE_NIM=true`.
3. Require a nonempty `NVIDIA_API_KEY`; preflight reports presence only.
4. Require `CITERAG_LIVE_CALL_REASON` to equal the exact authorized reason above.
5. Recheck authorization inside live transport before every request.
6. Run embed, rerank, rewrite, answer, and verify serially, once each, unless a stop condition occurs.
7. Sanitize and persist each completed result before moving to the next permitted call.
8. Write the report only after all permitted outcomes are recorded; exit nonzero for any failed or unattempted role.

`conda run -n cv` inherits the launching shell environment. The key must be set locally in that environment; it must never be pasted into chat, committed files, command arguments, or proof.

## 7. Serialization, redaction, and metadata

- Requests are JSON objects built from allowlisted fields and serialized as UTF-8 with non-finite numbers rejected.
- Response JSON rejects non-standard NaN/Infinity values and must have the expected root shape.
- Only the live transport receives the API key and creates `Authorization: Bearer ...`.
- Request headers, process environment, local settings contents, and credential values are never persisted.
- Existing `apps.api.observability.redact` recursively redacts configured secrets, sensitive keys, and Bearer tokens in errors and provider data.
- Provider error text is bounded before redaction and never logged through an unredacted exception/request repr.
- Only allowlisted response headers are retained: content type, provider request/status identifiers, retry/rate metadata, and other explicitly reviewed non-secret metadata. `Set-Cookie`, authorization, proxy-authorization, and unrecognized headers are dropped.
- Successful response bodies are sanitized before storage. Because all inputs are synthetic, their request/response text may be preserved for contract review. Reasoning metadata records field presence and relevant finish/usage data; reasoning text is never treated as an instruction.
- JSON proof uses deterministic formatting and rejects non-finite values. Missing provider fields remain null or absent with an explicit note; none are fabricated.

Each result records schema version, task/reason, role, UTC start time, monotonic duration, method/route, sanitized request body, requested model, documented version/source provenance, HTTP status when available, observed response model when supplied, sanitized response body, usage, finish reason, reasoning metadata, validation outcome/error, and fallback state.

## 8. Error and fallback behavior

- **Authorization/config/preflight failure:** zero hosted calls; nonzero exit.
- **Timeout/transport failure:** record sanitized error and elapsed time; no retry.
- **HTTP error:** record status and bounded sanitized provider error data; no retry.
- **Malformed JSON/schema mismatch:** record response and validation failure; do not coerce it into success.
- **401, 403, or 429:** stop later calls and mark remaining roles `not_attempted`; do not spend more quota on likely systemic authorization/rate failures.
- **Other role-specific failure:** preserve the result and continue to the next primary once, subject to the five-call maximum.
- **Any failed/not-attempted role:** nonzero exit and incomplete P0-T04.

Fallbacks are not silently selected:

- Super VL change/withdrawal records the PRD answer-fallback trigger for `llama-3.3-nemotron-super-49b-v1.5`.
- Ultra timeout/rate limiting records the PRD verify-fallback trigger for Lightning with a lower claim batch size.
- No fallback request is made under the current five-primary-call authorization.
- No unnamed embed, rerank, or rewrite substitute is invented.

## 9. Fixtures and dependencies

`tests/fixtures/nim/` contains a manifest and five hand-written synthetic request/response fixtures. Fixture vectors are short and deliberately make no native-dimension claim. Chat content is synthetic and non-confidential. Live provider payloads are not copied unredacted into routine fixtures.

The project adds `httpx==0.28.1` to application dependencies. The Conda `cv` environment already imports that version. The lock records the resolved Python 3.12 dependency set verified from that environment:

```text
anyio==4.15.1
certifi==2026.10.23
h11==0.16.0
httpcore==1.0.9
httpx==0.28.1
idna==3.20
typing_extensions==4.16.0
```

No OpenAI SDK is added. Dependency installation/verification uses the existing locked bootstrap path and Conda `cv`; unrelated pre-existing Conda package conflicts are not claimed as fixed.

## 10. Proof contract

### `proof/P0/model_responses/`

Write one JSON artifact per primary role:

- `embed.json`
- `rerank.json`
- `rewrite.json`
- `answer.json`
- `verify.json`

If a stop condition prevents a call, its artifact records `not_attempted` and the reason without inventing HTTP or response fields. Every completed call has the metadata described in section 7. Sanitization occurs before writing.

### `proof/P0/hosted_smoke.md`

Record:

- Exact replay/live commands, git SHA, Python/runtime and dependency versions.
- Official source URLs, access date, source updates, and documented versions.
- Five role outcomes, attempted-call count, HTTP statuses, latency, requested/observed models, usage, and finish reasons.
- Exact request/response shape findings, answer JSON-schema outcome, and available/observed reasoning controls.
- Source discrepancies, failures, stop conditions, fallback triggers, and fallback non-execution.
- Offline replay/test results, artifact SHA-256 inventory, secret/header review, and explicit limitations.
- No claim that fixture success proves hosted availability, one sample proves quality/calibration/limits, or smoke values are production configuration.

## 11. Test and verification design

Use TDD RED → GREEN → REFACTOR in Conda `cv`.

### Contract and adapter tests

- Strict provenance/HTTPS/role validation and rejection of unknown or unsafe contract data.
- Exact five model IDs, methods, routes, and allowlisted request bodies.
- Embed query/passage validation and omission of a preselected dimension.
- Rerank original-index coverage, finite logits, and descending order.
- Rewrite reasoning-off shape and absence of Super-only fields.
- Answer `reasoning_effort: none`, strict JSON-schema request, and response JSON validation.
- Verify reasoning-on shape, two-claim batching, prompted JSON parsing, and absence of unsupported fields.

### Transport and safety tests

- Missing flag/key/reason, fixture mode, or wrong reason denies before the mock handler.
- Exact authorization header reaches only the intended mock transport and is absent from results/logs/artifacts.
- Redirects are disabled and all four timeouts are configured.
- Timeout, transport, HTTP, malformed JSON, non-finite number, and schema failures normalize without secret leakage.
- Sensitive response headers are dropped; allowlisted metadata survives.
- 401/403/429 stop conditions and other per-role continuation rules preserve accurate `not_attempted` outcomes.
- No retry or fallback call occurs.

### Replay and artifact tests

- All five synthetic fixtures pass under the existing socket blocker without credentials.
- Fixture and live paths share builders/parsers.
- Invalid fixtures fail rather than being silently repaired.
- Result/report schemas preserve required evidence and explicit missing fields.
- Synthetic secret canaries in mock provider errors and bodies are redacted before persistence.

### Final offline checks

Run the complete existing routine check in Conda `cv`:

```bash
conda run -n cv python scripts/check.py
```

Also run locked dependency consistency, fixture/replay, artifact-schema/link/hash, and git whitespace/secret/diff reviews. Routine checks never invoke the live smoke.

### Live verification

After offline checks pass and the user sets the key locally, run only the documented `--live` command. Verify no more than five provider requests, all result artifacts, five explicit outcomes, sanitized bodies/headers, source/model agreement or flagged aliases, and zero fallback/retry calls. Reopen artifacts independently and scan them for secrets before marking the task done.

## 12. Delivery boundaries

After written-spec approval, create the implementation plan. Implementation then uses branch `p0-t04-hosted-smoke` from the current P0-T03 HEAD, without a worktree or subagents, and marks only P0-T04 `in_progress`. `PRD.md` remains unchanged; D-P0-02 remains open.

No commit or push is authorized by this design or live-call approval. After verification, summarize evidence and stop. Do not start P0-T05 without a separate go-ahead.
