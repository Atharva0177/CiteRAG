# P0-T04 Mistral Large 4 Verifier Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` inline, task-by-task. Steps use checkbox (`- [ ]`) syntax. Subagents are forbidden by project instruction.

**Goal:** Replace only the P0 entailment verifier with `mistralai/mistral-large-4-1t-a52b`, preserve original Ultra evidence, pass fresh offline gates, and execute one authorized five-role live procedure with independent verification.

**Architecture:** Keep the existing typed contract catalog, role builders, strict validators, HTTPX sender, serial orchestrator, redaction, and evidence writer. Parameterize evidence paths and historical-proof verification so current Mistral artifacts and immutable Ultra artifacts coexist without weakening current request validation.

**Tech Stack:** Python 3.12, Conda `cv`, HTTPX, PyYAML, pytest, Ruff, Markdown/JSON proof.

## Global Constraints

- Branch `p0-t04-hosted-smoke`; inline execution; no subagents or worktrees.
- Verifier-only substitution. Ultra remains P5 judge; Lightning remains slow/rate-limited verifier fallback.
- Exact verify model: `mistralai/mistral-large-4-1t-a52b`; route `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Verify sends only `model`, `messages`, `max_tokens: 2048`, `reasoning_effort: high`, and `stream: false`.
- Preserve explicit object-root prompt and strict manual JSON validation. Never repair JSON, strip fences, or convert arrays to objects.
- Original `proof/P0/hosted_smoke.md`, `proof/P0/model_responses/`, `t04_offline_check.log`, `t04_replay.log`, and `t04_live_verification.log` are immutable.
- Current outputs use `mistral_` paths. Fresh offline and replay logs are mandatory before live calls.
- Exactly one new live command, at most five serial primary calls, zero retries/fallback calls/reruns. Stop later calls on 401/403/429.
- Never expose `.env` or `NVIDIA_API_KEY`. Live flags remain inline environment variables, never source or proof.
- No commit/push without separate authorization. Do not start P0-T05.

---

### Task 1: Requirements and exact Mistral gateway contract

**Files:**
- Modify: `PRD.md`, `DECISION.md`
- Modify: `apps/api/nim_gateway/contracts.py`, `apps/api/nim_gateway/contracts.yaml`
- Modify: `apps/api/nim_gateway/gateway.py`
- Test: `tests/test_nim_contracts.py`, `tests/test_nim_roles.py`, `tests/test_nim_transport.py`, `tests/test_nim_gateway.py`

**Interfaces:**
- Consumes: existing `load_contracts()`, `build_smoke_requests()`, `HttpxSender.send()`.
- Produces: `EXPECTED_MODELS["verify"] == "mistralai/mistral-large-4-1t-a52b"`; unchanged builder/validator signatures.

- [ ] **Step 1: Write failing contract, request, transport, and fallback tests**

Assert the exact model, version, source URLs, dates, controls, and request. Assert non-verify source dates remain `2026-12-01`. Assert verify body keys exactly equal `{model, messages, max_tokens, reasoning_effort, stream}` and reject bare arrays as before. Add an HTTPX `MockTransport` test for the verify request; no sockets. Rename the fallback test to Mistral and assert reason `Mistral Large 4 timed out or was rate limited; review Lightning with a lower claim batch size`.

```python
assert verify.model == "mistralai/mistral-large-4-1t-a52b"
assert verify.documented_version == "Mistral Large 4 (NVFP4)"
assert verify.source.accessed_on == "2026-12-03"
assert verify.source.overview_updated_at is None
assert verify.source.api_reference_updated_at == "2026-11-30T17:44:10.879Z"
assert dict(verify.request) == {"max_tokens": 2048, "reasoning_effort": "high"}
assert dict(verify.controls) == {
    "reasoning_field": "reasoning_effort",
    "reasoning_values": ["none", "high"],
    "structured_output": "overview_only_no_api_reference_field",
}
assert set(request.body) == {"model", "messages", "max_tokens", "reasoning_effort", "stream"}
```

- [ ] **Step 2: Run focused tests and observe RED**

```bash
conda run -n cv python -m pytest -q tests/test_nim_contracts.py tests/test_nim_roles.py tests/test_nim_transport.py tests/test_nim_gateway.py
```

Expected: failures naming Ultra where Mistral is required. Existing fixture-dependent tests may also report `fixture_mismatch`; Task 2 resolves that separately.

- [ ] **Step 3: Apply minimal contract and fallback changes**

Set `EXPECTED_MODELS["verify"]` to Mistral. Replace only the YAML `verify` block with:

```yaml
  verify:
    model: mistralai/mistral-large-4-1t-a52b
    method: POST
    url: https://integrate.api.nvidia.com/v1/chat/completions
    documented_version: Mistral Large 4 (NVFP4)
    sources:
      overview_url: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b
      api_reference_url: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b/apireference
      accessed_on: "2026-12-03"
      overview_updated_at: null
      api_reference_updated_at: "2026-11-30T17:44:10.879Z"
    request: {max_tokens: 2048, reasoning_effort: high}
    controls:
      reasoning_field: reasoning_effort
      reasoning_values: [none, high]
      structured_output: overview_only_no_api_reference_field
