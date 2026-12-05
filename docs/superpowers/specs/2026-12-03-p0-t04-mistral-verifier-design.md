# P0-T04 Mistral Large 4 verifier replacement design

## Context and decision

P0-T04's original authorized five-role run produced passing embed, rerank, rewrite, and Super VL answer evidence. Ultra returned HTTP 200 but its content was a top-level JSON array rather than the required `{"results":[...]}` object. Strict validation correctly failed; no repair, retry, fallback, or rerun occurred. Offline remediation subsequently made the Ultra prompt explicit and preserved redacted response-envelope metadata on validation failures, but no hosted confirmation of that prompt change occurred.

Atharva selected `mistralai/mistral-large-4-1t-a52b` as the new primary entailment verifier, approved the contract and evidence design on 2026-12-03, and authorized exactly one new full five-role live procedure after implementation and offline checks. The original Ultra evidence remains immutable historical evidence.

Scope is verifier replacement only. Ultra remains the PRD's P5 evaluation judge. Lightning remains the named verifier fallback when verification is too slow or rate limited. No fallback call is authorized in this procedure.

## Official provider evidence

Sources read on 2026-12-03:

- Overview: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b
- API reference: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b/apireference
- API reference update: `2026-11-30T17:44:10.879Z`; OpenAPI `3.1.0`, API version `1.0.0`.

The exact model enum is `mistralai/mistral-large-4-1t-a52b`. Use documented-version label `Mistral Large 4 (NVFP4)` from the overview description; do not invent a GA or preview status. Set the new source `accessed_on` to `2026-12-03`. The route is `POST https://integrate.api.nvidia.com/v1/chat/completions`. The documented context window is 262,144 tokens. `max_tokens` includes reasoning and final answer tokens. `reasoning_effort` accepts `none` and `high`; the request schema says default `high`, while descriptive reference text says omission is served as `none`. This procedure explicitly sends `high` and does not rely on either default.

The overview labels structured output supported, but the API reference declares neither `response_format` nor `json_schema`. Preserve this discrepancy. Use prompted raw JSON and strict manual validation; do not send an undocumented structured-output field. `chat_template_kwargs` is also absent and its thinking switch is documented as not honored.

The overview's relative modification label is not an exact timestamp, so `overview_updated_at` remains null. Overview claims of endpoint availability are documentation claims, not live availability proof.

## Requirements and decision records

Update only verifier-specific requirements and records:

- PRD model table: replace the verify primary with Mistral Large 4.
- PRD FR-VER-3: require one batched Mistral Large 4 entailment call with the existing verdict enum and one-line reasons.
- PRD P0 hosted-control assumptions: name Mistral for verifier reasoning discovery.
- DECISION model register, D-F03, D-F08, and D-P0-02 verifier references: replace the primary verifier name and preserve the existing Lightning fallback policy.
- Keep PRD and DECISION references to Ultra as P5 judge unchanged.
- Keep D-P0-02 open until live evidence exists. Record the approved substitution and final evidence in decision history without claiming production quality or terms resolution.

No unrelated requirement, task, fallback trigger, evaluation metric, or production latency target changes.

## Gateway contract

Reuse the existing single gateway, typed role adapter, transport allowlist, orchestration, redaction, and evidence writer.

Verify request body contains only:

```json
{
  "model": "mistralai/mistral-large-4-1t-a52b",
  "messages": [
    {"role": "system", "content": "explicit object-root verifier prompt"},
    {"role": "user", "content": "synthetic context and exactly two claims"}
  ],
  "max_tokens": 2048,
  "reasoning_effort": "high",
  "stream": false
}
```

The actual system prompt retains the completed offline remediation: an explicit two-result `{"results":[...]}` example and `Do not return a top-level array.` The committed smoke inputs remain synthetic GPU/citation text.

Do not send temperature, `top_p`, `response_format`, `json_schema`, `chat_template_kwargs`, tools, or penalties. The smoke-only `max_tokens=2048` is not production configuration or a dedicated reasoning budget.

Response validation remains strict:

