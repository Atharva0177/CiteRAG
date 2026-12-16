# P0-T05 Setup and Transport Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 1–2 of the final plan. Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the authorized P0-T05 branch and byte-safe proof contract, then generalize live-reason enforcement without weakening P0-T04 transport behavior.

**Architecture:** Keep existing `Settings`, `assert_hosted_call_allowed`, request-contract checks, HTTPX safety, and response filtering unchanged. Add one keyword-only expected-reason policy around the existing authorization function; P0-T04 remains the default and P0-T05 supplies its reason explicitly in the later CLI task.

**Tech Stack:** Python 3.13, Conda `cv`, pytest, HTTPX `MockTransport`, Git attributes, existing NIM gateway and independent P0-T04 verifier.

## Global Constraints

- Requirements remain governed by `PRD.md`, approved P0-T05 spec, `TASKS.md`, and `DECISION.md`.
- Execute inline without subagents or worktrees; use Conda environment `cv`.
- Start only after final-plan approval, from commit `119812e43ee0b33903e9d37d3dc28180cbdec957`.
- Change only P0-T05 status to `in_progress`; leave its acceptance boxes unchecked until final evidence passes.
- No hosted calls, commits, pushes, PRs, or P0-T06 work without separate task-specific authorization.
- Preserve original Ultra and current Mistral P0-T04 proof byte-for-byte.
- Routine tests remain network-free through the existing autouse socket blocker.
- Never add credentials to source, YAML, command arguments, logs, or proof.
- Do not modify production chunking, retrieval, migrations, dependencies, or P0-T04 evidence writers.
- Coverage: SC-02, SC-16, SC-39, SC-43, SC-45, and SC-46; global scope also supports SC-01 and SC-04.

---

### Task 1: Establish branch, task state, ignored live settings, and proof-byte rules

**Files:**
- Modify: `TASKS.md:88-102`
- Modify: `.gitattributes:1-6`
- Verify only: `.gitignore:5-7`, `proof/P0/verify_hosted_smoke.py`

**Interfaces:**
- Consumes: approved final plan; existing P0-T04 verifier `verify(report_path: Path, responses_dir: Path)`.
- Produces: branch `p0-t05-embed-rerank`, P0-T05 `in_progress`, and byte-preserving attributes required before any live artifact exists.

- [ ] **Step 1: Verify exact base and absence of tracked changes**

Run:

```bash
git rev-parse HEAD
git branch --show-current
git status --short
git diff --exit-code
git diff --cached --exit-code
```

Expected: HEAD is exactly `119812e43ee0b33903e9d37d3dc28180cbdec957`; current branch is `p0-t04-hosted-smoke`; both diffs exit 0. Untracked approved planning/spec documents may remain. Any tracked modification, different HEAD, or existing `p0-t05-embed-rerank` branch stops setup for inspection; do not reset or delete anything.

- [ ] **Step 2: Create task branch**

Run:

```bash
git switch -c p0-t05-embed-rerank 119812e43ee0b33903e9d37d3dc28180cbdec957
git branch --show-current
```

Expected: `p0-t05-embed-rerank`. Work remains directly in `E:\RAG`; no nested `citerag/` directory or worktree is created.

- [ ] **Step 3: Run failing proof-attribute check**

Run:

```bash
git check-attr text whitespace -- \
  proof/P0/model_limits.md \
  proof/P0/multilingual_probe.md \
  proof/P0/multilingual_samples.jsonl \
  proof/P0/tokenizer_preflight.json \
  proof/P0/embed_rerank_responses/01-embed-batch-01.json
```

Expected before edit: each new path reports `text: unspecified` and `whitespace: unspecified`. This is the RED state for cross-platform byte preservation.

- [ ] **Step 4: Mark only P0-T05 active and add scoped attributes**

Apply this exact single-line replacement in `TASKS.md`:

```diff
-- **Status:** `not_started` | **Owner:** Atharva
+- **Status:** `in_progress` | **Owner:** Atharva
```

The replacement must be scoped to the P0-T05 block at lines 88–102, not applied globally. Do not check its four step boxes or alter Verify/Acceptance/Proof text.

Append these exact lines to `.gitattributes`, retaining all existing lines unchanged:

```gitattributes
proof/P0/model_limits.md -text whitespace=cr-at-eol
proof/P0/multilingual_probe.md -text whitespace=cr-at-eol
proof/P0/multilingual_samples.jsonl -text whitespace=cr-at-eol
proof/P0/tokenizer_preflight.json -text whitespace=cr-at-eol
proof/P0/embed_rerank_responses/*.json -text whitespace=cr-at-eol
```