```

Keep `roles.py` unchanged: its existing builder already emits the approved fields and explicit object-root prompt. Change only the verifier fallback reason in `gateway.py` from Ultra to `Mistral Large 4`.

Update PRD model table, FR-VER-3, and §17 to Mistral Large 4. Update DECISION §3, D-F03, D-F08, and D-P0-02 verifier wording. Keep D-P0-02 open and every P5 Ultra judge reference unchanged.

- [ ] **Step 4: Run contract/request/transport tests**

```bash
conda run -n cv python -m pytest -q tests/test_nim_contracts.py tests/test_nim_roles.py tests/test_nim_transport.py
```

Expected: PASS without fixture-dependent gateway tests.

---

### Task 2: Deterministic fixtures and retained remediation regressions

**Files:**
- Modify: `tests/fixtures/nim/verify.json` through generator
- Test: `tests/test_nim_fixtures.py`, `tests/test_nim_gateway.py`

**Interfaces:**
- Consumes: current `build_smoke_requests(load_contracts())`.
- Produces: fixture request and synthetic response model equal to current Mistral contract.

- [ ] **Step 1: Run fixture test and observe RED**

```bash
conda run -n cv python -m pytest -q tests/test_nim_fixtures.py
```

Expected: verify fixture request differs from current Mistral builder.

- [ ] **Step 2: Regenerate fixtures only in module mode**

```bash
conda run -n cv python -m tests.fixtures.nim.generate_fixtures
```

Do not hand-edit response content. Request model and synthetic response model must be Mistral; verdict root remains `{"results":[...]}`.

- [ ] **Step 3: Run fixture and gateway GREEN tests**

```bash
conda run -n cv python -m pytest -q tests/test_nim_fixtures.py tests/test_nim_gateway.py tests/test_nim_roles.py
```

Expected: PASS, including failed-validation model/usage/finish/reasoning preservation, recursive secret redaction, no schema-mismatch fallback, and bare-array rejection.

---

### Task 3: Current evidence paths and generated report narrative

**Files:**
- Modify: `apps/api/smoke_models.py`, `apps/api/nim_gateway/evidence.py`
- Test: `tests/test_smoke_models.py`, `tests/test_nim_evidence.py`

**Interfaces:**
- Consumes: unchanged `write_live_report(...)` and `smoke_models.main(argv)` signatures.
- Produces: current paths `mistral_model_responses/`, `mistral_hosted_smoke.md`, `mistral_offline_check.log`, `mistral_replay.log`; report links derive from artifact parent directory.

- [ ] **Step 1: Write failing path and narrative tests**

Assert exact constants and command log paths:

```python
assert smoke_models.LIVE_OUTPUT == smoke_models.ROOT / "proof/P0/mistral_model_responses"
assert smoke_models.LIVE_REPORT == smoke_models.ROOT / "proof/P0/mistral_hosted_smoke.md"
assert smoke_models.OFFLINE_LOG == smoke_models.ROOT / "proof/P0/mistral_offline_check.log"
assert smoke_models.REPLAY_LOG == smoke_models.ROOT / "proof/P0/mistral_replay.log"
assert "mistral_offline_check.log" in smoke_models.OFFLINE_COMMAND
assert "mistral_replay.log" in smoke_models.REPLAY_COMMAND
```

Use `tmp_path / "mistral_model_responses"` in evidence tests. Assert links and hash inventory contain `mistral_model_responses/<role>.json`, report names Mistral, and narrative states both discrepancies: overview structured-output support versus absent API fields, and schema default `high` versus descriptive omission served as `none`.

- [ ] **Step 2: Run tests and observe RED**

```bash
conda run -n cv python -m pytest -q tests/test_smoke_models.py tests/test_nim_evidence.py
```

Expected: old `model_responses`/Ultra paths and narrative fail new assertions.

- [ ] **Step 3: Implement minimal path and narrative changes**

Point the four CLI constants and two preflight commands to Mistral filenames. Keep live authorization and settings unchanged. In `write_live_report`, derive links from `artifact_paths[role].parent.name` and hash rows from `path.parent.name`; do not add a report-path parameter.

Replace the Ultra narrative with:

```text
Mistral Large 4 overview labels structured output supported, but its API reference declares neither response_format nor json_schema. Verifier JSON was prompted and manually validated without Markdown-fence stripping, array-to-object conversion, or repair. The schema declares reasoning_effort default high while descriptive text says omission is served as none; this procedure explicitly sent high. The documented context window is 262,144 tokens. max_tokens=2048 includes reasoning and final answer tokens and is a smoke-only overall cap, not a dedicated reasoning budget.
```

- [ ] **Step 4: Run GREEN tests and Ruff**

```bash
conda run -n cv python -m pytest -q tests/test_smoke_models.py tests/test_nim_evidence.py
conda run -n cv python -m ruff check apps/api/smoke_models.py apps/api/nim_gateway tests/test_smoke_models.py tests/test_nim_evidence.py
```

Expected: PASS and `All checks passed!`.

---

### Task 4: Independent verifier with original-only Ultra exception

**Files:**
- Modify: `proof/P0/verify_hosted_smoke.py`
- Create: `tests/test_hosted_smoke_verifier.py`

**Interfaces:**
- Produces: `verify(report_path: Path, responses_dir: Path) -> dict[str, Any]` and `main(argv: Sequence[str] | None = None) -> int`.
- CLI: `--report` defaults to original report; `--responses` defaults to original response directory.
- Legacy exception applies only when `responses_dir.resolve() == RESPONSES.resolve()` and role is verify; it restores exact original Ultra model and prompt.

- [ ] **Step 1: Write failing path and historical-integrity tests**

Test original artifacts verify with four passes and verify failed. Copy original artifacts to `tmp_path`; verification must fail there because legacy exception is path-scoped. Build current synthetic five-role proof under `tmp_path/mistral_model_responses` using `FixtureSender`, `write_role_results`, and `write_live_report`; `verify()` must return five passes. Replacing current verify prompt with `ORIGINAL_LIVE_VERIFY_PROMPT` must fail.

```python
original = verify_hosted_smoke.verify(
    verify_hosted_smoke.REPORT, verify_hosted_smoke.RESPONSES
)
assert [original[role]["outcome"] for role in ROLE_NAMES] == [
    "passed", "passed", "passed", "passed", "failed"
]
```

- [ ] **Step 2: Run tests and observe RED**

```bash
conda run -n cv python -m pytest -q tests/test_hosted_smoke_verifier.py
```

Expected: missing `verify()` and current path/hash handling fail.

- [ ] **Step 3: Implement explicit path verification**

Move existing checks into `verify(report_path, responses_dir)`. Parse CLI paths with `argparse`. For original verify only, expected request body uses model `nvidia/nemotron-3-ultra-550b-a55b` and exact `ORIGINAL_LIVE_VERIFY_PROMPT`; expected `requested_model` uses that same historical ID. All other roles and all current Mistral artifacts use current builders exactly.

Build hash regex with `re.escape(responses_dir.name)` so both directory names verify. Preserve outcome, attempt, validator, header, link, hash, whitespace, bearer, and configured-secret checks. Return results and print the existing summary. `main()` returns zero on success; assertions remain nonzero on invalid proof.

- [ ] **Step 4: Run GREEN tests and original verification**

```bash
conda run -n cv python -m pytest -q tests/test_hosted_smoke_verifier.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
```

Expected: tests PASS; original proof prints four passes and verify `failed`, with original hashes intact.

---

### Task 5: Fresh offline preflight and immutability gate

**Files:**
- Create: `proof/P0/mistral_offline_check.log`, `proof/P0/mistral_replay.log`
- Local ignored file: `storage/p0_t04_original_hashes_before.txt`

- [ ] **Step 1: Hash immutable original proof locally**

```bash
sha256sum proof/P0/hosted_smoke.md proof/P0/model_responses/*.json proof/P0/t04_offline_check.log proof/P0/t04_replay.log proof/P0/t04_live_verification.log > storage/p0_t04_original_hashes_before.txt
```

- [ ] **Step 2: Run complete offline gate with fresh log**

```bash
set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/mistral_offline_check.log
```

Expected: all tests pass, Ruff passes, diff/secret/whitespace checks pass, and final marker `Offline checks passed; no hosted model procedure was invoked.`

- [ ] **Step 3: Run direct offline replay with fresh log**

```bash
set -o pipefail; conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/mistral_replay.log
```

Expected: five roles passed and `Offline replay passed; five roles; zero hosted calls.`

- [ ] **Step 4: Verify original hashes and inspect intended diff**

```bash
sha256sum -c storage/p0_t04_original_hashes_before.txt
git diff --check
git status --short
```

Expected: every original hash `OK`; no original proof modifications; no credential or unrelated file changes. Any failed preflight stops before live calls.

---

### Task 6: One authorized live procedure, verification, and honest status

**Files:**
- Create: `proof/P0/mistral_model_responses/{embed,rerank,rewrite,answer,verify}.json`
- Create: `proof/P0/mistral_hosted_smoke.md`, `proof/P0/mistral_live_verification.log`
- Modify: `TASKS.md`, `DECISION.md`

**Interfaces:**
- Consumes: successful Task 5 logs and ignored `storage/p0-t04-live.yaml` plus `.env` credential.
- Produces: one current evidence set and independent verification of both evidence sets.

- [ ] **Step 1: Execute the authorized live command once**

Do not run until implementation-plan approval and Task 5 success. This is the only live invocation; do not rerun regardless of outcome.

```bash
set -a; source .env; set +a; CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml
```

Expected procedure: embed, rerank, rewrite, answer, Mistral verify serially; no retries/fallbacks; stop on 401/403/429. Exit zero only if all five pass. Nonzero preserves evidence and forbids rerun.

- [ ] **Step 2: Independently verify current and original evidence**

```bash
set -o pipefail; { conda run -n cv python -m proof.P0.verify_hosted_smoke --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses; conda run -n cv python -m proof.P0.verify_hosted_smoke --report proof/P0/hosted_smoke.md --responses proof/P0/model_responses; } 2>&1 | tee proof/P0/mistral_live_verification.log
sha256sum -c storage/p0_t04_original_hashes_before.txt
```

Expected: current explicit outcomes verified, original four passes/one failure preserved, hashes/links/headers/secret scans pass, original hashes `OK`.

- [ ] **Step 3: Run final routine checks and inspect evidence**

```bash
conda run -n cv python scripts/check.py
git diff --check
git status --short
```

Read current report and verify artifact. Record exact HTTP/latency/model/usage/finish/reasoning, answer and verifier JSON behavior, warnings, fallback triggers, and hashes. Do not infer production quality, terms, capacity, or D-P0-02 resolution.

- [ ] **Step 4: Update task and decision records from observed outcome**

If all five current primaries pass and independent verification succeeds, set P0-T04 `in_review`, check live steps, and link current Mistral plus original Ultra proof. Otherwise keep `blocked`, leave incomplete steps unchecked, and record exact current failure/not-attempted outcomes. Never mark `done` before committed proof.

Add dated 2026-12-03 decision history for the Atharva-approved verifier-only substitution and observed proof. State Ultra remains P5 judge, Lightning fallback unchanged, D-P0-02 remains open pending its full gate, and no P5 evaluation or terms resolution is claimed.

- [ ] **Step 5: Stop at P0-T04 summary**

No commit, push, PR, fallback run, retry, or P0-T05. Report authorization boundaries and any limitations explicitly.