- one choice, nonempty text content, nonempty finish reason, usage object;
- raw valid JSON without Markdown fences, repair, or array-to-object conversion;
- exactly one root key, `results`, containing exactly two verdicts;
- exact `claim_index`, `verdict`, and `reason` fields, unique indices 0 and 1, allowed verdict enum, and nonempty one-line reasons;
- safe observed-model, usage, finish, and reasoning metadata even when content validation fails;
- recursive configured-secret redaction for both successful and failed validation metadata.

Model aliases are reported, never rewritten. The Mistral schema mismatch does not activate the slow/rate-limited Lightning fallback. Fallback metadata remains `executed: false` unless a documented trigger is observed; this procedure never executes fallback calls.

## Evidence layout and historical integrity

Keep these original artifacts and logs unchanged:

- `proof/P0/hosted_smoke.md`
- `proof/P0/model_responses/`
- `proof/P0/t04_offline_check.log`
- `proof/P0/t04_replay.log`
- `proof/P0/t04_live_verification.log`

Update generated-report narrative for current runs: replace Ultra-specific verifier claims with Mistral's prompted-JSON/manual-validation contract, reasoning-default discrepancy, and structured-output documentation discrepancy. This source change must not regenerate or alter the original Ultra report.

Write current Mistral evidence separately:

- `proof/P0/mistral_model_responses/{embed,rerank,rewrite,answer,verify}.json`
- `proof/P0/mistral_hosted_smoke.md`
- `proof/P0/mistral_offline_check.log`
- `proof/P0/mistral_replay.log`
- `proof/P0/mistral_live_verification.log`

Update live CLI output routing and offline/replay preflight paths so old success logs cannot authorize the new procedure. The offline replay remains default and requires no credential. Live settings remain ignored under `storage/`; no credential enters source, arguments, logs, chat, or proof.

Refactor the independent proof verifier to accept explicit report/response path arguments. Its exact original Ultra prompt exception is valid only for the original response directory. Current Mistral artifacts must match current builders exactly. Verify both evidence sets without network access: explicit outcomes, at most five attempts per run, exact requests, passed-response validators, allowlisted headers, artifact hashes, links, whitespace, bearer patterns, and configured-secret absence.

`TASKS.md` links both current Mistral proof and original Ultra history. Original failure outcomes remain visible; current proof never rewrites them into passes.

## TDD and offline verification

Use Conda `cv`, inline execution, task branch `p0-t04-hosted-smoke`, no subagents, and no worktree.

Write failing tests before implementation for:

1. Exact Mistral model/source/request controls and transport allowlist.
2. Exact verify body, explicit object-root prompt, absent unsupported fields, and continued bare-array rejection.
3. Deterministic fixture/builder agreement and synthetic response validation.
4. Mistral-only live output/report/preflight paths and immutable original paths.
5. Independent verifier path handling and original-only legacy prompt exception.
6. Failed-validation metadata preservation and secret redaction regressions from the interrupted remediation.

Regenerate deterministic fixtures only through module-mode execution. Run focused RED/GREEN tests and Ruff, then the complete offline gate and direct replay. Capture fresh Mistral offline/replay logs before enabling live flags. Review diffs, whitespace, secrets, fixture contents, and intended file status.

## Authorized live procedure and completion gate

After written-spec approval, implementation-plan approval, and successful offline evidence, execute the authorized live command once. It makes at most five serial primary calls: embed, rerank, rewrite, answer, then Mistral verify. It stops later calls on 401, 403, or 429, marks them `not_attempted`, performs zero retries and zero fallback calls, and exits nonzero for any failed or unattempted role.

Do not rerun after any provider request without new explicit authorization. A preflight failure with proof of zero sends may be corrected without consuming a model retry.

Run independent verification and routine secret/diff checks after the live procedure. Set P0-T04 `in_review` only when all five current primaries pass and independent verification succeeds; committed-proof requirements still prevent `done` without separate commit authorization. Any failed or unattempted primary leaves P0-T04 `blocked` with evidence intact.

Summarize exact outcomes, status/latency/model/usage/finish/reasoning metadata, answer JSON behavior, Mistral verifier JSON behavior, documentation discrepancies, fallback triggers, hashes, secret scans, and limitations. No commit/push and no P0-T05 start without separate authorization.