Existing `proof/P0/*.log -text whitespace=cr-at-eol,-blank-at-eof` already covers all three planned P0-T05 logs. Do not add broader `*.json`, `*.md`, or repository-wide `-text` rules.

- [ ] **Step 5: Verify attributes, ignored settings, and task scope**

Run:

```bash
git check-attr text whitespace -- \
  proof/P0/model_limits.md \
  proof/P0/multilingual_probe.md \
  proof/P0/multilingual_samples.jsonl \
  proof/P0/tokenizer_preflight.json \
  proof/P0/embed_rerank_responses/01-embed-batch-01.json \
  proof/P0/t05_offline_check.log
git check-ignore -v storage/p0-t05-live.yaml storage/p0-t05-replay/probe.json
git diff --check
git diff -- TASKS.md .gitattributes
```

Expected: the five new proof patterns report `text: unset` and `whitespace: cr-at-eol`; the log reports `text: unset` and `whitespace: cr-at-eol,-blank-at-eof`. Both `storage/` paths are ignored by `.gitignore`. Diff shows only P0-T05 status and five appended attribute rules; no P0-T05 acceptance box is checked.

- [ ] **Step 6: Verify both immutable P0-T04 evidence sets**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md \
  --responses proof/P0/mistral_model_responses
```

Expected original Ultra result: `Verified 5 role outcomes; attempted primary calls: 5; retries/fallback calls: 0`, with four `passed` roles and Ultra `verify: failed`. Expected Mistral result: five `passed` roles. Both print `Request shapes, response validators, allowlisted headers, links, hashes, and secret scans passed` and exit 0. These are offline artifact checks, not hosted calls.

- [ ] **Step 7: Review setup diff without committing**

Run:

```bash
git status --short
git diff --stat
```

Expected tracked changes only in `TASKS.md` and `.gitattributes`; approved planning/spec documents may remain untracked. No commit is created. Continue to Task 2 only if both P0-T04 verifiers passed.

---

### Task 2: Generalize live-reason enforcement with P0-T04-compatible defaults

**Files:**
- Modify: `apps/api/nim_gateway/transport.py:62-65,83-96`
- Test: `tests/test_nim_transport.py:13-18,20-34`

**Interfaces:**
- Consumes: `Settings`, `HostedCallError`, `assert_hosted_call_allowed(settings)`, `RequestSpec`, and existing `HttpxSender` behavior.
- Produces:

```python
def assert_live_reason(settings: Settings, *, expected_reason: str = LIVE_REASON) -> None: ...
def assert_p0_t04_live_allowed(settings: Settings) -> None: ...

class HttpxSender:
    def __init__(
        self,
        settings: Settings,
        *,
        expected_reason: str = LIVE_REASON,
        transport: httpx.BaseTransport | None = None,
    ) -> None: ...
```

`HttpxSender.send(request: RequestSpec) -> TransportResponse` retains its signature and all existing request/response safety checks.

- [ ] **Step 1: Add failing expected-reason authorization tests**

Extend the transport import list with `assert_live_reason` and `assert_p0_t04_live_allowed`:

```python
from apps.api.nim_gateway.transport import (
    LIVE_REASON,
    FixtureSender,
    HttpxSender,
    TransportFailure,
    assert_live_reason,
    assert_p0_t04_live_allowed,
)
```

Add this constant beside `SECRET`:

```python
P0_T05_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
```

Add these complete tests after `embed_request()` and before `success_handler()`:

```python
def test_expected_reason_gate_preserves_default_and_accepts_explicit_procedure():
    assert_p0_t04_live_allowed(settings())
    assert_live_reason(settings())

    p0_t05 = settings(live_call_reason=P0_T05_REASON)
    assert_live_reason(p0_t05, expected_reason=P0_T05_REASON)

    with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        assert_p0_t04_live_allowed(p0_t05)
    with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        assert_live_reason(settings(), expected_reason=P0_T05_REASON)


def test_sender_uses_explicit_reason_and_denies_mismatch_before_handler():
    calls = []

    def handler(request):
        calls.append(request)
        return success_handler(request)

    with HttpxSender(
        settings(live_call_reason=P0_T05_REASON),
        expected_reason=P0_T05_REASON,
        transport=httpx.MockTransport(handler),
    ) as sender:
        assert sender.send(embed_request()).status_code == 200
    assert len(calls) == 1

    with HttpxSender(
        settings(),
        expected_reason=P0_T05_REASON,
        transport=httpx.MockTransport(handler),
    ) as sender:
        with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
            sender.send(embed_request())

    with HttpxSender(
        settings(live_call_reason=P0_T05_REASON),
        transport=httpx.MockTransport(handler),
    ) as sender:
        with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
            sender.send(embed_request())
    assert len(calls) == 1
