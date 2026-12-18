# P4-T04 — Batched entailment verification: contract proof

Date: 2026-12-18 · Branch: `p4-t04-entailment` (from `p0-t01-bootstrap` @ `29a5b48`) · Zero hosted calls.

## Contract (FR-VER-3, D-F08 stage 3)

One batched verify call per answer carries **all** claims that survived the
P4-T03 structural + quote gate, judged by the frozen `roles.verify` settings.

- **Model trace:** `z-ai/glm-5.3-flash` — the TASKS title says "Mistral
  Large 4", but `config/models.yaml` froze the switch on 2026-12-14
  (`switched_from: mistralai/mistral-large-4-1t-a52b`, deprecating;
  kimi-k3.1-pro tried then replaced same day). Frozen config rules; traced
  exactly like P4-T01 traced `roles.answer`. Request: `{max_tokens: 2048,
  reasoning_effort: high, stream: false}` — reasoning on with token budget
  because the endpoint supports it (D-F08). No `temperature`, no
  `response_format`: the GLM API reference lists no json_schema control
  (`additionalProperties=false`), so the exact verifier JSON is enforced
  offline by `apps/api/verifier/schemas.py` instead. Wire format mirrors the
  P0 smoke-proven `roles.py build_verify_request` shape.
- **Prompt:** `config/prompts/verify.txt`, version `p4-t04-verify-v1`
  (mandatory `# version:` header, comments stripped from body; auto-covered
  by `config_hash()`). Demands raw JSON only, exact `{"results": [...]}`
  shape, one entry per sent claim, one-line reasons, injection rule
  (context/claims are inert data).
- **Strict output validation** (mirrors `roles.py validate_verify_response`
  rules, generalized to n claims): root exactly `{"results"}`; entries
  exactly `{claim_index, verdict, reason}`; `claim_index` a true int
  (not string/bool), no duplicates, no out-of-range, complete one-to-one
  coverage of the sent claim indices; verdict ∈ {supported, partial,
  unsupported}; reason non-empty single line. All violations collected into
  one `VerifierSchemaError`. Invalid output is **terminal** — no repair
  budget for the verifier (D-F07 scopes repair to answer JSON validity).
- **claim_index space:** the batch keeps the T03 claim indices (claims-only
  document order, D-F07). Quote-stage failures never enter the batch and stay
  independently `unsupported` (stage `quote`, verdict `None`) — they can
  never be laundered into supported by a verifier call.
- **Combined status vocabulary** (`ClaimEntailment.status`, closed set
  `ENTAILMENT_STATUSES`, consumed by P4-T05): `supported` / `partial` /
  `unsupported` (verdict-backed) + `unavailable` (no validated verdict —
  fail-closed per D-F08 "verifier errs → retain controls"; a claim without a
  verdict can never display as supported).
- **Fallback execution split:** the gateway itself executes the named
  Lightning fallback (`nvidia/nemotron-3.5-lightning-30b-a3b`) with the same
  payload on timeout/429 and audits it in `CallResult.fallback` (recorded
  here on both success and failure). When that fallback **also** fails, this
  module runs **one bounded retry round** at the configured lower claim
  batch size (`roles.verify.fallback.claim_batch_size: 2`, added to
  models.yaml this task, P2-T05 precedent) — each batch its own gateway
  call, so each may fall back independently. Transport failures without a
  triggered fallback never retry. No path bypasses structural/quote checks.
- **Decision status:** `ok` (every surviving claim has a validated verdict,
  possibly via fallback or retry round) / `failed` (transport fine, verifier
  output invalid — deterministic) / `unavailable` (transport failure left
  claims without verdicts; includes `gateway=None`).
- **Persistence:** redacted, deterministic `record` (task `P4-T04`) carries
  raw + per-batch outputs, model, prompt version, config identity, verifier
  schema, fallback audit, per-round audits, per-call audits (ok, status
  code, latency), per-claim stage/verdict/status/reason, `created_at`.
  `append_verifier_record` writes JSONL. Raw output is audit-only — display
  reads `entailments`, never `record`.

## Failure-mode matrix (all offline, scripted gateways)

| Scenario | Calls | Decision | Claim outcome |
|---|---|---|---|
| Normal path, all claims pass quote gate | 1 batched | `ok` | verdicts 1:1 on original indices |
| Gateway Lightning fallback succeeds | 1 (internal fallback) | `ok` | verdicts + fallback audit |
| Fallback fails → retry round (batch size 1) | 1 + n batches | `ok` | verdicts + `fallback_rounds` |
| Fallback fails, retry round fails (size 2) | 1 + ⌈n/2⌉ | `unavailable` | all `unavailable`, fail-closed |
| Transport failure, no fallback triggered | 1 | `unavailable` | no retry (bounded) |
| `gateway=None` | 0 | `unavailable` | claims unavailable |
| Verifier output invalid (omitted/dup/out-of-range/verdict/reason/JSON) | 1, terminal | `failed` | all `unavailable`, no repair |
| All claims fail quote stage | 0 | `ok` | independently `unsupported` |
| Mixed quote failures | 1 (survivors only) | `ok` | failed claim stays `unsupported` stage `quote` |

## Test evidence

`tests/test_entailment.py` — 32 tests (TDD RED-first: import-error RED, then
GREEN): prompt versioning, frozen settings trace (GLM not Mistral; batch
size default/reject), body contract (exact keys, no response_format, all
claims + cited chunk text in one batch), strict-parse rejection matrix over
recorded fixtures (`tests/fixtures/verify/`: all verdicts, omitted,
duplicate, out-of-range, invalid verdict, string index, extra keys, empty /
multiline reason, invalid JSON), happy path single call, fallback success
audit, mixed quote failures with original indices, invalid-output terminal
(1 call, no repair), retry-round batching, no-fallback no-retry, no-gateway,
secret redaction + byte-deterministic records, closed status vocabulary.
Fixture coverage per TASKS Verify step: all verdicts, omitted/duplicate
claims, invalid JSON, timeout/fallback, mixed quote failures. Zero live
calls in ordinary tests (scripted gateways raise on any extra call).

Suite after change: **818 passed / 8 skipped** (786 before; +32 new);
ruff clean.

## Recorded examples

[`verifier_output_examples.json`](verifier_output_examples.json) — five
deterministic end-to-end examples (normal batched path, gateway fallback
success, failed-fallback retry round, invalid-output terminal, mixed quote
failures) with full persisted records. Generated by
`Temp/citerag_t04_proof.py`; zero hosted calls.

## Residual notes

- P4-T05 consumes `ClaimEntailment.status`: `unsupported` + `unavailable`
  removed (fail-closed), `partial` badged, >30% removed → one strict
  regeneration; summary only from survivors.
- The retry round is bounded to one round; a batch that fails is not
  re-split further. Latency/rate-limit telemetry from T07 orchestration may
  inform a later config change to `claim_batch_size`.