```

The second case rejects P0-T04 settings for an expected P0-T05 reason. The third proves the default sender still requires P0-T04. The single successful call uses the existing embed request and `MockTransport`; no socket is opened.

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_nim_transport.py::test_expected_reason_gate_preserves_default_and_accepts_explicit_procedure \
  tests/test_nim_transport.py::test_sender_uses_explicit_reason_and_denies_mismatch_before_handler
```

Expected: collection fails with `ImportError` because `assert_live_reason` and `assert_p0_t04_live_allowed` cannot be imported. Do not implement capability builders or the P0-T05 CLI to resolve this transport-focused failure.

- [ ] **Step 3: Implement generic reason assertion and compatibility wrapper**

Replace only the current `assert_p0_t04_live_allowed` function with:

```python
def assert_live_reason(settings: Settings, *, expected_reason: str = LIVE_REASON) -> None:
    assert_hosted_call_allowed(settings)
    if settings.live_call_reason != expected_reason:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {expected_reason!r}")


def assert_p0_t04_live_allowed(settings: Settings) -> None:
    assert_live_reason(settings)
```

Keep `LIVE_REASON = "P0-T04 provider availability and contract validation"` unchanged. The later `capabilities.py` task owns the distinct P0-T05 `LIVE_REASON`; transport remains generic and does not import capabilities.

- [ ] **Step 4: Thread expected reason through `HttpxSender`**

Replace the constructor and first line of `send` with:

```python
class HttpxSender:
    def __init__(
        self,
        settings: Settings,
        *,
        expected_reason: str = LIVE_REASON,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._expected_reason = expected_reason
        self._secrets = (settings.nim_api_key,) if settings.nim_api_key else ()
        self._timeout = httpx.Timeout(180.0, connect=10.0, write=30.0, pool=10.0)
        self._client = httpx.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=self._timeout,
            transport=transport,
        )

    def send(self, request: RequestSpec) -> TransportResponse:
        assert_live_reason(self._settings, expected_reason=self._expected_reason)
```

Retain the remainder of `send` unchanged, including approved role/model/route checks, finite JSON serialization, internally built authorization header, disabled redirects/environment trust, timeouts, strict JSON parsing, recursive redaction, and allowlisted response headers.

- [ ] **Step 5: Run focused tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_nim_transport.py::test_expected_reason_gate_preserves_default_and_accepts_explicit_procedure \
  tests/test_nim_transport.py::test_sender_uses_explicit_reason_and_denies_mismatch_before_handler \
  tests/test_nim_transport.py::test_live_sender_builds_auth_internally_and_filters_response_headers \
  tests/test_nim_transport.py::test_authorization_denial_happens_before_mock_handler \
  tests/test_nim_transport.py::test_redirects_timeouts_and_environment_proxy_are_disabled
```

Expected: all selected tests pass with zero failures. The two pre-existing authorization/security tests prove default behavior remains intact.

- [ ] **Step 6: Run all P0-T04 gateway regressions**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_nim_contracts.py \
  tests/test_nim_roles.py \
  tests/test_nim_transport.py \
  tests/test_nim_gateway.py \
  tests/test_nim_fixtures.py \
  tests/test_nim_evidence.py \
  tests/test_smoke_models.py \
  tests/test_hosted_smoke_verifier.py
conda run -n cv python -m ruff check apps/api/nim_gateway/transport.py tests/test_nim_transport.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. No hosted call is made.

- [ ] **Step 7: Reverify immutable proof and inspect final task diff**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md \
  --responses proof/P0/mistral_model_responses
git diff --check
git diff -- apps/api/nim_gateway/transport.py tests/test_nim_transport.py TASKS.md .gitattributes
git status --short
```

Expected: both independent verifiers exit 0 with the outcomes specified in Task 1. Diff contains only the planned reason-policy extension, two tests/imports/constant, P0-T05 status, and five attribute lines. No P0-T04 proof file changes. Leave work uncommitted pending separate user authorization.

## Fragment verification checklist

- Base/branch/status/ignored-storage instructions satisfy SC-45 and SC-46.
- Scoped byte rules precede live generation and preserve both P0-T04 evidence sets, satisfying SC-02 and SC-43.
- Exact expected-reason interfaces match the locked file map and satisfy SC-16.
- Existing authorization, HTTPX, request-contract, redaction, and header-filtering tests retain SC-39 protections.
- No implementation, live procedure, commit, push, PR, dependency change, or later-task scope is authorized by this fragment.
