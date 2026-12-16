# P0-T05 Embed/Rerank Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Execute this approved plan inline with `superpowers:executing-plans`, task by task. Do not use subagents or worktrees. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure hosted embedding/rerank contracts and bounded English/Hindi/Marathi dense-to-rerank quality, then supply independently verified evidence to D-P0-03, D-P0-04, and D-P0-05 without resolving them.

**Architecture:** Extend existing gateway validators and transport compatibly, add focused capability/tokenizer/evidence modules, and drive one serial probe executor through deterministic offline fixtures and a separately authorized live procedure. Compute multilingual rankings and metrics with pure standard-library functions; independently recompute live evidence from raw sanitized artifacts rather than trusting generated summaries.

**Tech Stack:** Python 3.13, Conda `cv`, pytest, Ruff, HTTPX, Transformers 5.22.1, tokenizers 0.23.3, huggingface_hub 2.3.0, JSON/JSONL, Markdown, Git attributes, existing NIM gateway contracts and P0-T04 verifiers.

**Plan status:** Awaiting final-plan approval. This document authorizes planning handoff only; it does not assert that implementation or measurements exist.

**Requirements authority:** `PRD.md`; task acceptance in `TASKS.md` P0-T05; decision ownership in `DECISION.md`.

**Approved design:** `docs/superpowers/specs/2026-12-06-p0-t05-embed-rerank-design.md`.

## Global Constraints

- Execute inline in `E:\RAG` without subagents, worktrees, or nested `citerag/`; use Conda environment `cv` and TDD RED → GREEN → REFACTOR.
- Start only after explicit final-plan approval. Create branch `p0-t05-embed-rerank` from `119812e43ee0b33903e9d37d3dc28180cbdec957` and change only P0-T05 to `in_progress`.
- Complete and verify P0-T05 before starting P0-T06. Do not modify `PRD.md`, production chunking, hybrid retrieval, migrations, dependency lockfiles, abstention configuration, or P0-T06 files.
- No P0-T05 hosted call, commit, push, or PR is authorized by this plan. Each requires separate explicit task-specific authorization. Live execution additionally requires completed offline gates and fixture/tokenizer review.
- Preserve original Ultra and current Mistral P0-T04 evidence byte-for-byte; run both independent P0-T04 verifiers before and after any authorized live procedure.
- Use at most 31 serial hosted attempts, one per stable budget slot, with zero retries, fallback calls, or reruns. Anticipated rejection still consumes its slot and contiguous attempt sequence.
- User rate-limit instruction remains verbatim: “keep the requests below 40rpm, so it does not trigger rate limit”. Enforce `MIN_LIVE_START_INTERVAL_SECONDS = 1.6`, hence at most 37.5 send starts/minute; offline replay never sleeps.
- Stop all later calls on HTTP 401/403/429. Anticipated HTTP 400/413/422 is permitted only at budget slots `{4, 5, 6, 8, 11}`. Only upper-batch rejection may skip later ladder slots; slot 11 remains attempted after valid slot 10.
- A successful 10,241-token `NONE` response is terminal `outcome="failed"`, `error.kind="contract_contradiction"`, with raw-response validation retained. Every incomplete `run_procedure` path calls `executor.stop()` to deny later direct transport.
- Preserve `validate_embed_response(body, expected_count=1)` and `validate_rerank_response(body, expected_count=2)` defaults. Never repair JSON, accept non-finite values, silently coerce arrays, or infer index mapping.
- Require native 4096-dimensional vectors for every successful live embedding. `expected_dimension=None` is restricted to tiny synthetic replay vectors.
- Use only pinned public tokenizer assets from `nvidia/Nemotron-3.5-Embed-8B-BF16` at `bb53a521a740a113625b1d24794af5aefd2dfea7`; remote code disabled, local-only loading, exact allowlist, no model weights, and no NVIDIA credential for public downloads.
- Enforce `hosted_total = sum(local_templated) + delta * input_count`; any missing/inconsistent/nonintegral count stops dependent work. Build boundaries from verified repeatable tokens, never character length.
- Freeze 18 synthetic passages and 12 synthetic queries across English/Hindi/Marathi. Dense ranking uses the complete mixed corpus, cosine similarity, stable-ID exact-tie breaking, and top-six selection without gold injection. Fixture results are never live evidence.
- Redirects remain disabled and `trust_env=False`; persist only allowlisted response headers. Use synthetic inputs, recursively redact configured secrets, and never print or commit credentials.
- Add scoped proof-byte `.gitattributes` rules before live generation. Offline replay writes only ignored temporary output and cannot overwrite live proof.
- Partial evidence is diagnostic only. Default independent verification requires complete evidence; `--allow-incomplete` prints `complete=false` and cannot satisfy closure.
- P0-T08 retains final store/configuration choices. D-P0-01 and D-P0-02 remain open; D-P0-03/04/05 receive dated evidence/history but remain open. Preliminary quality results do not calibrate abstention or replace P5 evaluation.
- Leave work uncommitted until separate authorization. Any authorized commit message ends with `Co-Authored-By: Claude Code <noreply@anthropic.com>`; any authorized PR description ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

---

# P0-T05 File Map and Interface Contract

**Purpose:** Lock implementation boundaries and types before writing detailed TDD tasks. This document specifies planned interfaces; it does not assert that implementation exists.

**Companion:** `docs/superpowers/plans/2026-12-11-p0-t05-spec-coverage.md`, rows SC-01 through SC-48.

## 1. File ownership

| Path | Action | Single responsibility |
| --- | --- | --- |
| `apps/api/nim_gateway/roles.py` | Modify | Add expected-count support to existing embed/rerank validators while retaining P0-T04 defaults. |
| `apps/api/nim_gateway/transport.py` | Modify | Accept an explicit expected live reason, defaulting to the unchanged P0-T04 reason. No other transport behavior changes. |
| `apps/api/nim_gateway/capabilities.py` | Create | Build capability requests, measure strict responses, count/calibrate tokens, construct exact boundaries, and summarize raw artifacts. |
| `apps/api/nim_gateway/capability_evidence.py` | Create | Persist sanitized probe artifacts, JSONL records, tokenizer metadata, reports, and hashes without importing the probe CLI. |
| `apps/api/probe_model_capabilities.py` | Create | Execute serial budgeted probes, replay fixtures, orchestrate quality measurement, and expose offline-default/live-gated CLI. |
| `packages/eval/p0_multilingual.py` | Create | Load frozen labeled data and compute pure standard-library ranking/outcome/metric functions. |
| `tests/fixtures/nim/embed_rerank/corpus.jsonl` | Create | Eighteen frozen synthetic passages with stable IDs/language/text. |
| `tests/fixtures/nim/embed_rerank/queries.jsonl` | Create | Twelve frozen synthetic questions with exactly one gold passage each. |
| `tests/fixtures/nim/embed_rerank/manifest.json` | Create | Synthetic fixture declaration, 31 stable probe IDs, file hashes, corpus/query hashes, fixture tokenizer contract. |
| `tests/fixtures/nim/embed_rerank/generate_fixtures.py` | Create | Deterministically generate all 31 request/response fixtures; never run from routine tests. |
| `tests/fixtures/nim/embed_rerank/responses/*.json` | Create | Thirty-one generated synthetic request/response fixtures. |
| `tests/test_p0_t05_capabilities.py` | Create | Builder, validator, measurement, ordering, local rejection, and artifact-summary tests. |
| `tests/test_p0_t05_tokenizer.py` | Create | Offline tokenizer-double calibration and exact boundary-construction tests. |
| `tests/test_p0_t05_multilingual.py` | Create | Corpus invariants, cosine/ranking, gold-free selection, outcomes, and hand-calculated metric tests. |
| `tests/test_p0_t05_fixtures.py` | Create | Manifest/hash/schema checks, exact replay requests, and request-drift rejection. |
| `tests/test_p0_t05_probe.py` | Create | Budget, pacing, stop policy, dependencies, quality orchestration, and deterministic replay tests. |
| `tests/test_p0_t05_evidence.py` | Create | Recursive redaction, schema, hashes, links, partial evidence, and byte-preservation tests. |
| `tests/test_p0_t05_verifier.py` | Create | Independent-verifier acceptance and tamper-rejection tests against temporary synthetic proof. |
| `proof/P0/verify_p0_t05.py` | Create | Independently verify live artifact schemas, request order, hashes, links, budget, and configured-secret absence. |
| `.gitattributes` | Modify | Add scoped byte-preservation rules for new P0-T05 proof before live generation. |
| `TASKS.md` | Modify after plan approval | Change only P0-T05 to `in_progress` at implementation start; check steps/mark `done` only after final evidence passes. |
| `DECISION.md` | Modify during closure only | Append P0-T05 evidence/history to D-P0-03/04/05 while leaving all three open. |
| `docs/superpowers/plans/2026-12-11-p0-t05-embed-rerank.md` | Create at planning completion | Detailed executable TDD plan incorporating this file map and the coverage matrix. |

No changes are planned for `PRD.md`, P0-T04 proof, production chunking, vector stores, migrations, hybrid retrieval, abstention configuration, P0-T06 files, or dependency lockfiles.

## 2. Dependency direction

```text
contracts.py / roles.py / transport.py
                  │
                  ▼
           capabilities.py ◀──── capability_evidence.py
                  │                    │
                  ▼                    │
packages/eval/p0_multilingual.py       │
                  │                    │
                  └────────┬───────────┘
                           ▼
             probe_model_capabilities.py
                           │
                           ▼
             live proof / replay temporary output
                           │
                           ▼
              proof/P0/verify_p0_t05.py
```

`capability_evidence.py` must not import `probe_model_capabilities.py`. The probe passes `ProbeResult.to_dict()` mappings to evidence functions. The independent verifier must not import probe executors or report writers.

## 3. Existing-module extensions

```python
# apps/api/nim_gateway/roles.py

def validate_embed_response(
    body: Mapping[str, Any], *, expected_count: int = 1
) -> ValidatedResponse:
    """Return data={'indices': response_order_indices, 'dimensions': consistent_dimension}."""


def validate_rerank_response(
    body: Mapping[str, Any], *, expected_count: int = 2
) -> ValidatedResponse:
    """Return data={'rankings': response_order_rankings, 'tied_index_pairs': adjacent_equal_index_pairs}."""
```

The embed data shape remains exactly the P0-T04 shape for the default one-vector call. Rerank only adds `tied_index_pairs`; its existing `rankings` entries remain `{'index': int, 'logit': float | int}` in response order.

```python
# apps/api/nim_gateway/transport.py

def assert_live_reason(settings: Settings, *, expected_reason: str = LIVE_REASON) -> None:
    """Call assert_hosted_call_allowed, then require settings.live_call_reason == expected_reason."""


def assert_p0_t04_live_allowed(settings: Settings) -> None:
    """Compatibility wrapper calling assert_live_reason with the P0-T04 default."""


class HttpxSender:
    def __init__(
        self,
        settings: Settings,
        *,
        expected_reason: str = LIVE_REASON,
        transport: httpx.BaseTransport | None = None,
    ) -> None: ...
```

`HttpxSender.send` retains its existing signature and calls `assert_live_reason(self._settings, expected_reason=self._expected_reason)`. Existing callers require no changes.

## 4. Capability interfaces

```python
# apps/api/nim_gateway/capabilities.py

NATIVE_EMBED_DIMENSION = 4096
HOSTED_INPUT_LIMIT = 10240
MAX_HOSTED_CALLS = 31
MIN_LIVE_START_INTERVAL_SECONDS = 1.6
LIVE_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
PINNED_TOKENIZER_REPOSITORY = "nvidia/Nemotron-3.5-Embed-8B-BF16"
PINNED_TOKENIZER_REVISION = "bb53a521a740a113625b1d24794af5aefd2dfea7"


@dataclass(frozen=True)
class EmbeddingMeasurement:
    vectors_by_input: tuple[tuple[float, ...], ...]
    response_indices: tuple[int, ...]
    dimensions: int
    in_input_order: bool
    usage: dict[str, Any] | None
    observed_model: str | None


class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...


def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...


def build_rerank_candidates_request(
    contract: ModelContract,
    query: str,
    passages: Sequence[str],
    *,
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...


def measure_embed_response(
    body: Mapping[str, Any],
    *,
    expected_count: int,
    expected_dimension: int | None = None,
) -> EmbeddingMeasurement: ...


def measure_rerank_response(
    body: Mapping[str, Any], *, expected_count: int
) -> ValidatedResponse: ...


def measurement_validation_data(
    measurement: EmbeddingMeasurement | ValidatedResponse,
) -> dict[str, Any]: ...


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer:
    """Lazy-import Transformers; load local files only with trust_remote_code=False."""


def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int:
    """Enforce hosted_total = sum(local_templated) + delta * input_count."""


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str: ...


def summarize_capability_artifacts(
    artifacts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]: ...
```

Builders reject malformed local input before constructing a request. `expected_dimension=None` is permitted only for tiny synthetic replay; every live call passes `4096`. Boundary construction uses `repeat_unit()`, never character length.

Capability summaries contain `batch_outcomes`, `largest_successful_batch`, `token_boundaries`, `rerank_capacity`, `observed_logit_min`, `observed_logit_max`, `attempted_calls`, and `complete`; absent observations are `None`, not invented values.

## 5. Multilingual interfaces and schemas

```python
# packages/eval/p0_multilingual.py

Language = Literal["en", "hi", "mr"]


@dataclass(frozen=True)
class Passage:
    passage_id: str
    language: Language
    text: str


@dataclass(frozen=True)
class Query:
    query_id: str
    language: Language
    text: str
    gold_passage_id: str


@dataclass(frozen=True)
class DenseCandidate:
    passage_id: str
    score: float
    rank: int


def load_corpus(path: Path) -> tuple[Passage, ...]: ...
def load_queries(path: Path) -> tuple[Query, ...]: ...
def cosine(left: Sequence[float], right: Sequence[float]) -> float: ...


def rank_passages(
    query_vector: Sequence[float],
    passages: Sequence[Passage],
    passage_vectors: Mapping[str, Sequence[float]],
) -> list[DenseCandidate]:
    """Sort by (-score, passage_id) over the complete mixed corpus and assign one-based ranks."""


def select_dense_candidates(
    ranking: Sequence[DenseCandidate], *, limit: int = 6
) -> list[DenseCandidate]:
    """Slice an existing ranking; this API has no query/gold input."""


def build_query_outcome(
    query: Query,
    full_ranking: Sequence[DenseCandidate],
    rerankings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]: ...


def summarize_language(
    outcomes: Sequence[Mapping[str, Any]], language: Language
) -> dict[str, Any]: ...


def summarize_all_languages(
    outcomes: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]: ...
```

Each per-query outcome has exactly these fields:

```json
{
  "query_id": "string",
  "language": "en | hi | mr",
  "text": "string",
  "gold_passage_id": "string",
  "dense_gold_rank": "one-based top-six rank or null",
  "dense_full_gold_rank": "one-based full-corpus rank",
  "dense_top_six": [
    {"rank": 1, "passage_id": "string", "score": 0.0}
  ],
  "gold_candidate_present": true,
  "reranked": [
    {"rank": 1, "passage_id": "string", "original_candidate_index": 0, "logit": 0.0}
  ],
  "rerank_gold_rank": "one-based rank or null",
  "outcome": "correct | incorrect | gold_not_retrieved"
}
```

Each language summary has exactly `n`, `dense_recall_at_1`, `dense_recall_at_3`, `dense_recall_at_6`, `dense_mrr`, `gold_candidate_coverage`, `conditional_rerank_n`, `conditional_rerank_top1_accuracy`, `conditional_rerank_mrr`, `end_to_end_recall_at_1`, and `end_to_end_mrr`. Conditional metrics are `null` when `conditional_rerank_n=0`; all other means use `n=4` per language.

## 6. Probe executor interfaces

```python
# apps/api/probe_model_capabilities.py

ProbeOutcome = Literal["passed", "anticipated_rejection", "failed"]


@dataclass(frozen=True)
class ProbeResult:
    probe_id: str
    budget_slot: int
    sequence: int
    request: RequestSpec
    started_at: str
    latency_ms: float
    status_code: int | None
    response_headers: dict[str, str]
    response_body: Any
    outcome: ProbeOutcome
    validation: dict[str, Any]
    error: dict[str, Any] | None
    stop_after: bool
    measurement: EmbeddingMeasurement | ValidatedResponse | None

    def to_dict(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ContractState:
    hosted_delta: int
    largest_successful_batch: int
    batch_four_passed: bool
    rerank_30_passed: bool


@dataclass(frozen=True)
class QualityState:
    passage_vectors: dict[str, tuple[float, ...]]
    outcomes: list[dict[str, Any]]
    language_summaries: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class ProcedureOutcome:
    results: list[ProbeResult]
    contract: ContractState | None
    quality: QualityState | None
    complete: bool
    error: str | None


class ProcedureStopped(RuntimeError):
    result: ProbeResult


class ProbeExecutor:
    def __init__(
        self,
        sender: Sender,
        *,
        live: bool,
        secrets: tuple[str, ...] = (),
        on_result: Callable[[ProbeResult], None] | None = None,
        monotonic_clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None: ...

    @property
    def results(self) -> tuple[ProbeResult, ...]: ...

    def stop(self) -> None:
        """Deny later transport after any incomplete procedure outcome."""

    def call(
        self,
        probe_id: str,
        budget_slot: int,
        request: RequestSpec,
        *,
        kind: Literal["embed", "rerank"],
        expected_count: int,
        expected_dimension: int | None = None,
        anticipated_statuses: frozenset[int] = frozenset(),
        stop_on_success: bool = False,
    ) -> ProbeResult: ...


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None: ...
    def send(self, request: RequestSpec) -> TransportResponse: ...


def run_contract_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    *,
    expected_dimension: int | None,
) -> ContractState: ...


def run_quality_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    hosted_delta: int,
    expected_dimension: int | None,
) -> QualityState: ...


def run_procedure(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    expected_dimension: int | None,
) -> ProcedureOutcome: ...
```

`ProbeExecutor.call` checks the 31-call budget before transport, assigns contiguous `sequence` only to attempts, retains stable `budget_slot` across optional skips, invokes `on_result` after every attempt, and never retries. Live send starts are at least 1.6 seconds apart; offline replay performs no sleeping.

`run_quality_phase` receives `hosted_delta` only after contract success. It embeds all passages and queries before dense ranking, selects six without labels, and reranks every query once. `run_procedure` converts failures into partial `ProcedureOutcome(complete=False)`, preserves attempted artifacts, and calls `executor.stop()` on every incomplete path. Anticipated HTTP statuses are accepted only for budget slots `{4, 5, 6, 8, 11}`; slot 11 remains an attempted result when rejected.

## 7. Evidence interfaces

```python
# apps/api/nim_gateway/capability_evidence.py

def write_probe_result(
    value: Mapping[str, Any], output_dir: Path, *, secrets: tuple[str, ...] = ()
) -> Path: ...


def write_jsonl(
    records: Sequence[Mapping[str, Any]], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path: ...


def write_tokenizer_metadata(
    metadata: Mapping[str, Any], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path: ...


def write_model_limits_report(
    artifacts: Sequence[Mapping[str, Any]],
    artifact_paths: Mapping[str, Path],
    tokenizer_metadata: Mapping[str, Any],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path: ...


def write_multilingual_report(
    outcomes: Sequence[Mapping[str, Any]],
    summaries: Mapping[str, Mapping[str, Any]],
    fixture_manifest: Mapping[str, Any],
    artifact_paths: Mapping[str, Path],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path: ...
```

Every writer serializes UTF-8 with `allow_nan=False`, recursively redacts configured secrets, reloads the resulting bytes, and rejects any configured secret before returning. Markdown reports include exact-byte SHA-256 inventories and explicit incomplete/failure states when observations are missing.

## 8. Fixture and live artifact schemas

Fixture manifest:

```json
{
  "schema_version": 1,
  "synthetic": true,
  "counts": {"calls": 31, "passages": 18, "queries": 12},
  "probe_ids": ["31 ordered stable IDs"],
  "fixtures": {"probe_id": {"file": "responses/probe_id.json", "sha256": "64 lowercase hex characters"}},
  "corpus_sha256": "64 lowercase hex characters",
  "queries_sha256": "64 lowercase hex characters",
  "tokenizer": {
    "kind": "fixture_whitespace",
    "template_overhead": 2,
    "hosted_delta": 1,
    "repeat_unit": "token"
  }
}
```

Each fixture contains `schema_version`, `synthetic`, `probe_id`, `budget_slot`, `request`, and `response`. Request contains `model`, `method`, `url`, `body`; response contains `status_code`, `headers`, `body`.

Each live artifact produced by `ProbeResult.to_dict()` contains:

```text
schema_version=1, task=P0-T05, reason=LIVE_REASON, probe_id, budget_slot,
sequence, outcome, started_at, latency_ms, request, status_code,
response_headers, response_body, validation, error, stop_after,
retry_count=0, fallback_executed=false
```

The JSON `request` includes `model`, `method`, `url`, and `body`. Measurement objects remain available in memory for orchestration but are not used as substitutes for raw response bodies in proof.

## 9. CLI contract

```text
Offline replay:
conda run -n cv python -m apps.api.probe_model_capabilities --output storage/p0-t05-replay

Live procedure after separate authorization:
CITERAG_ALLOW_LIVE_NIM=true \
CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' \
conda run -n cv python -m apps.api.probe_model_capabilities --live --settings storage/p0-t05-live.yaml
```

Replay success marker: `Offline capability replay passed; 31 probes; zero hosted calls.`

Live requires ignored settings below `storage/`, `fixtures_only: false`, a locally supplied key, successful offline/replay logs, reviewed fixture hashes, pinned tokenizer metadata, and explicit live flags. No credential appears in the settings file or command.

## 10. Proof and closure contract

New live proof paths:

```text
proof/P0/embed_rerank_responses/*.json
proof/P0/tokenizer_preflight.json
proof/P0/model_limits.md
proof/P0/multilingual_probe.md
proof/P0/multilingual_samples.jsonl
proof/P0/t05_offline_check.log
proof/P0/t05_fixture_replay.log
proof/P0/t05_live_verification.log
proof/P0/verify_p0_t05.py
```

The verifier defines its own ordered 31-ID tuple rather than importing executor constants. It validates a contiguous attempted sequence, stable budget slots, at most 31 attempts, exact request ordering, allowlisted headers, strict responses, report links/hashes, 12 complete quality records on successful closure, and configured-secret absence. Existing P0-T04 verifiers run separately against both evidence sets.

## Interface coverage check

This contract supplies file ownership and types for every SC-01 through SC-48 requirement. Detailed plan tasks must use these names and schemas verbatim unless a discovered code constraint is documented and the plan is revised before implementation.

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

---

### Task 3: Generalize embed and rerank validators while preserving defaults

**Files:**
- Modify: `apps/api/nim_gateway/roles.py:103-164`
- Create: `tests/test_p0_t05_capabilities.py`
- Regression: `tests/test_nim_roles.py`, `tests/test_nim_gateway.py`, `tests/test_nim_fixtures.py`

**Interfaces:**
- Consumes: existing `_object`, `_list`, `_number`, `_observed_model`, `_usage`, `ResponseValidationError`, and `ValidatedResponse`.
- Produces:

```python
def validate_embed_response(
    body: Mapping[str, Any], *, expected_count: int = 1
) -> ValidatedResponse:
    ...  # data = {"indices": response_order_indices, "dimensions": consistent_dimension}


def validate_rerank_response(
    body: Mapping[str, Any], *, expected_count: int = 2
) -> ValidatedResponse:
    ...  # data = {"rankings": response_order_rankings, "tied_index_pairs": adjacent_equal_index_pairs}
```

- [ ] **Step 1: Write failing count, ordering, tie, and malformed-response tests**

Create `tests/test_p0_t05_capabilities.py` with:

```python
import math

import pytest

from apps.api.nim_gateway.roles import (
    ResponseValidationError,
    validate_embed_response,
    validate_rerank_response,
)


def _entry(index, dimension=2):
    return {"index": index, "embedding": [float(index), 1.0][:dimension]}


@pytest.mark.parametrize("count", [1, 2, 4, 8, 16, 32])
def test_embed_validator_accepts_expected_count_and_preserves_response_order(count):
    entries = [_entry(index) for index in reversed(range(count))]

    result = validate_embed_response({"data": entries}, expected_count=count)

    assert result.data == {
        "indices": list(reversed(range(count))),
        "dimensions": 2,
    }


def test_embed_default_retains_exact_p0_t04_data_shape():
    result = validate_embed_response({"data": [_entry(0)]})

    assert result.data == {"indices": [0], "dimensions": 2}


@pytest.mark.parametrize(
    ("entries", "match"),
    [
        ([_entry(0)], "exactly 2"),
        ([_entry(0), _entry(0)], "unique"),
        ([_entry(0), _entry(2)], "original input index"),
        ([_entry(0), {"index": True, "embedding": [1.0, 2.0]}], "original input index"),
        ([_entry(0), {"index": 1, "embedding": []}], "must not be empty"),
        ([_entry(0), {"index": 1, "embedding": [1.0]}], "consistent dimension"),
        ([_entry(0), {"index": 1, "embedding": [math.inf, 0.0]}], "finite"),
    ],
)
def test_embed_validator_rejects_count_index_dimension_and_number_defects(entries, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_embed_response({"data": entries}, expected_count=2)


@pytest.mark.parametrize("count", [1, 2, 6, 30, 31])
def test_rerank_validator_accepts_expected_counts_and_original_indices(count):
    rankings = [{"index": index, "logit": float(index + 1)} for index in reversed(range(count))]

    result = validate_rerank_response({"rankings": rankings}, expected_count=count)

    assert result.data["rankings"] == rankings
    assert result.data["tied_index_pairs"] == []


def test_rerank_validator_allows_adjacent_ties_and_records_original_index_pairs():
    result = validate_rerank_response(
        {"rankings": [{"index": 2, "logit": 3.0}, {"index": 0, "logit": 3.0}, {"index": 1, "logit": -1.0}]},
        expected_count=3,
    )

    assert result.data["tied_index_pairs"] == [[2, 0]]


@pytest.mark.parametrize(
    ("rankings", "match"),
    [
        ([{"index": 0, "logit": 1.0}], "exactly 2"),
        ([{"index": 0, "logit": 2.0}, {"index": 0, "logit": 1.0}], "unique"),
        ([{"index": 0, "logit": 2.0}, {"index": 2, "logit": 1.0}], "original input index"),
        ([{"index": 0, "logit": -1.0}, {"index": 1, "logit": 1.0}], "descending"),
        ([{"index": 0, "logit": math.nan}, {"index": 1, "logit": 1.0}], "finite"),
    ],
)
def test_rerank_validator_rejects_count_index_order_and_number_defects(rankings, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_rerank_response({"rankings": rankings}, expected_count=2)


@pytest.mark.parametrize("count", [0, -1, True, 1.5])
def test_validators_reject_invalid_expected_count_before_reading_entries(count):
    with pytest.raises(ValueError, match="expected_count"):
        validate_embed_response({}, expected_count=count)
    with pytest.raises(ValueError, match="expected_count"):
        validate_rerank_response({}, expected_count=count)
```

- [ ] **Step 2: Run new tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: failures show `TypeError` for unexpected `expected_count`; tie and multi-count assertions cannot pass with fixed one/two-entry validators. Existing P0-T04 tests are not changed to create GREEN.

- [ ] **Step 3: Add positive-count validation and generalize embeddings**

Add this private helper beside the other validation helpers:

```python
def _expected_count(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("expected_count must be a positive integer")
    return value
```

Replace `validate_embed_response` with:

```python
def validate_embed_response(
    body: Mapping[str, Any], *, expected_count: int = 1
) -> ValidatedResponse:
    expected_count = _expected_count(expected_count)
    body = _object(body, "embed response")
    entries = _list(body.get("data"), "data")
    if len(entries) != expected_count:
        raise ResponseValidationError(f"data must contain exactly {expected_count} embeddings")

    indices = []
    dimensions = None
    for position, value in enumerate(entries):
        entry = _object(value, f"data[{position}]")
        index = entry.get("index")
        if type(index) is not int or not 0 <= index < expected_count:
            raise ResponseValidationError("embedding index must be an original input index")
        indices.append(index)
        vector = _list(entry.get("embedding"), f"data[{position}].embedding")
        if not vector:
            raise ResponseValidationError("embedding must not be empty")
        if dimensions is None:
            dimensions = len(vector)
        elif len(vector) != dimensions:
            raise ResponseValidationError("embeddings must have a consistent dimension")
        for component, item in enumerate(vector):
            _number(item, f"data[{position}].embedding[{component}]")

    if len(set(indices)) != expected_count or set(indices) != set(range(expected_count)):
        raise ResponseValidationError("embedding indices must be unique and cover every original input index")
    assert dimensions is not None
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"indices": indices, "dimensions": dimensions},
    )
```

- [ ] **Step 4: Generalize rerank validation and record ties**

Replace `validate_rerank_response` with:

```python
def validate_rerank_response(
    body: Mapping[str, Any], *, expected_count: int = 2
) -> ValidatedResponse:
    expected_count = _expected_count(expected_count)
    body = _object(body, "rerank response")
    entries = _list(body.get("rankings"), "rankings")
    if len(entries) != expected_count:
        raise ResponseValidationError(f"rankings must contain exactly {expected_count} results")

    rankings = []
    for position, value in enumerate(entries):
        entry = _object(value, f"rankings[{position}]")
        index = entry.get("index")
        if type(index) is not int or not 0 <= index < expected_count:
            raise ResponseValidationError("ranking index must be an original input index")
        rankings.append({"index": index, "logit": _number(entry.get("logit"), f"rankings[{position}].logit")})

    indices = {entry["index"] for entry in rankings}
    if len(indices) != expected_count or indices != set(range(expected_count)):
        raise ResponseValidationError("ranking indices must be unique and cover every original input index")
    if any(left["logit"] < right["logit"] for left, right in zip(rankings, rankings[1:])):
        raise ResponseValidationError("rankings must use descending logit order")
    tied_index_pairs = [
        [left["index"], right["index"]]
        for left, right in zip(rankings, rankings[1:])
        if left["logit"] == right["logit"]
    ]
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"rankings": rankings, "tied_index_pairs": tied_index_pairs},
    )
```

Do not change `validate_response`; its default dispatch remains P0-T04-compatible.

- [ ] **Step 5: Run focused GREEN and existing role regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_nim_roles.py
conda run -n cv python -m ruff check apps/api/nim_gateway/roles.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Existing exact embed data assertion still passes, and existing rerank ranking assertions ignore only the additive tie field.

- [ ] **Step 6: Run gateway/fixture/verifier regressions and inspect scope**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_nim_gateway.py tests/test_nim_fixtures.py tests/test_nim_evidence.py \
  tests/test_smoke_models.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests and both offline proof verifiers exit 0. Original Ultra retains four passes/one strict verifier failure; current Mistral retains five passes. No proof bytes change.

---

### Task 4: Add exact multi-input request builders and pre-transport rejection

**Files:**
- Create: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Consumes: `ModelContract`, `RequestSpec`, and contract request options.
- Produces:

```python
def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...


def build_rerank_candidates_request(
    contract: ModelContract,
    query: str,
    passages: Sequence[str],
    *,
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...
```

- [ ] **Step 1: Add failing exact-request and local-rejection tests**

Add these imports before the existing `roles` import, preserving Ruff/isort order:

```python
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REVISION,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
```

Append:

```python
def test_capability_constants_match_approved_procedure():
    assert NATIVE_EMBED_DIMENSION == 4096
    assert HOSTED_INPUT_LIMIT == 10240
    assert MAX_HOSTED_CALLS == 31
    assert MIN_LIVE_START_INTERVAL_SECONDS == 1.6
    assert LIVE_REASON == "P0-T05 embedding/rerank contract and multilingual quality measurement"
    assert PINNED_TOKENIZER_REVISION == "bb53a521a740a113625b1d24794af5aefd2dfea7"


def test_embed_batch_builder_preserves_native_flags_and_strips_text():
    contract = load_contracts().for_role("embed")

    request = build_embed_batch_request(contract, [" first passage ", "second passage"])

    assert request.role == "embed"
    assert request.model == "nvidia/nemotron-3.5-embed-8b"
    assert request.method == "POST"
    assert request.url == "https://integrate.api.nvidia.com/v1/embeddings"
    assert request.body == {
        "input": ["first passage", "second passage"],
        "model": contract.model,
        "input_type": "passage",
        "modality": "text",
        "encoding_format": "float",
        "truncate": "NONE",
    }
    assert "dimensions" not in request.body

    query_end = build_embed_batch_request(contract, ["question"], input_type="query", truncate="END")
    assert query_end.body["input_type"] == "query"
    assert query_end.body["truncate"] == "END"


def test_rerank_candidate_builder_uses_existing_route_and_all_candidates():
    contract = load_contracts().for_role("rerank")
    passages = [f"candidate {index}" for index in range(30)]

    request = build_rerank_candidates_request(contract, " relevant query ", passages)

    assert request.role == "rerank"
    assert request.url == "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    assert request.body == {
        "model": contract.model,
        "query": {"text": "relevant query"},
        "passages": [{"text": text} for text in passages],
        "truncate": "NONE",
    }


class RecordingSender:
    def __init__(self):
        self.requests = []

    def send(self, request):
        self.requests.append(request)


def test_invalid_builders_raise_before_any_transport_send():
    catalog = load_contracts()
    embed = catalog.for_role("embed")
    rerank = catalog.for_role("rerank")
    factories = [
        lambda: build_embed_batch_request(embed, []),
        lambda: build_embed_batch_request(embed, "not-a-batch"),
        lambda: build_embed_batch_request(embed, ["valid", " "]),
        lambda: build_embed_batch_request(embed, ["valid", 7]),
        lambda: build_embed_batch_request(embed, ["valid"], input_type="image"),
        lambda: build_embed_batch_request(embed, ["valid"], truncate="TRUNCATE"),
        lambda: build_rerank_candidates_request(rerank, " ", ["passage"]),
        lambda: build_rerank_candidates_request(rerank, "query", []),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid", None]),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid"], truncate="TRUNCATE"),
        lambda: build_embed_batch_request(rerank, ["valid"]),
        lambda: build_rerank_candidates_request(embed, "query", ["valid"]),
    ]

    for factory in factories:
        sender = RecordingSender()
        with pytest.raises(ValueError):
            sender.send(factory())
        assert sender.requests == []
```

The test deliberately performs construction inside `sender.send(factory())`: any builder failure occurs before `send` receives a request. No real `Sender` or socket is used.

- [ ] **Step 2: Run builder tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: collection fails with `ModuleNotFoundError: No module named 'apps.api.nim_gateway.capabilities'`.

- [ ] **Step 3: Implement constants, local validation, and exact builders**

Create `apps/api/nim_gateway/capabilities.py` with:

```python
"""Measure P0-T05 embedding/rerank contracts through existing typed boundaries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from apps.api.nim_gateway.contracts import ModelContract
from apps.api.nim_gateway.roles import RequestSpec

NATIVE_EMBED_DIMENSION = 4096
HOSTED_INPUT_LIMIT = 10240
MAX_HOSTED_CALLS = 31
MIN_LIVE_START_INTERVAL_SECONDS = 1.6
LIVE_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
PINNED_TOKENIZER_REVISION = "bb53a521a740a113625b1d24794af5aefd2dfea7"


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _texts(values: Sequence[str], label: str) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValueError(f"{label} must be a non-empty sequence of strings")
    if not values:
        raise ValueError(f"{label} must not be empty")
    return [_text(value, f"{label}[{index}]") for index, value in enumerate(values)]


def _truncate(contract: ModelContract, value: Literal["NONE", "END"] | None) -> str:
    selected = contract.request["truncate"] if value is None else value
    if selected not in {"NONE", "END"}:
        raise ValueError("truncate must be NONE or END")
    return selected


def _request(contract: ModelContract, role: Literal["embed", "rerank"], body: dict[str, Any]) -> RequestSpec:
    if contract.role != role:
        raise ValueError(f"Expected {role} contract, got {contract.role}")
    return RequestSpec(role=role, model=contract.model, method=contract.method, url=contract.url, body=body)


def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec:
    texts = _texts(texts, "texts")
    if input_type not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    options = contract.request
    return _request(
        contract,
        "embed",
        {
            "input": texts,
            "model": contract.model,
            "input_type": input_type,
            "modality": options["modality"],
            "encoding_format": options["encoding_format"],
            "truncate": _truncate(contract, truncate),
        },
    )


def build_rerank_candidates_request(
    contract: ModelContract,
    query: str,
    passages: Sequence[str],
    *,
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec:
    query = _text(query, "query")
    passages = _texts(passages, "passages")
    return _request(
        contract,
        "rerank",
        {
            "model": contract.model,
            "query": {"text": query},
            "passages": [{"text": text} for text in passages],
            "truncate": _truncate(contract, truncate),
        },
    )
```

No batch/candidate hard maximum is hardcoded: the executor must be able to probe 32 embeddings and 31 rerank candidates. Budget and anticipated-rejection policy remain executor responsibilities.

- [ ] **Step 4: Run builder tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_capability_constants_match_approved_procedure \
  tests/test_p0_t05_capabilities.py::test_embed_batch_builder_preserves_native_flags_and_strips_text \
  tests/test_p0_t05_capabilities.py::test_rerank_candidate_builder_uses_existing_route_and_all_candidates \
  tests/test_p0_t05_capabilities.py::test_invalid_builders_raise_before_any_transport_send
```

Expected: four tests pass with zero failures.

- [ ] **Step 5: Run complete contract test file and lint**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_nim_roles.py tests/test_nim_transport.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Existing P0-T04 builders and transport defaults remain unchanged.

- [ ] **Step 6: Inspect builder scope**

Run:

```bash
git diff --check
git diff -- apps/api/nim_gateway/roles.py apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: only generalized validators, additive capability module, and focused tests. No CLI, executor, tokenizer download, fixture, proof, or live configuration appears in this task.

---

### Task 5: Measure strict responses by original input index and serialize validation metadata

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Consumes: generalized validators from Task 3.
- Produces:

```python
@dataclass(frozen=True)
class EmbeddingMeasurement:
    vectors_by_input: tuple[tuple[float, ...], ...]
    response_indices: tuple[int, ...]
    dimensions: int
    in_input_order: bool
    usage: dict[str, Any] | None
    observed_model: str | None


def measure_embed_response(
    body: Mapping[str, Any], *, expected_count: int, expected_dimension: int | None = None
) -> EmbeddingMeasurement: ...


def measure_rerank_response(body: Mapping[str, Any], *, expected_count: int) -> ValidatedResponse: ...


def measurement_validation_data(
    measurement: EmbeddingMeasurement | ValidatedResponse,
) -> dict[str, Any]: ...
```

- [ ] **Step 1: Add failing input-order, native-dimension, tie, and serialization tests**

Replace the Task 4 capability import block with the complete import list:

```python
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REVISION,
    EmbeddingMeasurement,
    build_embed_batch_request,
    build_rerank_candidates_request,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
)
```

Append:

```python
def test_embed_measurement_reorders_vectors_by_original_index_not_response_position():
    body = {
        "model": "nvidia/nemotron-3.5-embed-8b",
        "data": [
            {"index": 1, "embedding": [1, 0]},
            {"index": 0, "embedding": [0, 1]},
        ],
        "usage": {"total_tokens": 8},
    }

    result = measure_embed_response(body, expected_count=2, expected_dimension=2)

    assert result.vectors_by_input == ((0.0, 1.0), (1.0, 0.0))
    assert result.response_indices == (1, 0)
    assert result.in_input_order is False
    assert result.dimensions == 2
    assert result.usage == {"total_tokens": 8}
    assert result.observed_model == body["model"]
    assert measurement_validation_data(result) == {
        "indices": [1, 0],
        "dimensions": 2,
        "in_input_order": False,
        "usage": {"total_tokens": 8},
        "observed_model": body["model"],
    }


def test_embed_measurement_enforces_native_dimension_when_required():
    body = {"data": [{"index": 0, "embedding": [0.0] * NATIVE_EMBED_DIMENSION}]}

    result = measure_embed_response(
        body, expected_count=1, expected_dimension=NATIVE_EMBED_DIMENSION
    )
    assert result.dimensions == 4096

    with pytest.raises(ResponseValidationError, match="expected dimension 4096"):
        measure_embed_response(
            {"data": [{"index": 0, "embedding": [0.0, 1.0]}]},
            expected_count=1,
            expected_dimension=NATIVE_EMBED_DIMENSION,
        )


def test_rerank_measurement_exposes_rankings_ties_and_detached_metadata():
    body = {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "usage": {"total_tokens": 12},
    }

    result = measure_rerank_response(body, expected_count=2)
    validation = measurement_validation_data(result)

    assert validation == {
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "tied_index_pairs": [[1, 0]],
        "usage": {"total_tokens": 12},
        "observed_model": body["model"],
    }
    validation["rankings"][0]["logit"] = 99
    validation["usage"]["total_tokens"] = 99
    assert result.data["rankings"][0]["logit"] == 2
    assert result.usage == {"total_tokens": 12}


def test_measurement_serializer_rejects_non_rerank_validated_response():
    from apps.api.nim_gateway.roles import ValidatedResponse

    invalid = ValidatedResponse(None, None, None, {}, {"text": "not a ranking"})
    with pytest.raises(ValueError, match="rerank measurement"):
        measurement_validation_data(invalid)
```

- [ ] **Step 2: Run measurement tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: collection fails because `EmbeddingMeasurement` and measurement functions do not exist.

- [ ] **Step 3: Implement measurement dataclass and strict measurement functions**

Update the module imports to:

```python
import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from apps.api.nim_gateway.contracts import ModelContract
from apps.api.nim_gateway.roles import (
    RequestSpec,
    ResponseValidationError,
    ValidatedResponse,
    validate_embed_response,
    validate_rerank_response,
)
```

Keep `from __future__ import annotations` as the first non-docstring statement. Append:

```python
@dataclass(frozen=True)
class EmbeddingMeasurement:
    vectors_by_input: tuple[tuple[float, ...], ...]
    response_indices: tuple[int, ...]
    dimensions: int
    in_input_order: bool
    usage: dict[str, Any] | None
    observed_model: str | None


def measure_embed_response(
    body: Mapping[str, Any],
    *,
    expected_count: int,
    expected_dimension: int | None = None,
) -> EmbeddingMeasurement:
    validated = validate_embed_response(body, expected_count=expected_count)
    dimensions = validated.data["dimensions"]
    if expected_dimension is not None:
        if type(expected_dimension) is not int or expected_dimension < 1:
            raise ValueError("expected_dimension must be a positive integer or None")
        if dimensions != expected_dimension:
            raise ResponseValidationError(
                f"embedding dimension {dimensions} does not match expected dimension {expected_dimension}"
            )

    response_indices = tuple(entry["index"] for entry in body["data"])
    vectors = {
        entry["index"]: tuple(float(component) for component in entry["embedding"])
        for entry in body["data"]
    }
    return EmbeddingMeasurement(
        vectors_by_input=tuple(vectors[index] for index in range(expected_count)),
        response_indices=response_indices,
        dimensions=dimensions,
        in_input_order=response_indices == tuple(range(expected_count)),
        usage=copy.deepcopy(validated.usage),
        observed_model=validated.observed_model,
    )


def measure_rerank_response(body: Mapping[str, Any], *, expected_count: int) -> ValidatedResponse:
    return validate_rerank_response(body, expected_count=expected_count)


def measurement_validation_data(
    measurement: EmbeddingMeasurement | ValidatedResponse,
) -> dict[str, Any]:
    if isinstance(measurement, EmbeddingMeasurement):
        return {
            "indices": list(measurement.response_indices),
            "dimensions": measurement.dimensions,
            "in_input_order": measurement.in_input_order,
            "usage": copy.deepcopy(measurement.usage),
            "observed_model": measurement.observed_model,
        }
    if set(measurement.data) != {"rankings", "tied_index_pairs"}:
        raise ValueError("ValidatedResponse is not a rerank measurement")
    return {
        "rankings": copy.deepcopy(measurement.data["rankings"]),
        "tied_index_pairs": copy.deepcopy(measurement.data["tied_index_pairs"]),
        "usage": copy.deepcopy(measurement.usage),
        "observed_model": measurement.observed_model,
    }
```

Validation metadata excludes embedding vectors because raw sanitized response bodies already preserve them. `vectors_by_input` remains in memory for dense ranking; no response-position guessing is permitted.

- [ ] **Step 4: Run measurement tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_embed_measurement_reorders_vectors_by_original_index_not_response_position \
  tests/test_p0_t05_capabilities.py::test_embed_measurement_enforces_native_dimension_when_required \
  tests/test_p0_t05_capabilities.py::test_rerank_measurement_exposes_rankings_ties_and_detached_metadata \
  tests/test_p0_t05_capabilities.py::test_measurement_serializer_rejects_non_rerank_validated_response
```

Expected: four tests pass with zero failures.

- [ ] **Step 5: Run all request/response and P0-T04 regressions**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py tests/test_nim_contracts.py tests/test_nim_roles.py \
  tests/test_nim_transport.py tests/test_nim_gateway.py tests/test_nim_fixtures.py \
  tests/test_nim_evidence.py tests/test_smoke_models.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/roles.py apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Routine tests open no sockets and require no Transformers/tokenizer package.

- [ ] **Step 6: Reverify proof and review contract diff**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
git status --short
```

Expected: both independent offline verifiers exit 0; no proof file changed. Work remains uncommitted. Later tasks must call `measure_embed_response(..., expected_dimension=NATIVE_EMBED_DIMENSION)` for every live success and `None` only for tiny replay vectors.

## Fragment verification checklist

- Expected counts, unique original indices, finite values, equal dimensions, descending logits, and ties satisfy SC-11 through SC-13.
- Exact native request fields, rerank route, query/passage flags, and truncation controls satisfy SC-07 and SC-08.
- Local malformed-input rejection occurs before transport and satisfies SC-14 and SC-47 without extra hosted invalid-input calls.
- Input-index vector mapping and live 4096-dimension enforcement satisfy SC-03 and SC-12.
- Detached validation mappings provide Step 9 inputs for observed-logit aggregation without inferring calibration.
- No artifact summarizer, tokenizer implementation, fixture generator, executor, CLI, evidence writer, live call, commit, push, or downstream integration is introduced here.

---

### Task 6: Add tokenizer protocol, hosted-delta calibration, and exact boundary construction

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Create: `tests/test_p0_t05_tokenizer.py`

**Interfaces:**
- Consumes: `HOSTED_INPUT_LIMIT` and existing capability module dependencies.
- Produces:

```python
class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...


def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int: ...


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str: ...
```

- [ ] **Step 1: Write failing calibration and exact-boundary tests**

Create `tests/test_p0_t05_tokenizer.py` with:

```python
import pytest

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    build_boundary_text,
    calibrate_hosted_delta,
)
from apps.api.nim_gateway.roles import ResponseValidationError


class FixtureTokenizer:
    def raw_count(self, text):
        return len(text.split())

    def templated_count(self, text, *, input_type):
        assert input_type in {"query", "passage"}
        return self.raw_count(text) + 2

    def repeat_unit(self):
        return "token"

    def metadata(self):
        return {"kind": "fixture_whitespace", "template_overhead": 2, "repeat_unit": "token"}


def test_first_single_passage_calibrates_raw_templated_and_hosted_counts():
    tokenizer = FixtureTokenizer()
    text = "alpha beta"

    assert tokenizer.raw_count(text) == 2
    assert tokenizer.templated_count(text, input_type="passage") == 4
    delta = calibrate_hosted_delta(
        tokenizer,
        [text],
        input_type="passage",
        usage={"total_tokens": 5},
    )

    assert delta == 1


def test_known_delta_must_hold_for_every_input_in_later_batches():
    tokenizer = FixtureTokenizer()

    assert calibrate_hosted_delta(
        tokenizer,
        ["alpha beta", "gamma"],
        input_type="passage",
        usage={"total_tokens": 9},
        known_delta=1,
    ) == 1

    with pytest.raises(ResponseValidationError, match="hosted token usage"):
        calibrate_hosted_delta(
            tokenizer,
            ["alpha beta", "gamma"],
            input_type="passage",
            usage={"total_tokens": 10},
            known_delta=1,
        )


def test_calibration_rejects_missing_nonintegral_or_unanchored_counts():
    tokenizer = FixtureTokenizer()

    for usage in [{}, {"total_tokens": 5.0}, {"total_tokens": True}, {"total_tokens": -1}]:
        with pytest.raises(ResponseValidationError, match="total_tokens"):
            calibrate_hosted_delta(tokenizer, ["alpha"], input_type="passage", usage=usage)

    with pytest.raises(ValueError, match="one input"):
        calibrate_hosted_delta(
            tokenizer,
            ["alpha", "beta"],
            input_type="passage",
            usage={"total_tokens": 6},
        )


def test_boundary_text_hits_exact_hosted_predictions_with_token_counts_not_characters():
    tokenizer = FixtureTokenizer()

    at_limit = build_boundary_text(
        tokenizer,
        target_hosted_tokens=HOSTED_INPUT_LIMIT,
        input_type="passage",
        hosted_delta=1,
    )
    over_limit = build_boundary_text(
        tokenizer,
        target_hosted_tokens=HOSTED_INPUT_LIMIT + 1,
        input_type="passage",
        hosted_delta=1,
    )

    assert tokenizer.raw_count(at_limit) == 10237
    assert tokenizer.templated_count(at_limit, input_type="passage") == 10239
    assert tokenizer.templated_count(at_limit, input_type="passage") + 1 == 10240
    assert tokenizer.raw_count(over_limit) == 10238
    assert tokenizer.templated_count(over_limit, input_type="passage") + 1 == 10241
    assert len(at_limit) != tokenizer.raw_count(at_limit)


class BrokenTokenizer(FixtureTokenizer):
    def templated_count(self, text, *, input_type):
        result = super().templated_count(text, input_type=input_type)
        return result + (1 if text == "token token token token" else 0)


def test_boundary_construction_rejects_unrepeatable_or_impossible_counts():
    with pytest.raises(ValueError, match="repeatable token unit"):
        build_boundary_text(
            BrokenTokenizer(),
            target_hosted_tokens=20,
            input_type="passage",
            hosted_delta=1,
        )

    with pytest.raises(ValueError, match="exact boundary"):
        build_boundary_text(
            FixtureTokenizer(),
            target_hosted_tokens=2,
            input_type="passage",
            hosted_delta=1,
        )
```

- [ ] **Step 2: Run tokenizer tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py
```

Expected: collection fails because `build_boundary_text` and `calibrate_hosted_delta` do not exist. No Transformers import or network access occurs.

- [ ] **Step 3: Add protocol and strict count helpers**

Add `Protocol` to the `typing` import, then append:

```python
class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...

    def templated_count(self, text: str, *, input_type: str) -> int: ...

    def repeat_unit(self) -> str: ...

    def metadata(self) -> dict[str, Any]: ...


def _input_type(value: str) -> Literal["query", "passage"]:
    if value not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    return value


def _integer(value: Any, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    return value


def _hosted_total(usage: Mapping[str, Any]) -> int:
    if not isinstance(usage, Mapping):
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    value = usage.get("total_tokens")
    if type(value) is not int or value < 0:
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    return value
```

Add `ResponseValidationError` to the existing roles import if it is not already present from Task 5.

- [ ] **Step 4: Implement hosted calibration and boundary verification**

Append:

```python
def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int:
    input_type = _input_type(input_type)
    texts = _texts(texts, "texts")
    hosted_total = _hosted_total(usage)
    if known_delta is None and len(texts) != 1:
        raise ValueError("Initial hosted-delta calibration requires exactly one input")
    if known_delta is not None:
        _integer(known_delta, "known_delta")

    local_total = sum(tokenizer.templated_count(text, input_type=input_type) for text in texts)
    if known_delta is None:
        delta = hosted_total - local_total
    else:
        delta = known_delta
    expected_total = local_total + delta * len(texts)
    if hosted_total != expected_total:
        raise ResponseValidationError(
            "hosted token usage does not match sum(local_templated) + delta * input_count: "
            f"hosted={hosted_total}, expected={expected_total}, delta={delta}, inputs={len(texts)}"
        )
    return delta


def _joined(unit: str, count: int) -> str:
    return " ".join([unit] * count)


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str:
    input_type = _input_type(input_type)
    _integer(target_hosted_tokens, "target_hosted_tokens")
    _integer(hosted_delta, "hosted_delta")
    target_local = target_hosted_tokens - hosted_delta
    unit = tokenizer.repeat_unit()
    if not isinstance(unit, str) or not unit or unit != unit.strip():
        raise ValueError("repeat_unit must be one nonempty whitespace-trimmed token unit")

    unit_raw = tokenizer.raw_count(unit)
    empty_templated = tokenizer.templated_count("", input_type=input_type)
    unit_templated = tokenizer.templated_count(unit, input_type=input_type) - empty_templated
    if unit_raw <= 0 or unit_templated <= 0:
        raise ValueError("repeat_unit must have positive raw and templated token counts")

    for count in (1, 2, 4):
        text = _joined(unit, count)
        if tokenizer.raw_count(text) != count * unit_raw:
            raise ValueError("Tokenizer does not provide a repeatable token unit for raw counts")
        expected = empty_templated + count * unit_templated
        if tokenizer.templated_count(text, input_type=input_type) != expected:
            raise ValueError("Tokenizer does not provide a repeatable token unit for templated counts")

    repetitions, remainder = divmod(target_local - empty_templated, unit_templated)
    if repetitions < 1 or remainder:
        raise ValueError("Cannot construct exact boundary from the verified token unit")
    text = _joined(unit, repetitions)
    if tokenizer.raw_count(text) != repetitions * unit_raw:
        raise ValueError("Final raw token count differs from exact boundary prediction")
    if tokenizer.templated_count(text, input_type=input_type) != target_local:
        raise ValueError("Final templated token count differs from exact boundary prediction")
    if target_local + hosted_delta != target_hosted_tokens:
        raise ValueError("Final hosted token prediction differs from exact boundary target")
    return text
```

The error text `repeatable token unit` appears in both repeatability failures, so the broken-double test matches either raw or templated non-additivity. No sender is called by these functions.

- [ ] **Step 5: Run tokenizer tests and contract regressions to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Routine test collection does not import Transformers or Hugging Face Hub.

- [ ] **Step 6: Check lazy-import and line-scope boundaries**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py tests/test_nim_fixtures.py
git diff --check
git diff -- apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
```

Expected: existing tests pass; diff contains only tokenizer protocol/calibration/boundary code and doubles. No imports of `transformers`, `tokenizers`, or `huggingface_hub` appear at module top level.

---

### Task 7: Add pinned local-only Hugging Face adapter and run real tokenizer preflight

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_tokenizer.py`
- Create at execution, ignored: `storage/p0-t05-tokenizer/`
- Create at execution, ignored: `storage/p0-t05-tokenizer-preflight.json`
- Consume later: `proof/P0/tokenizer_preflight.json` written by Step 9 evidence writer

**Interfaces:**
- Consumes: `EmbedTokenizer`, pinned revision, exact public model-card conversation.
- Produces:

```python
class HuggingFaceEmbedTokenizer:
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer: ...
```

`metadata()` returns repository/revision, local-only/remote-code flags, exact asset SHA-256 values, dependency versions, selected repeat unit, and passage/query template-overhead observations.

- [ ] **Step 1: Add failing lazy-loader and exact-template tests with a fake processor**

Add these imports at the top of `tests/test_p0_t05_tokenizer.py`, preserving Ruff/isort order:

```python
import json
import sys
from collections import UserDict
from types import SimpleNamespace

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REPOSITORY,
    PINNED_TOKENIZER_REVISION,
    HuggingFaceEmbedTokenizer,
    load_pinned_embed_tokenizer,
)
```

Append:

```python
REQUIRED_ASSETS = (
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "processor_config.json",
    "config.json",
)


def _write_asset_source(path, revision=PINNED_TOKENIZER_REVISION):
    path.mkdir()
    for name in REQUIRED_ASSETS:
        (path / name).write_bytes(b"{}")
    (path / "source.json").write_text(
        json.dumps({"repo_id": PINNED_TOKENIZER_REPOSITORY, "revision": revision}),
        encoding="utf-8",
    )


class FakeTokenizer:
    def encode(self, text, *, add_special_tokens):
        assert add_special_tokens is False
        return [0] * len(text.split())


class FakeProcessor:
    def __init__(self):
        self.tokenizer = FakeTokenizer()
        self.calls = []

    def apply_chat_template(self, conversation, **kwargs):
        self.calls.append((conversation, kwargs))
        text = conversation[1]["content"][0]["text"]
        return UserDict({"input_ids": [0] * (len(text.split()) + 2)})


def test_pinned_loader_is_local_only_and_uses_documented_text_template(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    _write_asset_source(assets)
    processor = FakeProcessor()
    captured = {}

    class FakeAutoProcessor:
        @staticmethod
        def from_pretrained(path, **kwargs):
            captured["path"] = path
            captured.update(kwargs)
            return processor

    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoProcessor=FakeAutoProcessor))
    tokenizer = load_pinned_embed_tokenizer(assets)

    assert isinstance(tokenizer, HuggingFaceEmbedTokenizer)
    assert captured == {
        "path": str(assets),
        "revision": PINNED_TOKENIZER_REVISION,
        "local_files_only": True,
        "trust_remote_code": False,
    }
    assert tokenizer.raw_count("alpha beta") == 2
    assert tokenizer.templated_count("alpha beta", input_type="passage") == 4
    conversation, kwargs = processor.calls[-1]
    assert conversation == [
        {"role": "system", "content": "passage:"},
        {"role": "user", "content": [{"type": "text", "text": "alpha beta"}]},
    ]
    assert kwargs == {
        "tokenize": True,
        "return_dict": True,
        "return_tensors": None,
        "add_special_tokens": False,
    }


def test_pinned_loader_rejects_wrong_revision_before_transformers_import(tmp_path):
    assets = tmp_path / "assets"
    _write_asset_source(assets, revision="unpinned")

    with pytest.raises(ValueError, match="revision"):
        load_pinned_embed_tokenizer(assets)
```

- [ ] **Step 2: Run loader tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py
```

Expected: collection fails because `PINNED_TOKENIZER_REPOSITORY`, `HuggingFaceEmbedTokenizer`, and `load_pinned_embed_tokenizer` do not exist. Existing calibration tests remain unchanged.

- [ ] **Step 3: Implement local asset validation, adapter, metadata, and repeat-unit selection**

Add these imports to `capabilities.py`, preserving isort order:

```python
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
```

Append constants and implementation:

```python
PINNED_TOKENIZER_REPOSITORY = "nvidia/Nemotron-3.5-Embed-8B-BF16"
TOKENIZER_ASSET_NAMES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "processor_config.json",
    "config.json",
    "source.json",
)


def _asset_hashes(asset_dir: Path) -> dict[str, str]:
    if not asset_dir.is_dir() or asset_dir.is_symlink():
        raise ValueError("Tokenizer asset directory must be a real local directory")
    source_path = asset_dir / "source.json"
    if not source_path.is_file() or source_path.is_symlink():
        raise ValueError("Tokenizer source.json must be a local regular file")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    if source != {"repo_id": PINNED_TOKENIZER_REPOSITORY, "revision": PINNED_TOKENIZER_REVISION}:
        raise ValueError("Tokenizer source repository or revision differs from the pinned contract")

    hashes = {}
    for name in TOKENIZER_ASSET_NAMES:
        path = asset_dir / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or non-regular tokenizer asset: {name}")
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _id_count(ids: Any, label: str) -> int:
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        raise ValueError(f"{label} must return one flat input_ids list")
    return len(ids)


class HuggingFaceEmbedTokenizer:
    def __init__(self, processor: Any, asset_hashes: dict[str, str]) -> None:
        self._processor = processor
        self._asset_hashes = dict(asset_hashes)
        self._repeat_unit: str | None = None

    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        ids = self._processor.tokenizer.encode(text, add_special_tokens=False)
        return _id_count(ids, "Raw tokenizer")

    def templated_count(self, text: str, *, input_type: str) -> int:
        input_type = _input_type(input_type)
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        conversation = [
            {"role": "system", "content": f"{input_type}:"},
            {"role": "user", "content": [{"type": "text", "text": text}]},
        ]
        encoded = self._processor.apply_chat_template(
            conversation,
            tokenize=True,
            return_dict=True,
            return_tensors=None,
            add_special_tokens=False,
        )
        if not isinstance(encoded, Mapping):
            raise ValueError("Templated tokenizer must return a mapping")
        return _id_count(encoded.get("input_ids"), "Templated tokenizer")

    def repeat_unit(self) -> str:
        if self._repeat_unit is not None:
            return self._repeat_unit
        for unit in ("document", "token", "passage", "a"):
            try:
                unit_raw = self.raw_count(unit)
                if unit_raw <= 0:
                    continue
                for input_type in ("query", "passage"):
                    empty = self.templated_count("", input_type=input_type)
                    unit_templated = self.templated_count(unit, input_type=input_type) - empty
                    if unit_templated <= 0:
                        raise ValueError("Non-positive templated unit")
                    for count in (1, 2, 4):
                        text = _joined(unit, count)
                        if self.raw_count(text) != count * unit_raw:
                            raise ValueError("Non-additive raw unit")
                        expected = empty + count * unit_templated
                        if self.templated_count(text, input_type=input_type) != expected:
                            raise ValueError("Non-additive templated unit")
                self._repeat_unit = unit
                return unit
            except ValueError:
                continue
        raise ValueError("No verified repeatable token unit is available")

    def metadata(self) -> dict[str, Any]:
        unit = self.repeat_unit()
        return {
            "repo_id": PINNED_TOKENIZER_REPOSITORY,
            "revision": PINNED_TOKENIZER_REVISION,
            "local_files_only": True,
            "trust_remote_code": False,
            "add_special_tokens": False,
            "conversation": {
                "system_content": "query: or passage:",
                "user_content": [{"type": "text", "text": "input text"}],
            },
            "asset_sha256": dict(self._asset_hashes),
            "dependencies": {
                name: version(name) for name in ("transformers", "tokenizers", "huggingface_hub")
            },
            "repeat_unit": unit,
            "repeat_unit_raw_count": self.raw_count(unit),
            "template_counts": {
                input_type: {
                    "empty": self.templated_count("", input_type=input_type),
                    "one_unit": self.templated_count(unit, input_type=input_type),
                }
                for input_type in ("query", "passage")
            },
        }


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer:
    asset_dir = Path(asset_dir)
    hashes = _asset_hashes(asset_dir)
    from transformers import AutoProcessor

    processor = AutoProcessor.from_pretrained(
        str(asset_dir),
        revision=PINNED_TOKENIZER_REVISION,
        local_files_only=True,
        trust_remote_code=False,
    )
    return HuggingFaceEmbedTokenizer(processor, hashes)
```

The lazy import is intentional. Do not add Transformers or Hub to routine dev dependencies; tests inject `sys.modules` before loader use.

- [ ] **Step 4: Run all offline tokenizer and regression tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_tokenizer.py
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py tests/test_nim_gateway.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; fake processor captures exact local-only flags and conversation. Its `UserDict` response is mapping-like but not a concrete `dict`, covering the real `BatchEncoding` adapter boundary. No real tokenizer download has occurred yet.

- [ ] **Step 5: Download only pinned public assets into new ignored storage**

Confirm target does not exist, then run from repository root in Bash:

```bash
test ! -e storage/p0-t05-tokenizer
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 \
  conda run -n cv python -I -c 'from pathlib import Path; import json; from huggingface_hub import snapshot_download; root=Path("storage/p0-t05-tokenizer"); root.mkdir(parents=True, exist_ok=False); snapshot_download(repo_id="nvidia/Nemotron-3.5-Embed-8B-BF16", revision="bb53a521a740a113625b1d24794af5aefd2dfea7", allow_patterns=["tokenizer.json","tokenizer_config.json","chat_template.jinja","processor_config.json","config.json"], local_dir=root, token=False); (root/"source.json").write_text(json.dumps({"repo_id":"nvidia/Nemotron-3.5-Embed-8B-BF16","revision":"bb53a521a740a113625b1d24794af5aefd2dfea7"}),encoding="utf-8")'
```

Expected: command exits 0 after downloading only the five allowlisted public assets and writing `source.json`. If directory exists or download is partial, stop for inspection; do not delete/retry automatically or broaden patterns. No `NVIDIA_API_KEY`, Hugging Face token, model weights, `.py`, or remote repository code is used.

- [ ] **Step 6: Run isolated local-only real-tokenizer preflight**

Run from `E:\RAG` in Bash:

```bash
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -I -c 'import sys; sys.path.insert(0,"E:/RAG"); from pathlib import Path; import hashlib,json; from apps.api.nim_gateway.capabilities import HOSTED_INPUT_LIMIT,build_boundary_text,load_pinned_embed_tokenizer; tokenizer=load_pinned_embed_tokenizer(Path("storage/p0-t05-tokenizer")); metadata=tokenizer.metadata(); boundaries=[]; texts=[build_boundary_text(tokenizer,target_hosted_tokens=target,input_type="passage",hosted_delta=0) for target in (HOSTED_INPUT_LIMIT,HOSTED_INPUT_LIMIT+1)]; boundaries=[{"target_local":target,"raw_count":tokenizer.raw_count(text),"templated_count":tokenizer.templated_count(text,input_type="passage"),"sha256":hashlib.sha256(text.encode("utf-8")).hexdigest()} for target,text in zip((HOSTED_INPUT_LIMIT,HOSTED_INPUT_LIMIT+1),texts)]; metadata["boundary_preflight_hosted_delta_zero"]=boundaries; Path("storage/p0-t05-tokenizer-preflight.json").write_text(json.dumps(metadata,ensure_ascii=False,allow_nan=False,indent=2,sort_keys=True)+"\n",encoding="utf-8"); print(json.dumps({"revision":metadata["revision"],"dependencies":metadata["dependencies"],"repeat_unit":metadata["repeat_unit"],"boundaries":boundaries},indent=2))'
```

Expected: revision matches the pinned hash; dependency versions are `transformers 5.22.1`, `tokenizers 0.23.3`, `huggingface_hub 2.3.0`; one verified repeat unit is reported; boundary records show raw/templated integer counts, templated counts exactly 10,240 and 10,241, and distinct SHA-256 values. This preflight uses `hosted_delta=0` only to validate local construction. Live boundary calls rebuild after measured first-response delta and must not reuse these hashes as live request proof.

If template loading, local-only asset resolution, version identity, repeat-unit verification, or exact counts fail, stop without selecting another tokenizer or character proxy.

- [ ] **Step 7: Verify preflight bytes, ignored scope, and offline regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_tokenizer.py tests/test_p0_t05_capabilities.py
git check-ignore -v storage/p0-t05-tokenizer storage/p0-t05-tokenizer-preflight.json
git status --short
git diff --check
```

Expected: tests pass; both preflight paths are ignored; no `storage/` file appears in Git status. Step 9 must sanitize and copy the reviewed metadata to `proof/P0/tokenizer_preflight.json` with exact-byte hashing. No live NIM call, commit, or push is authorized by completion of this preflight.

## Fragment verification checklist

- Exact pinned assets, isolated untrusted-data handling, local-only loading, remote-code prohibition, hashes, and runtime versions satisfy SC-20.
- Raw/local-templated/hosted observations and constant per-input delta enforce the SC-21 equation before dependent calls.
- Verified repeat units and final raw/templated assertions satisfy SC-22 without character-length guesses.
- Count, revision, template, and repeatability failures stop instead of selecting undocumented substitutes, supporting SC-38.
- Public download removes NVIDIA credentials and uses no HF token; no model hosted call or credential persistence occurs.
- No multilingual metrics, fixture replay, executor, CLI, evidence report, production chunking, commit, push, or downstream task is introduced here.

---

### Task 8: Freeze and strictly load the exact multilingual corpus and questions

**Files:**
- Create: `tests/fixtures/nim/embed_rerank/corpus.jsonl`
- Create: `tests/fixtures/nim/embed_rerank/queries.jsonl`
- Create: `packages/eval/p0_multilingual.py`
- Create: `tests/test_p0_t05_multilingual.py`
- Modify: `.gitattributes`

**Interfaces:**
- Produces:

```python
Language = Literal["en", "hi", "mr"]


@dataclass(frozen=True)
class Passage:
    passage_id: str
    language: Language
    text: str


@dataclass(frozen=True)
class Query:
    query_id: str
    language: Language
    text: str
    gold_passage_id: str


def load_corpus(path: Path) -> tuple[Passage, ...]: ...
def load_queries(path: Path) -> tuple[Query, ...]: ...
def validate_dataset(corpus: Sequence[Passage], queries: Sequence[Query]) -> None: ...
```

Loaders require exact keys, types, IDs, counts, language counts, UTF-8 LF bytes, and unique nonempty text. `validate_dataset` requires valid same-language gold references and exactly two unqueried passages per language.

- [ ] **Step 1: Author exact frozen corpus JSONL**

Create `tests/fixtures/nim/embed_rerank/corpus.jsonl` with exactly these 18 UTF-8 lines and a final LF:

```jsonl
{"passage_id": "en-p01", "language": "en", "text": "The Riverton library opens at 09:30 on Mondays and offers a quiet reading room on the second floor."}
{"passage_id": "en-p02", "language": "en", "text": "The Hillcrest library opens at 11:00 on Mondays and hosts a chess club in the basement."}
{"passage_id": "en-p03", "language": "en", "text": "The Blue Line ferry departs from North Pier at 14:15 on Saturdays and accepts bicycles without a reservation."}
{"passage_id": "en-p04", "language": "en", "text": "The Green Line ferry departs from East Pier at 16:45 on Saturdays and requires a bicycle reservation."}
{"passage_id": "en-p05", "language": "en", "text": "At Surya Clinic, Tuesday asthma appointments begin at 08:00, and patients should bring their previous prescription."}
{"passage_id": "en-p06", "language": "en", "text": "The Alder Museum allows free entry for students on Wednesdays after 15:00 when a valid student card is shown."}
{"passage_id": "hi-p01", "language": "hi", "text": "जयपुर का सार्वजनिक जल केंद्र रविवार को सुबह 7:45 बजे खुलता है और वहां नि:शुल्क पेयजल की बोतलें भरने की सुविधा है।"}
{"passage_id": "hi-p02", "language": "hi", "text": "उदयपुर का सार्वजनिक जल केंद्र रविवार को सुबह 9:15 बजे खुलता है और वहां केवल बीस लीटर तक पानी भरा जा सकता है।"}
{"passage_id": "hi-p03", "language": "hi", "text": "बस सेवा B-12 सोमवार से शुक्रवार तक स्टेशन चौक से शाम 6:20 बजे चलती है और विद्यार्थियों को किराए में 25 प्रतिशत की छूट देती है।"}
{"passage_id": "hi-p04", "language": "hi", "text": "बस सेवा C-08 सोमवार से शुक्रवार तक बाजार चौक से शाम 7:05 बजे चलती है और वरिष्ठ नागरिकों को किराए में 50 प्रतिशत की छूट देती है।"}
{"passage_id": "hi-p05", "language": "hi", "text": "मेहर पौधशाला में तुलसी के पौधे मंगलवार और शुक्रवार को दोपहर 3 बजे तक उपलब्ध रहते हैं और प्रति ग्राहक अधिकतम चार पौधे दिए जाते हैं।"}
{"passage_id": "hi-p06", "language": "hi", "text": "नगर निगम का ई-कचरा संग्रह केंद्र हर महीने के पहले शनिवार को पुरानी बैटरियाँ स्वीकार करता है, लेकिन टूटे टीवी स्वीकार नहीं करता।"}
{"passage_id": "mr-p01", "language": "mr", "text": "कोल्हापूरच्या समुदाय क्रीडा केंद्रात मंगळवारी सकाळी 6:30 वाजता योग वर्ग सुरू होतो आणि सहभागींनी स्वतःची योगपेटी आणायची असते."}
{"passage_id": "mr-p02", "language": "mr", "text": "साताऱ्याच्या समुदाय क्रीडा केंद्रात मंगळवारी सकाळी 7:45 वाजता कराटे वर्ग सुरू होतो आणि सहभागींनी पांढरा खेळाचा पोशाख घालायचा असतो."}
{"passage_id": "mr-p03", "language": "mr", "text": "गोदा नदीकाठीच्या सफाई मोहिमेसाठी शनिवारी दुपारी 2 वाजता पुलाजवळील नोंदणी केंद्रावर नोंदणी करावी लागते; दस्ताने संस्थेकडून दिले जातात."}
{"passage_id": "mr-p04", "language": "mr", "text": "गिरिणार वनस्पती उद्यानात रविवारी सकाळी 10 वाजता मार्गदर्शित सहल सुरू होते आणि प्रवेशासाठी आधार कार्ड आवश्यक असते."}
{"passage_id": "mr-p05", "language": "mr", "text": "श्रीराम अन्नछत्रात दर बुधवारी रात्री 8:30 वाजपर्यंत जेवण वाटप होते आणि प्रत्येक कुटुंबाला दोन पुनर्वापर डबे आणता येतात."}
{"passage_id": "mr-p06", "language": "mr", "text": "सारंगपुर ग्रंथालयात महिन्याच्या दुसऱ्या गुरुवारी संध्याकाळी 5 वाजता मुलांच्या कथावाचनाचा कार्यक्रम होतो आणि नोंदणी मोफत असते."}
```

The paired Jaipur/Udaipur, B-12/C-08, and Kolhapur/Satara facts are near misses with changed entities, times, or actions. English has analogous Riverton/Hillcrest and Blue/Green ferry near misses. Other passages add distinct queried and unqueried public-service facts.

- [ ] **Step 2: Author exact frozen query JSONL and preserve fixture bytes**

Create `tests/fixtures/nim/embed_rerank/queries.jsonl` with exactly these 12 UTF-8 lines and a final LF:

```jsonl
{"query_id": "en-q01", "language": "en", "text": "What time does the Riverton library open on Mondays?", "gold_passage_id": "en-p01"}
{"query_id": "en-q02", "language": "en", "text": "When does the Blue Line ferry leave North Pier on Saturdays?", "gold_passage_id": "en-p03"}
{"query_id": "en-q03", "language": "en", "text": "What should patients bring to Tuesday asthma appointments at Surya Clinic?", "gold_passage_id": "en-p05"}
{"query_id": "en-q04", "language": "en", "text": "On which day can students enter the Alder Museum free after 15:00?", "gold_passage_id": "en-p06"}
{"query_id": "hi-q01", "language": "hi", "text": "जयपुर का सार्वजनिक जल केंद्र रविवार को कितने बजे खुलता है?", "gold_passage_id": "hi-p01"}
{"query_id": "hi-q02", "language": "hi", "text": "बस सेवा B-12 में विद्यार्थियों को किराए में कितनी छूट मिलती है?", "gold_passage_id": "hi-p03"}
{"query_id": "hi-q03", "language": "hi", "text": "मेहर पौधशाला में एक ग्राहक अधिकतम कितने तुलसी के पौधे ले सकता है?", "gold_passage_id": "hi-p05"}
{"query_id": "hi-q04", "language": "hi", "text": "नगर निगम का ई-कचरा केंद्र कौन सी वस्तुएँ स्वीकार करता है और कौन सी नहीं?", "gold_passage_id": "hi-p06"}
{"query_id": "mr-q01", "language": "mr", "text": "कोल्हापूरच्या समुदाय क्रीडा केंद्रातील योग वर्गासाठी सहभागींनी काय आणायचे असते?", "gold_passage_id": "mr-p01"}
{"query_id": "mr-q02", "language": "mr", "text": "गोदा नदीकाठीच्या सफाई मोहिमेसाठी शनिवारी किती वाजता नोंदणी करावी लागते?", "gold_passage_id": "mr-p03"}
{"query_id": "mr-q03", "language": "mr", "text": "श्रीराम अन्नछत्रात बुधवारी रात्री किती वाजेपर्यंत जेवण वाटप होते?", "gold_passage_id": "mr-p05"}
{"query_id": "mr-q04", "language": "mr", "text": "सारंगपुर ग्रंथालयात मुलांच्या कथावाचनाचा कार्यक्रम कोणत्या वारी होतो?", "gold_passage_id": "mr-p06"}
```

Append to `.gitattributes` before these files are staged:

```gitattributes
tests/fixtures/nim/embed_rerank/*.jsonl -text whitespace=cr-at-eol,-blank-at-eof
```

- [ ] **Step 3: Write failing frozen-dataset and loader tests**

Create `tests/test_p0_t05_multilingual.py`:

```python
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    validate_dataset,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"


def _dataset():
    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    validate_dataset(corpus, queries)
    return corpus, queries


def test_frozen_dataset_has_exact_counts_golds_and_unqueried_distractors():
    corpus, queries = _dataset()

    assert len(corpus) == 18
    assert len(queries) == 12
    assert Counter(item.language for item in corpus) == {"en": 6, "hi": 6, "mr": 6}
    assert Counter(item.language for item in queries) == {"en": 4, "hi": 4, "mr": 4}
    assert len({item.text for item in corpus}) == 18
    assert len({item.text for item in queries}) == 12
    assert len({item.gold_passage_id for item in queries}) == 12

    passages = {item.passage_id: item for item in corpus}
    assert all(passages[query.gold_passage_id].language == query.language for query in queries)
    queried = {query.gold_passage_id for query in queries}
    assert {item.passage_id for item in corpus if item.passage_id not in queried} == {
        "en-p02", "en-p04", "hi-p02", "hi-p04", "mr-p02", "mr-p04"
    }


def test_loaders_reject_language_drift_and_crlf_bytes(tmp_path):
    source = (FIXTURES / "corpus.jsonl").read_bytes()
    bad_language = tmp_path / "bad-language.jsonl"
    bad_language.write_bytes(source.replace(b'"language": "en"', b'"language": "xx"', 1))
    with pytest.raises(ValueError, match="language"):
        load_corpus(bad_language)

    crlf = tmp_path / "crlf.jsonl"
    crlf.write_bytes(source.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="LF"):
        load_corpus(crlf)


def test_dataset_validation_rejects_missing_or_cross_language_gold():
    corpus, queries = _dataset()

    missing = list(queries)
    missing[0] = replace(missing[0], gold_passage_id="en-missing")
    with pytest.raises(ValueError, match="unknown gold"):
        validate_dataset(corpus, missing)

    cross_language = list(queries)
    cross_language[0] = replace(cross_language[0], gold_passage_id="hi-p01")
    with pytest.raises(ValueError, match="same-language"):
        validate_dataset(corpus, cross_language)
```

- [ ] **Step 4: Run dataset tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
```

Expected: collection fails because `packages/eval/p0_multilingual.py` does not exist. Fixture files already exist, so failure isolates missing loader implementation.

- [ ] **Step 5: Implement strict JSONL records, loaders, and dataset invariants**

Create `packages/eval/p0_multilingual.py`:

```python
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

Language = Literal["en", "hi", "mr"]
LANGUAGES: tuple[Language, ...] = ("en", "hi", "mr")
EXPECTED_PASSAGE_IDS = tuple(f"{language}-p{number:02d}" for language in LANGUAGES for number in range(1, 7))
EXPECTED_QUERY_IDS = tuple(f"{language}-q{number:02d}" for language in LANGUAGES for number in range(1, 5))


@dataclass(frozen=True)
class Passage:
    passage_id: str
    language: Language
    text: str


@dataclass(frozen=True)
class Query:
    query_id: str
    language: Language
    text: str
    gold_passage_id: str


@dataclass(frozen=True)
class DenseCandidate:
    passage_id: str
    score: float
    rank: int


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant is not allowed: {value}")


def _jsonl(path: Path, fields: set[str]) -> list[dict[str, str]]:
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("JSONL must not contain a UTF-8 BOM")
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError("JSONL must use exact UTF-8 LF bytes with a final LF")
    lines = raw.decode("utf-8").splitlines()
    if not lines or any(not line.strip() for line in lines):
        raise ValueError("JSONL must contain only nonempty records")

    records = []
    for line in lines:
        value = json.loads(line, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError(f"JSONL record must have exactly {sorted(fields)}")
        if any(type(item) is not str or not item.strip() for item in value.values()):
            raise ValueError("JSONL fields must be nonempty strings")
        records.append(value)
    return records


def load_corpus(path: Path) -> tuple[Passage, ...]:
    records = _jsonl(path, {"passage_id", "language", "text"})
    corpus = tuple(
        Passage(
            passage_id=record["passage_id"],
            language=cast(Language, record["language"]),
            text=record["text"],
        )
        for record in records
    )
    if tuple(item.passage_id for item in corpus) != EXPECTED_PASSAGE_IDS:
        raise ValueError("Corpus IDs or order differ from the frozen 18-passage contract")
    if Counter(item.language for item in corpus) != Counter({language: 6 for language in LANGUAGES}):
        raise ValueError("Corpus language counts must be six per language")
    if any(item.language not in LANGUAGES for item in corpus):
        raise ValueError("Corpus language must be en, hi, or mr")
    if len({item.text for item in corpus}) != len(corpus):
        raise ValueError("Corpus text must be unique")
    return corpus


def load_queries(path: Path) -> tuple[Query, ...]:
    records = _jsonl(path, {"query_id", "language", "text", "gold_passage_id"})
    queries = tuple(
        Query(
            query_id=record["query_id"],
            language=cast(Language, record["language"]),
            text=record["text"],
            gold_passage_id=record["gold_passage_id"],
        )
        for record in records
    )
    if tuple(item.query_id for item in queries) != EXPECTED_QUERY_IDS:
        raise ValueError("Query IDs or order differ from the frozen 12-query contract")
    if any(item.language not in LANGUAGES for item in queries):
        raise ValueError("Query language must be en, hi, or mr")
    if Counter(item.language for item in queries) != Counter({language: 4 for language in LANGUAGES}):
        raise ValueError("Query language counts must be four per language")
    if len({item.text for item in queries}) != len(queries):
        raise ValueError("Query text must be unique")
    return queries


def validate_dataset(corpus: Sequence[Passage], queries: Sequence[Query]) -> None:
    passages = {item.passage_id: item for item in corpus}
    if len(passages) != len(corpus):
        raise ValueError("Passage IDs must be unique")
    if len({item.query_id for item in queries}) != len(queries):
        raise ValueError("Query IDs must be unique")
    if len({item.gold_passage_id for item in queries}) != len(queries):
        raise ValueError("Each query must own a distinct gold passage")

    for query in queries:
        if query.gold_passage_id not in passages:
            raise ValueError(f"Query {query.query_id} references unknown gold passage")
        if passages[query.gold_passage_id].language != query.language:
            raise ValueError("Every query must have a same-language gold passage")
    queried = {query.gold_passage_id for query in queries}
    for language in LANGUAGES:
        unqueried = {
            item.passage_id for item in corpus if item.language == language and item.passage_id not in queried
        }
        if len(unqueried) != 2:
            raise ValueError(f"Language {language} must have exactly two unqueried distractors")
```

`Any` is used by the strict JSON parser. Task 9 adds `math` and `Mapping` only when their consumers are implemented, keeping the Task 8 lint gate clean.

- [ ] **Step 6: Run dataset tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: three tests pass with zero failures; Ruff reports no errors. No tokenizer or model package is imported.

- [ ] **Step 7: Freeze hashes and inspect exact dataset scope**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; paths=[Path("tests/fixtures/nim/embed_rerank/corpus.jsonl"),Path("tests/fixtures/nim/embed_rerank/queries.jsonl")]; [print(hashlib.sha256(p.read_bytes()).hexdigest(),p) for p in paths]'
git check-attr text whitespace -- tests/fixtures/nim/embed_rerank/corpus.jsonl tests/fixtures/nim/embed_rerank/queries.jsonl
git diff --check
git diff -- .gitattributes tests/fixtures/nim/embed_rerank/corpus.jsonl tests/fixtures/nim/embed_rerank/queries.jsonl packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: two stable SHA-256 values; both JSONL paths show `-text`; diff contains only the exact text above and scoped code/tests. Step 7 fixture generation and Step 10 live authorization must reuse these bytes and record multilingual review/limitations. Do not edit text to improve metric results after seeing live outcomes.

---

### Task 9: Implement deterministic dense ranking, source-mapped outcomes, and per-language metrics

**Files:**
- Modify: `packages/eval/p0_multilingual.py`
- Modify: `tests/test_p0_t05_multilingual.py`

**Interfaces:**
- Consumes: frozen `Passage`, `Query`, `DenseCandidate`; validated rerank entries with exact `index` and finite `logit` fields.
- Produces:

```python
def cosine(left: Sequence[float], right: Sequence[float]) -> float: ...


def rank_passages(
    query_vector: Sequence[float],
    passages: Sequence[Passage],
    passage_vectors: Mapping[str, Sequence[float]],
) -> list[DenseCandidate]: ...


def select_dense_candidates(
    ranking: Sequence[DenseCandidate], *, limit: int = 6
) -> list[DenseCandidate]: ...


def build_query_outcome(
    query: Query,
    full_ranking: Sequence[DenseCandidate],
    rerankings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]: ...


def summarize_language(
    outcomes: Sequence[Mapping[str, Any]], language: Language
) -> dict[str, Any]: ...


def summarize_all_languages(
    outcomes: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]: ...
```

- [ ] **Step 1: Add failing cosine, exact-tie, mixed-corpus, and gold-free selection tests**

Merge `DenseCandidate`, `Passage`, `Query`, `cosine`, `rank_passages`, and
`select_dense_candidates` into the existing `packages.eval.p0_multilingual` import, preserving isort and
avoiding duplicate names, then append:

```python
def test_cosine_is_finite_and_rejects_zero_or_mismatched_vectors():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    with pytest.raises(ValueError, match="zero norm"):
        cosine([0.0, 0.0], [1.0, 0.0])
    with pytest.raises(ValueError, match="same nonempty dimension"):
        cosine([1.0], [1.0, 0.0])
    with pytest.raises(ValueError, match="finite"):
        cosine([float("nan"), 0.0], [1.0, 0.0])


def test_dense_ranking_uses_full_mixed_corpus_and_stable_id_ties():
    passages = [
        Passage("p-b", "en", "b"),
        Passage("p-a", "hi", "a"),
        Passage("p-c", "mr", "c"),
    ]
    vectors = {"p-b": [1.0, 0.0], "p-a": [1.0, 0.0], "p-c": [0.0, 1.0]}

    ranking = rank_passages([1.0, 0.0], passages, vectors)

    assert [(item.passage_id, item.rank) for item in ranking] == [("p-a", 1), ("p-b", 2), ("p-c", 3)]
    assert [item.passage_id for item in select_dense_candidates(ranking, limit=2)] == ["p-a", "p-b"]


def test_candidate_selection_is_invariant_to_gold_relabeling():
    passages = [Passage(f"p-{index}", "en", str(index)) for index in range(8)]
    vectors = {item.passage_id: [float(8 - index), 1.0] for index, item in enumerate(passages)}
    ranking = rank_passages([1.0, 0.0], passages, vectors)

    selected = select_dense_candidates(ranking)
    first = build_query_outcome(
        Query("q", "en", "question", "p-0"), ranking, [{"index": i, "logit": float(6 - i)} for i in range(6)]
    )
    relabeled = build_query_outcome(
        Query("q", "en", "question", "p-7"), ranking, [{"index": i, "logit": float(6 - i)} for i in range(6)]
    )

    assert [item.passage_id for item in selected] == [f"p-{index}" for index in range(6)]
    assert first["dense_top_six"] == relabeled["dense_top_six"]
    assert first["reranked"] == relabeled["reranked"]
    assert first["gold_candidate_present"] is True
    assert relabeled["gold_candidate_present"] is False
```

`build_query_outcome` is intentionally imported in Step 2 before this test can pass; Step 1 therefore also establishes RED for missing outcome behavior.

- [ ] **Step 2: Add failing source-mapping and outcome tests**

Add `build_query_outcome` to the module import, then append:

```python
def _ranking(count=7):
    return [DenseCandidate(f"p-{index}", float(count - index), index + 1) for index in range(count)]


def _rerankings(count=6):
    return [{"index": index, "logit": float(count - index)} for index in range(count)]


def test_outcome_maps_rerank_indices_to_dense_candidates_without_gold_injection():
    query = Query("en-q01", "en", "question", "p-0")
    rerankings = [{"index": 2, "logit": 9.0}, {"index": 0, "logit": 8.0}] + [
        {"index": index, "logit": float(6 - index)} for index in (1, 3, 4, 5)
    ]

    outcome = build_query_outcome(query, _ranking(), rerankings)

    assert outcome["dense_gold_rank"] == 1
    assert outcome["dense_full_gold_rank"] == 1
    assert outcome["gold_candidate_present"] is True
    assert outcome["reranked"][0] == {
        "rank": 1, "passage_id": "p-2", "original_candidate_index": 2, "logit": 9.0
    }
    assert outcome["rerank_gold_rank"] == 2
    assert outcome["outcome"] == "incorrect"
    assert set(outcome) == {
        "query_id", "language", "text", "gold_passage_id", "dense_gold_rank",
        "dense_full_gold_rank", "dense_top_six", "gold_candidate_present", "reranked",
        "rerank_gold_rank", "outcome",
    }


def test_absent_gold_still_reranks_six_and_is_end_to_end_miss():
    outcome = build_query_outcome(
        Query("en-q02", "en", "question", "p-6"), _ranking(), _rerankings()
    )

    assert outcome["dense_full_gold_rank"] == 7
    assert outcome["dense_gold_rank"] is None
    assert outcome["gold_candidate_present"] is False
    assert len(outcome["reranked"]) == 6
    assert outcome["rerank_gold_rank"] is None
    assert outcome["outcome"] == "gold_not_retrieved"


def test_outcome_rejects_incomplete_duplicate_or_ascending_rerank_results():
    query = Query("en-q01", "en", "question", "p-0")
    with pytest.raises(ValueError, match="cover every candidate"):
        build_query_outcome(query, _ranking(), _rerankings()[:-1])
    with pytest.raises(ValueError, match="descending"):
        build_query_outcome(query, _ranking(), list(reversed(_rerankings())))
```

- [ ] **Step 3: Run ranking/outcome tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
```

Expected: collection fails because `cosine`, `rank_passages`, `select_dense_candidates`, and `build_query_outcome` are missing. Dataset tests remain unchanged.

- [ ] **Step 4: Implement cosine, full-corpus ranking, gold-free slicing, and outcome mapping**

Add `import math` after `import json` and change `from collections.abc import Sequence` to `from collections.abc import Mapping, Sequence`. Then append to `packages/eval/p0_multilingual.py`:

```python
def _vector(values: Sequence[float]) -> tuple[float, ...]:
    if isinstance(values, (str, bytes)) or not values:
        raise ValueError("Vectors must have the same nonempty dimension")
    result = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Vector components must be finite numbers")
        result.append(float(value))
    return tuple(result)


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    left_values = _vector(left)
    right_values = _vector(right)
    if len(left_values) != len(right_values):
        raise ValueError("Vectors must have the same nonempty dimension")
    left_norm = math.fsum(value * value for value in left_values)
    right_norm = math.fsum(value * value for value in right_values)
    if left_norm == 0.0 or right_norm == 0.0:
        raise ValueError("Cosine similarity is undefined for a zero norm vector")
    value = math.fsum(a * b for a, b in zip(left_values, right_values)) / math.sqrt(left_norm * right_norm)
    return max(-1.0, min(1.0, value))


def rank_passages(
    query_vector: Sequence[float],
    passages: Sequence[Passage],
    passage_vectors: Mapping[str, Sequence[float]],
) -> list[DenseCandidate]:
    passage_ids = [item.passage_id for item in passages]
    if not passage_ids or len(set(passage_ids)) != len(passage_ids):
        raise ValueError("Dense ranking requires unique passage IDs")
    if set(passage_vectors) != set(passage_ids):
        raise ValueError("Passage vectors must cover exactly the complete mixed corpus")
    scored = [
        DenseCandidate(item.passage_id, cosine(query_vector, passage_vectors[item.passage_id]), 0)
        for item in passages
    ]
    scored.sort(key=lambda item: (-item.score, item.passage_id))
    return [DenseCandidate(item.passage_id, item.score, rank) for rank, item in enumerate(scored, 1)]


def select_dense_candidates(
    ranking: Sequence[DenseCandidate], *, limit: int = 6
) -> list[DenseCandidate]:
    if type(limit) is not int or limit < 1:
        raise ValueError("Dense candidate limit must be a positive integer")
    return list(ranking[:limit])


def _checked_full_ranking(ranking: Sequence[DenseCandidate]) -> list[DenseCandidate]:
    if not ranking:
        raise ValueError("Full dense ranking must not be empty")
    result = list(ranking)
    if len({item.passage_id for item in result}) != len(result):
        raise ValueError("Full dense ranking passage IDs must be unique")
    for rank, item in enumerate(result, 1):
        if item.rank != rank or not math.isfinite(item.score):
            raise ValueError("Full dense ranking must have finite scores and contiguous ranks")
        if rank > 1:
            previous = result[rank - 2]
            if previous.score < item.score:
                raise ValueError("Full dense ranking must use descending scores")
            if previous.score == item.score and previous.passage_id > item.passage_id:
                raise ValueError("Full dense ranking must break exact ties by passage ID")
    return result


def _mapped_rerankings(
    candidates: Sequence[DenseCandidate], rerankings: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    if len(rerankings) != len(candidates) or not candidates:
        raise ValueError("Rerank results must cover every candidate exactly once")
    mapped = []
    seen = set()
    previous_logit = None
    for rank, entry in enumerate(rerankings, 1):
        if not isinstance(entry, Mapping) or set(entry) != {"index", "logit"}:
            raise ValueError("Rerank entries must contain exactly index and logit")
        index = entry["index"]
        logit = entry["logit"]
        if type(index) is not int or index not in range(len(candidates)) or index in seen:
            raise ValueError("Rerank results must cover every candidate exactly once")
        if isinstance(logit, bool) or not isinstance(logit, (int, float)) or not math.isfinite(logit):
            raise ValueError("Rerank logits must be finite numbers")
        if previous_logit is not None and previous_logit < logit:
            raise ValueError("Rerank results must use descending logit order")
        seen.add(index)
        previous_logit = logit
        mapped.append(
            {
                "rank": rank,
                "passage_id": candidates[index].passage_id,
                "original_candidate_index": index,
                "logit": float(logit),
            }
        )
    if seen != set(range(len(candidates))):
        raise ValueError("Rerank results must cover every candidate exactly once")
    return mapped


def build_query_outcome(
    query: Query,
    full_ranking: Sequence[DenseCandidate],
    rerankings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    ranking = _checked_full_ranking(full_ranking)
    candidates = select_dense_candidates(ranking)
    by_id = {item.passage_id: item for item in ranking}
    if query.gold_passage_id not in by_id:
        raise ValueError("Gold passage is absent from the full dense ranking")
    dense_full_gold_rank = by_id[query.gold_passage_id].rank
    gold_candidate_present = dense_full_gold_rank <= len(candidates)
    reranked = _mapped_rerankings(candidates, rerankings)
    rerank_gold_rank = next(
        (item["rank"] for item in reranked if item["passage_id"] == query.gold_passage_id), None
    )
    if not gold_candidate_present:
        outcome = "gold_not_retrieved"
    elif rerank_gold_rank == 1:
        outcome = "correct"
    else:
        outcome = "incorrect"
    return {
        "query_id": query.query_id,
        "language": query.language,
        "text": query.text,
        "gold_passage_id": query.gold_passage_id,
        "dense_gold_rank": dense_full_gold_rank if gold_candidate_present else None,
        "dense_full_gold_rank": dense_full_gold_rank,
        "dense_top_six": [
            {"rank": item.rank, "passage_id": item.passage_id, "score": item.score} for item in candidates
        ],
        "gold_candidate_present": gold_candidate_present,
        "reranked": reranked,
        "rerank_gold_rank": rerank_gold_rank,
        "outcome": outcome,
    }
```

- [ ] **Step 5: Run ranking/outcome tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: all current tests pass with zero failures; Ruff reports no errors. Relabeled gold changes labels only, never dense candidates or reranked source mapping.

- [ ] **Step 6: Add hand-calculated metric and zero-denominator tests**

Add `summarize_all_languages` and `summarize_language` to the module import, then append:

```python
def _metric_outcome(query_id, language, full_rank, rerank_rank):
    present = full_rank <= 6
    return {
        "query_id": query_id,
        "language": language,
        "dense_gold_rank": full_rank if present else None,
        "dense_full_gold_rank": full_rank,
        "gold_candidate_present": present,
        "rerank_gold_rank": rerank_rank if present else None,
        "outcome": "correct" if rerank_rank == 1 and present else "incorrect" if present else "gold_not_retrieved",
    }


def test_language_metrics_match_hand_calculation_including_absent_gold():
    outcomes = [
        _metric_outcome("en-q01", "en", 1, 1),
        _metric_outcome("en-q02", "en", 4, 2),
        _metric_outcome("en-q03", "en", 8, None),
        _metric_outcome("en-q04", "en", 2, 1),
    ]

    summary = summarize_language(outcomes, "en")

    assert summary == {
        "n": 4,
        "dense_recall_at_1": 0.25,
        "dense_recall_at_3": 0.5,
        "dense_recall_at_6": 0.75,
        "dense_mrr": 0.46875,
        "gold_candidate_coverage": 0.75,
        "conditional_rerank_n": 3,
        "conditional_rerank_top1_accuracy": pytest.approx(2 / 3),
        "conditional_rerank_mrr": pytest.approx(5 / 6),
        "end_to_end_recall_at_1": 0.5,
        "end_to_end_mrr": 0.625,
    }


def test_zero_conditional_denominator_is_null_and_all_languages_require_four():
    outcomes = [
        _metric_outcome(f"{language}-q{number:02d}", language, 6 + number, None)
        for language in ("en", "hi", "mr")
        for number in range(1, 5)
    ]

    summaries = summarize_all_languages(outcomes)

    assert set(summaries) == {"en", "hi", "mr"}
    for summary in summaries.values():
        assert summary["n"] == 4
        assert summary["dense_recall_at_6"] == 0.0
        assert summary["gold_candidate_coverage"] == 0.0
        assert summary["conditional_rerank_n"] == 0
        assert summary["conditional_rerank_top1_accuracy"] is None
        assert summary["conditional_rerank_mrr"] is None
        assert summary["end_to_end_recall_at_1"] == 0.0
        assert summary["end_to_end_mrr"] == 0.0

    with pytest.raises(ValueError, match="four queries"):
        summarize_all_languages(outcomes[:-1])
```

- [ ] **Step 7: Implement exact per-language metric formulas**

Append:

```python
def _metric_values(outcome: Mapping[str, Any]) -> tuple[int, bool, float, bool]:
    full_rank = outcome.get("dense_full_gold_rank")
    if type(full_rank) is not int or full_rank < 1:
        raise ValueError("dense_full_gold_rank must be a positive integer")
    present = outcome.get("gold_candidate_present")
    if type(present) is not bool or present != (full_rank <= 6):
        raise ValueError("Gold candidate presence must match dense full-corpus rank")
    dense_gold_rank = outcome.get("dense_gold_rank")
    if dense_gold_rank != (full_rank if present else None):
        raise ValueError("dense_gold_rank must be null outside dense top six")
    rerank_rank = outcome.get("rerank_gold_rank")
    if present and (type(rerank_rank) is not int or rerank_rank < 1):
        raise ValueError("Gold-present outcomes require a positive rerank rank")
    if not present and rerank_rank is not None:
        raise ValueError("Absent gold must have null rerank rank")
    expected = "gold_not_retrieved" if not present else "correct" if rerank_rank == 1 else "incorrect"
    if outcome.get("outcome") != expected:
        raise ValueError("Outcome label is inconsistent with candidate/rerank observations")
    reciprocal_rerank = 1.0 / rerank_rank if present else 0.0
    return full_rank, present, reciprocal_rerank, rerank_rank == 1 if present else False


def summarize_language(
    outcomes: Sequence[Mapping[str, Any]], language: Language
) -> dict[str, Any]:
    if language not in LANGUAGES:
        raise ValueError("Language must be en, hi, or mr")
    selected = [outcome for outcome in outcomes if outcome.get("language") == language]
    if not selected:
        raise ValueError(f"No outcomes for language {language}")
    values = [_metric_values(outcome) for outcome in selected]
    n = len(values)
    conditional = [value for value in values if value[1]]
    conditional_n = len(conditional)
    return {
        "n": n,
        "dense_recall_at_1": sum(value[0] <= 1 for value in values) / n,
        "dense_recall_at_3": sum(value[0] <= 3 for value in values) / n,
        "dense_recall_at_6": sum(value[0] <= 6 for value in values) / n,
        "dense_mrr": math.fsum(1.0 / value[0] for value in values) / n,
        "gold_candidate_coverage": sum(value[1] for value in values) / n,
        "conditional_rerank_n": conditional_n,
        "conditional_rerank_top1_accuracy": (
            sum(value[3] for value in conditional) / conditional_n if conditional_n else None
        ),
        "conditional_rerank_mrr": (
            math.fsum(value[2] for value in conditional) / conditional_n if conditional_n else None
        ),
        "end_to_end_recall_at_1": sum(value[3] for value in values) / n,
        "end_to_end_mrr": math.fsum(value[2] for value in values) / n,
    }


def summarize_all_languages(
    outcomes: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    if len({outcome.get("query_id") for outcome in outcomes}) != len(outcomes):
        raise ValueError("Outcome query IDs must be unique")
    for language in LANGUAGES:
        count = sum(outcome.get("language") == language for outcome in outcomes)
        if count != 4:
            raise ValueError(f"Language {language} must have exactly four queries")
    if len(outcomes) != 12:
        raise ValueError("Multilingual summary requires exactly 12 outcomes")
    return {language: summarize_language(outcomes, language) for language in LANGUAGES}
```

Dense MRR uses full-corpus rank. Conditional MRR excludes absent gold; end-to-end MRR includes it as zero. No probability or threshold transformation is applied to raw logits.

- [ ] **Step 8: Run complete multilingual, regression, and dependency checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_p0_t05_tokenizer.py
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py
git diff --check
```

Expected: all tests pass with zero failures; Ruff reports no errors. Hand-calculated values remain exactly `0.46875` dense MRR and `0.625` end-to-end MRR; zero conditional denominator remains `null`.

- [ ] **Step 9: Audit standard-library boundary and frozen-file hashes**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path; tree=ast.parse(Path("packages/eval/p0_multilingual.py").read_text(encoding="utf-8")); names={name.split(".")[0] for node in ast.walk(tree) if isinstance(node,(ast.Import,ast.ImportFrom)) for name in ([node.module] if isinstance(node,ast.ImportFrom) else [item.name for item in node.names])}; assert names <= {"json","math","collections","dataclasses","pathlib","typing","__future__"},names; print("PASS: standard-library-only imports",sorted(names))'
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; paths=[Path("tests/fixtures/nim/embed_rerank/corpus.jsonl"),Path("tests/fixtures/nim/embed_rerank/queries.jsonl")]; [print(hashlib.sha256(p.read_bytes()).hexdigest(),p) for p in paths]'
git diff --check
git status --short
```

Expected: import audit passes; hashes match Step 7 exactly; only scoped plan-approved files change. Any hash drift stops later fixture generation/live authorization until text and tests are reviewed again.

## Fragment verification checklist

- Exact text above satisfies SC-19 counts and SC-31 structural alignment/near misses; human multilingual review remains a live-authorization gate.
- Standard-library cosine, full mixed-corpus ranking, stable-ID ties, label-free selection, and complete source mapping satisfy SC-15 and SC-32.
- Exact per-query fields, six reranked records even without gold, and explicit three-way outcomes satisfy SC-33.
- Hand-calculated dense/conditional/end-to-end formulas and zero-denominator behavior satisfy SC-34 without a pooled replacement.
- No quality threshold, cross-lingual claim, significance claim, or P5 substitution is introduced; Step 9 reports retain SC-35 limitations.
- Fixture LF attributes and repeated hashes protect deterministic replay and cross-platform evidence.
- No fixture response generation, serial executor, CLI, evidence writer, live call, commit, push, or downstream task is introduced here.

---

### Task 10: Generate 31 stable fixtures and independently verify their requests and responses

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Create: `tests/fixtures/nim/embed_rerank/generate_fixtures.py`
- Create: `tests/fixtures/nim/embed_rerank/manifest.json`
- Create: `tests/fixtures/nim/embed_rerank/responses/*.json` (exactly 31)
- Create: `tests/test_p0_t05_fixtures.py`
- Modify: `.gitattributes`

**Interfaces:**
- Produces `PROBE_IDS: tuple[str, ...]` in `capabilities.py` for generator/executor use; independent verifier later defines its own copy.
- Produces offline tokenizer:

```python
class FixtureEmbedTokenizer:
    def raw_count(self, text: str) -> int: ...
    def templated_count(self, text: str, *, input_type: str) -> int: ...
    def repeat_unit(self) -> str: ...
    def metadata(self) -> dict[str, Any]: ...
```

- Fixture schema is exactly `schema_version`, `synthetic`, `probe_id`, `budget_slot`, `request`, `response`.
- Request is exactly `model`, `method`, `url`, `body`; response is exactly `status_code`, `headers`, `body`.

Stable IDs, in budget order:

```text
embed-batch-01, embed-batch-02, embed-batch-04, embed-batch-08, embed-batch-16, embed-batch-32,
embed-token-10240-none, embed-token-10241-none, embed-token-10241-end,
rerank-capacity-30, rerank-capacity-31,
quality-passages-01, quality-passages-02, quality-passages-03, quality-passages-04, quality-passages-05,
quality-queries-01, quality-queries-02, quality-queries-03,
quality-rerank-en-q01, quality-rerank-en-q02, quality-rerank-en-q03, quality-rerank-en-q04,
quality-rerank-hi-q01, quality-rerank-hi-q02, quality-rerank-hi-q03, quality-rerank-hi-q04,
quality-rerank-mr-q01, quality-rerank-mr-q02, quality-rerank-mr-q03, quality-rerank-mr-q04
```

- [ ] **Step 1: Write failing independent manifest, request, and response tests**

Create `tests/test_p0_t05_fixtures.py` with the following independent replay contract. It never imports or executes the generator.

```python
import hashlib
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PROBE_IDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    measure_embed_response,
)
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, load_contracts
from apps.api.nim_gateway.roles import RequestSpec, validate_rerank_response
from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
EXPECTED_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


def _load_fixtures():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    fixtures = {
        probe_id: json.loads((FIXTURES / entry["file"]).read_text(encoding="utf-8"))
        for probe_id, entry in manifest["fixtures"].items()
    }
    return manifest, fixtures


def _request(raw):
    body = raw["request"]["body"]
    role = "embed" if raw["request"]["model"] == EXPECTED_MODELS["embed"] else "rerank"
    return RequestSpec(role, raw["request"]["model"], raw["request"]["method"], raw["request"]["url"], body)


def _expected_requests(fixtures):
    contracts = load_contracts()
    tokenizer = FixtureEmbedTokenizer()
    expected = {}
    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0
    for size in (1, 2, 4, 8, 16, 32):
        batch = texts[offset : offset + size]
        offset += size
        expected[f"embed-batch-{size:02d}"] = build_embed_batch_request(
            contracts.for_role("embed"), batch, input_type="passage", truncate="NONE"
        )
    for target, suffix in ((10240, "10240-none"), (10241, "10241-none"), (10241, "10241-end")):
        text = build_boundary_text(
            tokenizer, target_hosted_tokens=target, input_type="passage", hosted_delta=1
        )
        expected[f"embed-token-{suffix}"] = build_embed_batch_request(
            contracts.for_role("embed"),
            [text],
            input_type="passage",
            truncate="END" if suffix.endswith("end") else "NONE",
        )
    for count in (30, 31):
        expected[f"rerank-capacity-{count}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            "contract capacity query",
            [f"capacity candidate {index:02d} unique text" for index in range(count)],
            truncate="NONE",
        )

    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    passage_vectors = {}
    offset = 0
    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = corpus[offset : offset + size]
        offset += size
        probe_id = f"quality-passages-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="passage",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            passage_vectors[batch[entry["index"]].passage_id] = entry["embedding"]

    query_vectors = {}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        probe_id = f"quality-queries-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="query",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            query_vectors[batch[entry["index"]].query_id] = entry["embedding"]

    for query in queries:
        ranking = rank_passages(query_vectors[query.query_id], corpus, passage_vectors)
        candidates = select_dense_candidates(ranking)
        passages = {item.passage_id: item for item in corpus}
        expected[f"quality-rerank-{query.query_id}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            query.text,
            [passages[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
    assert tuple(expected) == EXPECTED_IDS
    return expected


def test_manifest_hashes_counts_and_schemas_are_exact():
    manifest, fixtures = _load_fixtures()
    assert PROBE_IDS == EXPECTED_IDS
    assert manifest["schema_version"] == 1
    assert manifest["synthetic"] is True
    assert manifest["counts"] == {"calls": 31, "passages": 18, "queries": 12}
    assert tuple(manifest["probe_ids"]) == EXPECTED_IDS
    assert tuple(manifest["fixtures"]) == EXPECTED_IDS
    assert manifest["corpus_sha256"] == hashlib.sha256((FIXTURES / "corpus.jsonl").read_bytes()).hexdigest()
    assert manifest["queries_sha256"] == hashlib.sha256((FIXTURES / "queries.jsonl").read_bytes()).hexdigest()
    assert manifest["tokenizer"] == {
        "kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"
    }
    assert {path.name for path in (FIXTURES / "responses").glob("*.json")} == {
        f"{probe_id}.json" for probe_id in EXPECTED_IDS
    }

    for slot, probe_id in enumerate(EXPECTED_IDS, 1):
        entry = manifest["fixtures"][probe_id]
        assert entry["file"] == f"responses/{probe_id}.json"
        raw = (FIXTURES / entry["file"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert b"\r" not in raw and raw.endswith(b"\n")
        fixture = fixtures[probe_id]
        assert set(fixture) == {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
        assert fixture["schema_version"] == 1 and fixture["synthetic"] is True
        assert fixture["probe_id"] == probe_id and fixture["budget_slot"] == slot
        assert set(fixture["request"]) == {"model", "method", "url", "body"}
        assert set(fixture["response"]) == {"status_code", "headers", "body"}


def test_every_fixture_request_matches_independently_rebuilt_gold_free_contract():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)

    for probe_id in EXPECTED_IDS:
        actual = _request(fixtures[probe_id])
        assert actual == expected[probe_id], probe_id


def test_embed_usage_indices_dimensions_and_token_rejection_are_deterministic():
    _, fixtures = _load_fixtures()
    tokenizer = FixtureEmbedTokenizer()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith("embed-"):
            continue
        fixture = fixtures[probe_id]
        request = _request(fixture)
        response = fixture["response"]
        if probe_id == "embed-token-10241-none":
            assert response["status_code"] == 413
            assert response["body"] == {
                "error": {"message": "Synthetic anticipated token-limit rejection", "type": "invalid_request_error"}
            }
            continue
        assert response["status_code"] == 200
        count = len(request.body["input"])
        measurement = measure_embed_response(response["body"], expected_count=count, expected_dimension=None)
        assert measurement.dimensions == 2
        assert measurement.in_input_order is (count == 1)
        input_type = request.body["input_type"]
        if probe_id == "embed-token-10241-end":
            assert tokenizer.templated_count(request.body["input"][0], input_type=input_type) + 1 == 10241
            assert response["body"]["usage"]["total_tokens"] == 10240
        else:
            calibrate_hosted_delta(
                tokenizer,
                request.body["input"],
                input_type=input_type,
                usage=response["body"]["usage"],
                known_delta=None if probe_id == "embed-batch-01" else 1,
            )


def test_rerank_capacity_and_quality_rankings_are_complete_and_ordered():
    _, fixtures = _load_fixtures()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith(("rerank-", "quality-rerank-")):
            continue
        request = _request(fixtures[probe_id])
        count = len(request.body["passages"])
        response = fixtures[probe_id]["response"]
        assert response["status_code"] == 200
        validated = validate_rerank_response(response["body"], expected_count=count)
        assert len(validated.data["rankings"]) == count
        assert {entry["index"] for entry in validated.data["rankings"]} == set(range(count))
```

- [ ] **Step 2: Run fixture tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
```

Expected: collection fails because `PROBE_IDS` and `FixtureEmbedTokenizer` do not exist. No fixture generation or network occurs during test collection.

- [ ] **Step 3: Add stable IDs and the offline tokenizer implementation**

Append to `apps/api/nim_gateway/capabilities.py`:

```python
PROBE_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


class FixtureEmbedTokenizer:
    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        return len(text.split())

    def templated_count(self, text: str, *, input_type: str) -> int:
        _input_type(input_type)
        return self.raw_count(text) + 2

    def repeat_unit(self) -> str:
        return "token"

    def metadata(self) -> dict[str, Any]:
        return {"kind": "fixture_whitespace", "template_overhead": 2, "repeat_unit": "token"}
```

Run the RED command again. Expected: manifest/file assertions now fail because `manifest.json` and response files are absent, proving the generator is still required.

- [ ] **Step 4: Implement deterministic generator**

Create `tests/fixtures/nim/embed_rerank/generate_fixtures.py`:

```python
import hashlib
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PROBE_IDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.roles import RequestSpec
from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    validate_dataset,
)

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "tests" / "fixtures" / "nim" / "embed_rerank"
UNIT_VECTORS = (
    (1.0, 0.0), (0.94, 0.342), (0.766, 0.643), (0.5, 0.866), (0.174, 0.985), (-0.174, 0.985),
    (-0.5, 0.866), (-0.766, 0.643), (-0.94, 0.342), (-1.0, 0.0), (-0.94, -0.342), (-0.766, -0.643),
    (-0.5, -0.866), (-0.174, -0.985), (0.174, -0.985), (0.5, -0.866), (0.766, -0.643), (0.94, -0.342),
)


def _write_json(path, value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload.encode("utf-8"))


def _request_dict(request: RequestSpec):
    return {"model": request.model, "method": request.method, "url": request.url, "body": request.body}


def _usage(tokenizer, texts, input_type, total=None):
    if total is None:
        total = sum(tokenizer.templated_count(text, input_type=input_type) + 1 for text in texts)
    return {"prompt_tokens": total, "total_tokens": total}


def _embed_body(model, vectors, usage):
    return {
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": list(vectors[index])}
            for index in reversed(range(len(vectors)))
        ],
        "usage": usage,
    }


def _rerank_body(model, count, order=None):
    order = list(reversed(range(count))) if order is None else list(order)
    logits = (4.5, 3.5, 2.5, 1.5, 0.5, -0.5) if len(order) == 6 else None
    rankings = []
    for position, index in enumerate(order):
        logit = logits[position] if logits is not None else float(count - position)
        rankings.append({"index": index, "logit": logit})
    return {"model": model, "rankings": rankings}


def main():
    assert len(PROBE_IDS) == 31 and len(set(PROBE_IDS)) == 31
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    rerank_contract = contracts.for_role("rerank")
    tokenizer = FixtureEmbedTokenizer()
    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    validate_dataset(corpus, queries)
    fixtures = {}

    def add(probe_id, request, body, status=200):
        assert probe_id not in fixtures
        fixtures[probe_id] = {
            "schema_version": 1,
            "synthetic": True,
            "probe_id": probe_id,
            "budget_slot": len(fixtures) + 1,
            "request": _request_dict(request),
            "response": {
                "status_code": status,
                "headers": {"content-type": "application/json", "x-request-id": f"fixture-{probe_id}"},
                "body": body,
            },
        }

    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0
    for size in (1, 2, 4, 8, 16, 32):
        batch = texts[offset : offset + size]
        offset += size
        probe_id = f"embed-batch-{size:02d}"
        request = build_embed_batch_request(embed_contract, batch, input_type="passage", truncate="NONE")
        vectors = [(float(offset - size + index + 1), 1.0) for index in range(size)]
        add(probe_id, request, _embed_body(request.model, vectors, _usage(tokenizer, batch, "passage")))

    boundary_requests = {}
    for target, suffix in ((10240, "10240-none"), (10241, "10241-none"), (10241, "10241-end")):
        text = build_boundary_text(tokenizer, target_hosted_tokens=target, input_type="passage", hosted_delta=1)
        probe_id = f"embed-token-{suffix}"
        request = build_embed_batch_request(
            embed_contract, [text], input_type="passage", truncate="END" if suffix.endswith("end") else "NONE"
        )
        boundary_requests[probe_id] = (request, text)
    request, text = boundary_requests["embed-token-10240-none"]
    add(
        "embed-token-10240-none",
        request,
        _embed_body(request.model, [(0.25, 0.75)], _usage(tokenizer, [text], "passage")),
    )
    request, text = boundary_requests["embed-token-10241-none"]
    error = {"error": {"message": "Synthetic anticipated token-limit rejection", "type": "invalid_request_error"}}
    add("embed-token-10241-none", request, error, status=413)
    request, text = boundary_requests["embed-token-10241-end"]
    add(
        "embed-token-10241-end",
        request,
        _embed_body(request.model, [(0.5, 0.5)], _usage(tokenizer, [text], "passage", total=10240)),
    )

    for count in (30, 31):
        request = build_rerank_candidates_request(
            rerank_contract,
            "contract capacity query",
            [f"capacity candidate {index:02d} unique text" for index in range(count)],
            truncate="NONE",
        )
        add(f"rerank-capacity-{count}", request, _rerank_body(request.model, count))

    passage_vectors = {}
    offset = 0
    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = corpus[offset : offset + size]
        vectors = UNIT_VECTORS[offset : offset + size]
        offset += size
        texts = [item.text for item in batch]
        request = build_embed_batch_request(embed_contract, texts, input_type="passage", truncate="NONE")
        for item, vector in zip(batch, vectors):
            passage_vectors[item.passage_id] = vector
        add(
            f"quality-passages-{number:02d}",
            request,
            _embed_body(request.model, vectors, _usage(tokenizer, texts, "passage")),
        )

    query_vectors = {}
    offsets = {1: 0, 2: 2, 3: 7, 4: 9}
    passages_by_id = {item.passage_id: item for item in corpus}
    passage_positions = {item.passage_id: index for index, item in enumerate(corpus)}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        texts = [item.text for item in batch]
        request = build_embed_batch_request(embed_contract, texts, input_type="query", truncate="NONE")
        vectors = []
        for query in batch:
            local_number = int(query.query_id[-2:])
            position = passage_positions[query.gold_passage_id]
            vector = UNIT_VECTORS[(position + offsets[local_number]) % len(UNIT_VECTORS)]
            query_vectors[query.query_id] = vector
            vectors.append(vector)
        add(
            f"quality-queries-{number:02d}",
            request,
            _embed_body(request.model, vectors, _usage(tokenizer, texts, "query")),
        )

    for query in queries:
        ranking = rank_passages(query_vectors[query.query_id], corpus, passage_vectors)
        candidates = select_dense_candidates(ranking)
        passages = [passages_by_id[item.passage_id].text for item in candidates]
        request = build_rerank_candidates_request(rerank_contract, query.text, passages, truncate="NONE")
        body = _rerank_body(request.model, 6, order=(2, 0, 4, 1, 5, 3))
        add(f"quality-rerank-{query.query_id}", request, body)

    assert tuple(fixtures) == PROBE_IDS
    manifest = {
        "schema_version": 1,
        "synthetic": True,
        "counts": {"calls": 31, "passages": 18, "queries": 12},
        "probe_ids": list(PROBE_IDS),
        "fixtures": {},
        "corpus_sha256": hashlib.sha256((FIXTURES / "corpus.jsonl").read_bytes()).hexdigest(),
        "queries_sha256": hashlib.sha256((FIXTURES / "queries.jsonl").read_bytes()).hexdigest(),
        "tokenizer": {**tokenizer.metadata(), "hosted_delta": 1},
    }
    for probe_id, fixture in fixtures.items():
        path = FIXTURES / "responses" / f"{probe_id}.json"
        _write_json(path, fixture)
        manifest["fixtures"][probe_id] = {
            "file": f"responses/{probe_id}.json",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    _write_json(FIXTURES / "manifest.json", manifest)
    actual_files = {path.name for path in (FIXTURES / "responses").glob("*.json")}
    assert actual_files == {f"{probe_id}.json" for probe_id in PROBE_IDS}
    print("Generated 31 deterministic synthetic embed/rerank fixtures; zero hosted calls.")


if __name__ == "__main__":
    main()
```

The first boundary response uses the exact 10,240-token usage from `_usage`; the END response alone overrides usage to 10,240 to represent truncation of the calibrated 10,241-token input. Generator insertion order is deterministic and preserves manifest budget order; `_request_key` separately sorts keys only for canonical request comparison.

- [ ] **Step 5: Preserve JSON bytes and run the generator explicitly**

Append to `.gitattributes` before staging generated files:

```gitattributes
tests/fixtures/nim/embed_rerank/*.json -text whitespace=cr-at-eol,-blank-at-eof
tests/fixtures/nim/embed_rerank/responses/*.json -text whitespace=cr-at-eol,-blank-at-eof
```

Run once from repository root:

```bash
conda run -n cv python -m tests.fixtures.nim.embed_rerank.generate_fixtures
```

Expected: `Generated 31 deterministic synthetic embed/rerank fixtures; zero hosted calls.` Exactly 31 response JSON files and one manifest are created. Routine pytest did not run the generator.

- [ ] **Step 6: Run independent fixture tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/fixtures/nim/embed_rerank/generate_fixtures.py tests/test_p0_t05_fixtures.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Independent request reconstruction uses no query gold labels when selecting rerank candidates.

- [ ] **Step 7: Prove deterministic regeneration and immutable input hashes**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); names=["manifest.json","corpus.jsonl","queries.jsonl"]; print({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})'
conda run -n cv python -m tests.fixtures.nim.embed_rerank.generate_fixtures
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); names=["manifest.json","corpus.jsonl","queries.jsonl"]; print({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})'
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
git diff --check
```

Expected: corresponding hashes are identical before/after regeneration; corpus/query hashes remain equal to Step 8 values; tests still pass. Any drift stops execution for review rather than being accepted as updated evidence.

---

### Task 11: Add hash-verifying exact-match fixture sender and drift tests

**Files:**
- Create: `apps/api/probe_model_capabilities.py`
- Modify: `tests/test_p0_t05_fixtures.py`

**Interfaces:**
- Produces:

```python
class FixtureMismatch(ValueError): ...


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None: ...
    def send(self, request: RequestSpec) -> TransportResponse: ...
```

Initialization validates manifest shape/order, all SHA-256 values, frozen input hashes, fixture schemas, model/method/routes, response headers, and unique canonical requests. `send` requires exact request equality and returns a deep copy; no fuzzy matching or fallback response exists.

- [ ] **Step 1: Add failing full-replay and drift-rejection tests**

Add `import pytest`, `from dataclasses import replace`, and `from apps.api.probe_model_capabilities import FixtureMismatch, ProbeFixtureSender` to the test imports, preserving isort order. Append:

```python
def test_fixture_sender_replays_all_31_exact_requests():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)
    sender = ProbeFixtureSender(FIXTURES)
    responses = []

    for probe_id in EXPECTED_IDS:
        response = sender.send(expected[probe_id])
        raw = fixtures[probe_id]["response"]
        assert response.status_code == raw["status_code"]
        assert response.headers == raw["headers"]
        assert response.body == raw["body"]
        responses.append(response)

    assert len(responses) == 31


def test_fixture_sender_rejects_body_route_model_and_role_drift():
    _, fixtures = _load_fixtures()
    request = _expected_requests(fixtures)["embed-batch-01"]

    changed_body = dict(request.body)
    changed_body["input"] = ["drifted input"]
    with pytest.raises(FixtureMismatch, match="exactly matches"):
        ProbeFixtureSender(FIXTURES).send(replace(request, body=changed_body))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, url="https://example.invalid/embeddings"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, role="rerank"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, model=EXPECTED_MODELS["rerank"]))


def test_fixture_sender_rejects_response_hash_drift_before_send(tmp_path):
    import shutil

    copied = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, copied)
    path = copied / "responses" / "embed-batch-01.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    fixture["response"]["body"]["data"][0]["embedding"][0] = 999.0
    path.write_bytes((json.dumps(fixture, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    with pytest.raises(ValueError, match="sha256"):
        ProbeFixtureSender(copied)
```

The `shutil` import is local to keep it adjacent to the only filesystem-copy test. No source fixture is modified.

- [ ] **Step 2: Run sender tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py
```

Expected: collection fails because `apps.api.probe_model_capabilities` and its fixture sender do not exist. Existing 31 fixture files remain untouched.

- [ ] **Step 3: Implement strict JSON, manifest validation, canonical request index, and exact sender**

Create `apps/api/probe_model_capabilities.py`:

```python
import copy
import hashlib
import json
import re
from pathlib import Path

from apps.api.nim_gateway.capabilities import PROBE_IDS
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, TransportResponse

MANIFEST_KEYS = {
    "schema_version", "synthetic", "counts", "probe_ids", "fixtures",
    "corpus_sha256", "queries_sha256", "tokenizer",
}
FIXTURE_TOKENIZER = {"kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"}


class FixtureMismatch(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _read_json(path):
    raw = Path(path).read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError(f"Fixture must use UTF-8 LF bytes with final LF: {path.name}")
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant), raw


def _request_key(model, method, url, body):
    value = {"model": model, "method": method, "url": url, "body": body}
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _check_request(request):
    if (
        request.role not in {"embed", "rerank"}
        or request.model != EXPECTED_MODELS[request.role]
        or request.method != "POST"
        or request.url != EXPECTED_ROUTES[request.role]
        or not isinstance(request.body, dict)
        or request.body.get("model") != request.model
    ):
        raise FixtureMismatch("Request differs from the synthetic role/model/route contract")
    return _request_key(request.model, request.method, request.url, request.body)


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None:
        self._root = Path(fixture_dir)
        manifest, _ = _read_json(self._root / "manifest.json")
        if set(manifest) != MANIFEST_KEYS or manifest["schema_version"] != 1 or manifest["synthetic"] is not True:
            raise ValueError("Fixture manifest schema differs from P0-T05 contract")
        if manifest["counts"] != {"calls": 31, "passages": 18, "queries": 12}:
            raise ValueError("Fixture manifest counts differ from 31/18/12")
        if tuple(manifest["probe_ids"]) != PROBE_IDS or tuple(manifest["fixtures"]) != PROBE_IDS:
            raise ValueError("Fixture manifest probe IDs or order differ from stable budget")
        if manifest["tokenizer"] != FIXTURE_TOKENIZER:
            raise ValueError("Fixture tokenizer metadata differs from whitespace/delta contract")
        for name, key in (("corpus.jsonl", "corpus_sha256"), ("queries.jsonl", "queries_sha256")):
            digest = hashlib.sha256((self._root / name).read_bytes()).hexdigest()
            if manifest[key] != digest:
                raise ValueError(f"Frozen input sha256 mismatch: {name}")

        self._fixtures = {}
        for slot, probe_id in enumerate(PROBE_IDS, 1):
            entry = manifest["fixtures"][probe_id]
            if set(entry) != {"file", "sha256"} or entry["file"] != f"responses/{probe_id}.json":
                raise ValueError(f"Fixture manifest path mismatch: {probe_id}")
            if not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
                raise ValueError(f"Fixture sha256 must be lowercase hex: {probe_id}")
            fixture, raw = _read_json(self._root / entry["file"])
            if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                raise ValueError(f"Fixture response sha256 mismatch: {probe_id}")
            expected_keys = {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
            if set(fixture) != expected_keys or fixture["schema_version"] != 1 or fixture["synthetic"] is not True:
                raise ValueError(f"Fixture schema mismatch: {probe_id}")
            if fixture["probe_id"] != probe_id or fixture["budget_slot"] != slot:
                raise ValueError(f"Fixture identity/budget mismatch: {probe_id}")
            raw_request = fixture["request"]
            if set(raw_request) != {"model", "method", "url", "body"}:
                raise ValueError(f"Fixture request schema mismatch: {probe_id}")
            role = "embed" if raw_request["model"] == EXPECTED_MODELS["embed"] else "rerank"
            request = RequestSpec(role=role, **raw_request)
            try:
                key = _check_request(request)
            except FixtureMismatch as exc:
                raise ValueError(f"Fixture request contract mismatch: {probe_id}") from exc
            if key in self._fixtures:
                raise ValueError(f"Duplicate canonical fixture request: {probe_id}")
            response = fixture["response"]
            if set(response) != {"status_code", "headers", "body"}:
                raise ValueError(f"Fixture response schema mismatch: {probe_id}")
            status = response["status_code"]
            headers = response["headers"]
            if type(status) is not int or not 100 <= status <= 599:
                raise ValueError(f"Fixture response status mismatch: {probe_id}")
            if not isinstance(headers, dict) or any(
                not isinstance(key, str) or key.lower() not in ALLOWED_RESPONSE_HEADERS or not isinstance(value, str)
                for key, value in headers.items()
            ):
                raise ValueError(f"Fixture response headers are not allowlisted strings: {probe_id}")
            self._fixtures[key] = TransportResponse(status, dict(headers), response["body"])

    def send(self, request: RequestSpec) -> TransportResponse:
        key = _check_request(request)
        if key not in self._fixtures:
            raise FixtureMismatch("No synthetic fixture exactly matches request model/method/route/body")
        response = self._fixtures[key]
        return TransportResponse(response.status_code, dict(response.headers), copy.deepcopy(response.body))
```

No sender method imports settings, reads environment variables, sleeps, or opens sockets. Response bodies are strict parsed JSON and detached from callers.

- [ ] **Step 4: Run replay, drift, and regression tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check apps/api/probe_model_capabilities.py tests/test_p0_t05_fixtures.py
conda run -n cv python -m pytest -q tests/test_nim_transport.py tests/test_nim_fixtures.py tests/test_nim_roles.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; all 31 responses replay exactly; changed body/route/model/role and response hashes are rejected before use.

- [ ] **Step 5: Verify offline safety, byte scope, and no generator side effects**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; root=Path("tests/fixtures/nim/embed_rerank"); before=hashlib.sha256((root/"manifest.json").read_bytes()).hexdigest(); import tests.test_p0_t05_fixtures; after=hashlib.sha256((root/"manifest.json").read_bytes()).hexdigest(); assert before==after; print("PASS: test import does not execute generator")'
git check-attr text whitespace -- tests/fixtures/nim/embed_rerank/manifest.json tests/fixtures/nim/embed_rerank/responses/embed-batch-01.json
git diff --check
git status --short
```

Expected: manifest hash unchanged by test import; JSON files show `-text`; only scoped files change. No socket unblocking, sleep, environment credential, live output, or proof report exists in fixture sender/generator.

## Fragment verification checklist

- Thirty-one stable IDs and exact fixture/live-slot mapping support SC-16, SC-17, SC-18, and SC-24 through SC-29 without counting fixture calls as hosted observations.
- Reversed indices, two-dimensional strict responses, 413 token rejection, END usage, rerank 30/31, and complete six-candidate responses exercise validators rather than HTTP status alone.
- Quality request reconstruction uses dense vectors and label-free selection; fixture generator never consults gold when choosing dense candidates, satisfying SC-32 replay semantics.
- Manifest and corpus/query hashes, exact request matching, duplicate-request rejection, and tamper tests provide deterministic replay and drift failure for SC-23 and SC-38.
- Offline sender performs no pacing sleep or hosted call and writes no live evidence, supporting SC-40.
- JSON/JSONL `-text` rules and byte writes prevent Windows/Linux fixture-hash drift.
- No serial executor, CLI, report writer, independent live verifier, live call, commit, push, or downstream task is introduced here.

---

### Task 12: Implement budgeted serial `ProbeExecutor` and immutable attempt results

**Files:**
- Modify: `apps/api/probe_model_capabilities.py`
- Create: `tests/test_p0_t05_probe.py`

**Interfaces:**
- Consumes: `RequestSpec`, `Sender`, `TransportResponse`, `TransportFailure`, strict measurement
  functions, `PROBE_IDS`, `FixtureMismatch`.
- Produces exact `ProbeResult`, `ProbeExecutor`, `ContractState`, `QualityState`, `ProcedureOutcome`,
  and `ProcedureStopped` types from the locked file map.
- `ProbeResult.to_dict()` emits exactly: `schema_version`, `task`, `reason`, `probe_id`, `budget_slot`,
  `sequence`, `outcome`, `started_at`, `latency_ms`, `request`, `status_code`, `response_headers`,
  `response_body`, `validation`, `error`, `stop_after`, `retry_count`, `fallback_executed`.

- [ ] **Step 1: Write failing budget, ordering, pacing, and stop-policy tests**

Create `tests/test_p0_t05_probe.py`:

```python
import json

import pytest

from apps.api.nim_gateway.capabilities import (
    MIN_LIVE_START_INTERVAL_SECONDS,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.transport import TransportFailure, TransportResponse
from apps.api.probe_model_capabilities import ProbeExecutor


class StubSender:
    def __init__(self, *responses):
        self._responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _embed_request(count=1):
    return build_embed_batch_request(
        load_contracts().for_role("embed"),
        [f"probe input {index}" for index in range(count)],
        input_type="passage",
        truncate="NONE",
    )


def _rerank_request(count=30):
    return build_rerank_candidates_request(
        load_contracts().for_role("rerank"),
        "probe query",
        [f"candidate {index}" for index in range(count)],
        truncate="NONE",
    )


def _embed_response(count=1, *, status=200, dimensions=2, total=None):
    body = {
        "model": "nvidia/nemotron-3.5-embed-8b",
        "data": [
            {"index": index, "embedding": [float(index + 1)] * dimensions}
            for index in range(count)
        ],
        "usage": {"total_tokens": total if total is not None else count * 4},
    }
    return TransportResponse(status, {"content-type": "application/json"}, body)


def _rerank_response(count=30, *, status=200):
    body = {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "rankings": [{"index": index, "logit": float(count - index)} for index in range(count)],
    }
    return TransportResponse(status, {"content-type": "application/json"}, body)


def test_call_validation_and_terminal_stop_happen_before_transport():
    sender = StubSender(_embed_response())
    executor = ProbeExecutor(sender, live=False)

    with pytest.raises(ValueError, match="budget slot"):
        executor.call("embed-batch-01", 0, _embed_request(), kind="embed", expected_count=1)
    with pytest.raises(ValueError, match="stable probe ID"):
        executor.call("embed-batch-02", 1, _embed_request(), kind="embed", expected_count=1)
    with pytest.raises(ValueError, match="positive"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=0)
    with pytest.raises(ValueError, match="kind"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="rerank", expected_count=1)
    assert sender.requests == []
    assert executor.results == ()


def test_optional_slot_gap_preserves_budget_and_contiguous_attempt_sequence():
    sender = StubSender(_rerank_response(30), _embed_response(4))
    executor = ProbeExecutor(sender, live=False)

    first = executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    second = executor.call(
        "quality-passages-01", 12, _embed_request(4), kind="embed", expected_count=4
    )

    assert (first.sequence, first.budget_slot) == (1, 10)
    assert (second.sequence, second.budget_slot) == (2, 12)
    assert first.outcome == second.outcome == "passed"
    assert first.to_dict()["retry_count"] == 0
    assert first.to_dict()["fallback_executed"] is False


def test_live_send_starts_are_at_least_1_6_seconds_apart():
    now = [10.0]
    sleeps = []

    def sleep(duration):
        sleeps.append(duration)
        now[0] += duration

    sender = StubSender(_rerank_response(30), _rerank_response(31))
    executor = ProbeExecutor(
        sender,
        live=True,
        monotonic_clock=lambda: now[0],
        sleep=sleep,
    )
    executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    executor.call("rerank-capacity-31", 11, _rerank_request(31), kind="rerank", expected_count=31)

    assert sleeps == [MIN_LIVE_START_INTERVAL_SECONDS]
    assert now[0] - 10.0 >= 1.6
    assert len(sender.requests) == 2


def test_offline_replay_never_sleeps():
    def forbidden_sleep(_):
        raise AssertionError("Offline replay must not sleep")

    sender = StubSender(_rerank_response(30), _rerank_response(31))
    executor = ProbeExecutor(sender, live=False, sleep=forbidden_sleep)
    executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    executor.call("rerank-capacity-31", 11, _rerank_request(31), kind="rerank", expected_count=31)
    assert len(sender.requests) == 2


@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_and_rate_limit_statuses_stop_all_later_calls(status):
    persisted = []
    sender = StubSender(_embed_response(status=status), _embed_response())
    executor = ProbeExecutor(sender, live=False, on_result=persisted.append)

    result = executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)

    assert result.outcome == "failed"
    assert result.stop_after is True
    assert result.sequence == 1
    assert persisted == [result]
    with pytest.raises(RuntimeError, match="stopped"):
        executor.call("embed-batch-02", 2, _embed_request(2), kind="embed", expected_count=2)
    assert len(sender.requests) == 1
    assert len(executor.results) == 1


def test_anticipated_status_requires_explicit_probe_context():
    allowed = ProbeExecutor(StubSender(_embed_response(status=413)), live=False)
    result = allowed.call(
        "embed-token-10241-none",
        8,
        _embed_request(),
        kind="embed",
        expected_count=1,
        anticipated_statuses=frozenset({400, 413, 422}),
    )
    assert result.outcome == "anticipated_rejection"
    assert result.stop_after is False

    denied_sender = StubSender(_embed_response(status=413))
    denied = ProbeExecutor(denied_sender, live=False)
    with pytest.raises(ValueError, match="anticipated probe context"):
        denied.call(
            "embed-token-10240-none",
            7,
            _embed_request(),
            kind="embed",
            expected_count=1,
            anticipated_statuses=frozenset({400, 413, 422}),
        )
    assert denied_sender.requests == []
    result = denied.call("embed-token-10240-none", 7, _embed_request(), kind="embed", expected_count=1)
    assert result.outcome == "failed"
    assert result.stop_after is True


def test_transport_failure_is_persisted_and_recursively_redacted():
    sender = StubSender(
        TransportFailure(
            "timeout",
            "Bearer fixture-secret",
            body={"authorization": "fixture-secret", "nested": [{"message": "Bearer fixture-secret"}]},
        )
    )
    executor = ProbeExecutor(sender, live=False, secrets=("fixture-secret",))
    result = executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)

    assert result.outcome == "failed"
    assert result.error["kind"] == "timeout"
    serialized = json.dumps(result.to_dict())
    assert "fixture-secret" not in serialized
    assert "Bearer [REDACTED]" in serialized


def test_successful_overlimit_response_is_contract_contradiction_and_stops():
    executor = ProbeExecutor(StubSender(_embed_response(total=10241)), live=False)
    result = executor.call(
        "embed-token-10241-none",
        8,
        _embed_request(),
        kind="embed",
        expected_count=1,
        anticipated_statuses=frozenset({400, 413, 422}),
        stop_on_success=True,
    )

    assert result.outcome == "failed"
    assert result.error["kind"] == "contract_contradiction"
    assert result.measurement is not None
    assert result.stop_after is True


def test_live_embed_requires_and_enforces_4096_dimensions():
    sender = StubSender(_embed_response(dimensions=2))
    executor = ProbeExecutor(sender, live=True)
    with pytest.raises(ValueError, match="4096"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)
    assert sender.requests == []

    result = executor.call(
        "embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1, expected_dimension=4096
    )
    assert result.outcome == "failed"
    assert result.error["kind"] == "response_validation"
    assert len(sender.requests) == 1
```

- [ ] **Step 2: Run executor tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_probe.py
```

Expected: collection fails because `ProbeExecutor` does not exist. Existing fixture sender tests are not modified.

- [ ] **Step 3: Add executor imports, attempt/result state types, and serialization**

Replace the import section of `apps/api/probe_model_capabilities.py` with this Task 12 import set.
It retains Task 11 fixture-sender dependencies and adds only executor dependencies in isort order;
Task 13 adds orchestration imports when their code is introduced:

```python
import copy
import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from apps.api.nim_gateway.capabilities import (
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PROBE_IDS,
    EmbeddingMeasurement,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
)
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES
from apps.api.nim_gateway.roles import RequestSpec, ResponseValidationError, ValidatedResponse
from apps.api.nim_gateway.transport import (
    ALLOWED_RESPONSE_HEADERS,
    Sender,
    TransportFailure,
    TransportResponse,
)
from apps.api.observability import redact
```

Tokenizer loading remains CLI work for Task 17; this module has no tokenizer-loader import before then.

Append:

```python
ProbeOutcome = Literal["passed", "anticipated_rejection", "failed"]


@dataclass(frozen=True)
class ProbeResult:
    probe_id: str
    budget_slot: int
    sequence: int
    request: RequestSpec
    started_at: str
    latency_ms: float
    status_code: int | None
    response_headers: dict[str, str]
    response_body: Any
    outcome: ProbeOutcome
    validation: dict[str, Any]
    error: dict[str, Any] | None
    stop_after: bool
    measurement: EmbeddingMeasurement | ValidatedResponse | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "task": "P0-T05",
            "reason": LIVE_REASON,
            "probe_id": self.probe_id,
            "budget_slot": self.budget_slot,
            "sequence": self.sequence,
            "outcome": self.outcome,
            "started_at": self.started_at,
            "latency_ms": self.latency_ms,
            "request": {
                "model": self.request.model,
                "method": self.request.method,
                "url": self.request.url,
                "body": copy.deepcopy(self.request.body),
            },
            "status_code": self.status_code,
            "response_headers": copy.deepcopy(self.response_headers),
            "response_body": copy.deepcopy(self.response_body),
            "validation": copy.deepcopy(self.validation),
            "error": copy.deepcopy(self.error),
            "stop_after": self.stop_after,
            "retry_count": 0,
            "fallback_executed": False,
        }


@dataclass(frozen=True)
class ContractState:
    hosted_delta: int
    largest_successful_batch: int
    batch_four_passed: bool
    rerank_30_passed: bool


@dataclass(frozen=True)
class QualityState:
    passage_vectors: dict[str, tuple[float, ...]]
    outcomes: list[dict[str, Any]]
    language_summaries: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class ProcedureOutcome:
    results: list[ProbeResult]
    contract: ContractState | None
    quality: QualityState | None
    complete: bool
    error: str | None


class ProcedureStopped(RuntimeError):
    def __init__(self, result: ProbeResult, message: str | None = None) -> None:
        self.result = result
        super().__init__(message or f"{result.probe_id}: {result.outcome}")
```

- [ ] **Step 4: Implement preflight validation, pacing, one-attempt capture, and terminal state**

Append:

```python
class ProbeExecutor:
    def __init__(
        self,
        sender: Sender,
        *,
        live: bool,
        secrets: tuple[str, ...] = (),
        on_result: Callable[[ProbeResult], None] | None = None,
        monotonic_clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sender = sender
        self._live = live
        self._secrets = secrets
        self._on_result = on_result
        self._monotonic = monotonic_clock
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._results: list[ProbeResult] = []
        self._used_slots: set[int] = set()
        self._last_send_started: float | None = None
        self._stopped = False

    @property
    def results(self) -> tuple[ProbeResult, ...]:
        return tuple(self._results)

    def stop(self) -> None:
        """Deny all later transport after a dependent-contract or orchestration failure."""
        self._stopped = True

    def _validate_call(
        self,
        probe_id: str,
        budget_slot: int,
        request: RequestSpec,
        kind: str,
        expected_count: int,
        expected_dimension: int | None,
        anticipated_statuses: frozenset[int],
    ) -> None:
        if len(self._results) >= MAX_HOSTED_CALLS:
            raise ValueError("P0-T05 hosted-call budget is exhausted")
        if self._stopped:
            raise RuntimeError("Procedure is stopped; no later transport is allowed")
        if type(budget_slot) is not int or not 1 <= budget_slot <= MAX_HOSTED_CALLS:
            raise ValueError("Probe budget slot must be between 1 and 31")
        if probe_id != PROBE_IDS[budget_slot - 1]:
            raise ValueError("Probe ID does not match stable probe ID for its budget slot")
        if budget_slot in self._used_slots or (
            self._used_slots and budget_slot <= max(self._used_slots)
        ):
            raise ValueError("Probe budget slots must be unique and strictly increasing")
        if kind not in {"embed", "rerank"} or request.role != kind:
            raise ValueError("Probe kind must match request role")
        if type(expected_count) is not int or expected_count < 1:
            raise ValueError("expected_count must be positive")
        if not anticipated_statuses <= {400, 413, 422}:
            raise ValueError("Only HTTP 400/413/422 may be anticipated")
        if anticipated_statuses and budget_slot not in {4, 5, 6, 8, 11}:
            raise ValueError("Anticipated statuses require an allowed anticipated probe context")
        if expected_dimension is not None and (
            type(expected_dimension) is not int or expected_dimension < 1
        ):
            raise ValueError("expected_dimension must be positive or None")
        if self._live and kind == "embed" and expected_dimension != NATIVE_EMBED_DIMENSION:
            raise ValueError("Every live embed call must require 4096 dimensions")
        if kind == "rerank" and expected_dimension is not None:
            raise ValueError("Rerank calls do not accept expected_dimension")

    def _start_send(self) -> float:
        if self._live and self._last_send_started is not None:
            elapsed = self._monotonic() - self._last_send_started
            remaining = MIN_LIVE_START_INTERVAL_SECONDS - elapsed
            if remaining > 0:
                self._sleep(remaining)
        started = self._monotonic()
        if self._live:
            self._last_send_started = started
        return started

    def _timestamp(self) -> str:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Probe clock must return an aware datetime")
        return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _append(self, result: ProbeResult) -> ProbeResult:
        self._results.append(result)
        self._used_slots.add(result.budget_slot)
        if result.stop_after:
            self._stopped = True
        if self._on_result is not None:
            self._on_result(result)
        return result

    def call(
        self,
        probe_id: str,
        budget_slot: int,
        request: RequestSpec,
        *,
        kind: Literal["embed", "rerank"],
        expected_count: int,
        expected_dimension: int | None = None,
        anticipated_statuses: frozenset[int] = frozenset(),
        stop_on_success: bool = False,
    ) -> ProbeResult:
        self._validate_call(
            probe_id,
            budget_slot,
            request,
            kind,
            expected_count,
            expected_dimension,
            anticipated_statuses,
        )
        sequence = len(self._results) + 1
        started = self._start_send()
        started_at = self._timestamp()

        def finish(
            *,
            status_code: int | None,
            headers: Mapping[str, str],
            body: Any,
            outcome: ProbeOutcome,
            validation: dict[str, Any] | None = None,
            error: dict[str, Any] | None = None,
            stop_after: bool,
            measurement: EmbeddingMeasurement | ValidatedResponse | None = None,
        ) -> ProbeResult:
            safe_headers = {
                str(key).lower(): str(value)
                for key, value in headers.items()
                if str(key).lower() in ALLOWED_RESPONSE_HEADERS
            }
            latency = max(0.0, (self._monotonic() - started) * 1000.0)
            result = ProbeResult(
                probe_id=probe_id,
                budget_slot=budget_slot,
                sequence=sequence,
                request=request,
                started_at=started_at,
                latency_ms=latency,
                status_code=status_code,
                response_headers=redact(safe_headers, secrets=self._secrets),
                response_body=redact(body, secrets=self._secrets),
                outcome=outcome,
                validation=redact(validation or {}, secrets=self._secrets),
                error=redact(error, secrets=self._secrets),
                stop_after=stop_after,
                measurement=measurement,
            )
            return self._append(result)

        try:
            response = self._sender.send(request)
        except TransportFailure as exc:
            return finish(
                status_code=exc.status_code,
                headers=exc.headers,
                body=exc.body,
                outcome="failed",
                error={"kind": exc.kind, "message": str(exc)},
                stop_after=True,
            )
        except FixtureMismatch as exc:
            return finish(
                status_code=None,
                headers={},
                body=None,
                outcome="failed",
                error={"kind": "fixture_mismatch", "message": str(exc)},
                stop_after=True,
            )

        if not 200 <= response.status_code < 300:
            anticipated = response.status_code in anticipated_statuses
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="anticipated_rejection" if anticipated else "failed",
                error=None if anticipated else {
                    "kind": "http_status",
                    "message": f"Unexpected HTTP {response.status_code}",
                },
                stop_after=not anticipated,
            )

        try:
            if kind == "embed":
                measurement = measure_embed_response(
                    response.body,
                    expected_count=expected_count,
                    expected_dimension=expected_dimension,
                )
                if measurement.usage is None:
                    raise ResponseValidationError("embedding usage.total_tokens is required")
            else:
                measurement = measure_rerank_response(response.body, expected_count=expected_count)
            if measurement.observed_model is not None and measurement.observed_model != request.model:
                raise ResponseValidationError("observed response model differs from request model")
            validation = measurement_validation_data(measurement)
        except ResponseValidationError as exc:
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="failed",
                error={"kind": "response_validation", "message": str(exc)},
                stop_after=True,
            )

        if stop_on_success:
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="failed",
                validation=validation,
                error={
                    "kind": "contract_contradiction",
                    "message": "Successful 10,241-token NONE response contradicts the measured hypothesis",
                },
                stop_after=True,
                measurement=measurement,
            )
        return finish(
            status_code=response.status_code,
            headers=response.headers,
            body=response.body,
            outcome="passed",
            validation=validation,
            stop_after=False,
            measurement=measurement,
        )
```

A passed response can later make the procedure fail during hosted-delta calibration; its raw
response remains available and `ProcedureOutcome.error` records that dependent-contract failure.
No second call repairs it.

- [ ] **Step 5: Run executor tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check apps/api/probe_model_capabilities.py tests/test_p0_t05_probe.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Sender doubles observe exactly
one request per attempt and no call after terminal stop.

- [ ] **Step 6: Run fixture/transport regressions and inspect artifact schema**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_nim_transport.py tests/test_nim_roles.py
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from apps.api.probe_model_capabilities import ProbeResult;
fields=ProbeResult.__dataclass_fields__; assert "measurement" in fields;
print("ProbeResult fields:",tuple(fields))'
git diff --check
```

Expected: regressions pass; `measurement` remains in-memory only and `to_dict()` excludes it while
retaining raw sanitized response bodies. No hosted settings or sender is constructed by tests.

---

### Task 13: Implement contract ladder, token boundaries, capacity, and quality orchestration

**Files:**
- Modify: `apps/api/probe_model_capabilities.py`
- Modify: `tests/test_p0_t05_probe.py`

**Interfaces:**
- Produces exact locked signatures:

```python
def run_contract_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    *,
    expected_dimension: int | None,
) -> ContractState: ...


def run_quality_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    hosted_delta: int,
    expected_dimension: int | None,
) -> QualityState: ...


def run_procedure(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    expected_dimension: int | None,
) -> ProcedureOutcome: ...
```

- [ ] **Step 1: Add full 31-call replay, optional-skip, and required-failure tests**

Add these imports:

```python
from pathlib import Path

from apps.api.nim_gateway.capabilities import FixtureEmbedTokenizer
from apps.api.probe_model_capabilities import ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
CAPACITY_REJECTIONS = frozenset({400, 413, 422})


class OverrideSender:
    def __init__(self, override):
        self.base = ProbeFixtureSender(FIXTURES)
        self.override = override
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        response = self.override(request)
        return self.base.send(request) if response is None else response


def _dataset():
    return load_corpus(FIXTURES / "corpus.jsonl"), load_queries(FIXTURES / "queries.jsonl")


def _error_response(status):
    return TransportResponse(
        status,
        {"content-type": "application/json"},
        {"error": {"message": "Synthetic injected failure", "type": "invalid_request_error"}},
    )


def _offline_executor(sender):
    def forbidden_sleep(_):
        raise AssertionError("Offline replay must not sleep")

    return ProbeExecutor(sender, live=False, sleep=forbidden_sleep)


def test_complete_fixture_replay_runs_31_serial_probes_and_all_quality_queries():
    sender = ProbeFixtureSender(FIXTURES)
    executor = _offline_executor(sender)
    passages, queries = _dataset()

    outcome = run_procedure(executor, FixtureEmbedTokenizer(), passages, queries, expected_dimension=None)

    assert outcome.complete is True
    assert outcome.error is None
    assert outcome.contract.hosted_delta == 1
    assert outcome.contract.largest_successful_batch == 32
    assert outcome.contract.batch_four_passed is True
    assert outcome.contract.rerank_30_passed is True
    assert len(outcome.results) == 31
    assert [item.sequence for item in outcome.results] == list(range(1, 32))
    assert [item.budget_slot for item in outcome.results] == list(range(1, 32))
    assert outcome.results[7].outcome == "anticipated_rejection"
    assert all(item.outcome == "passed" for item in outcome.results[:7] + outcome.results[8:])
    assert len(outcome.quality.outcomes) == 12
    assert set(outcome.quality.language_summaries) == {"en", "hi", "mr"}
    assert all(summary["n"] == 4 for summary in outcome.quality.language_summaries.values())
    assert any(item["outcome"] == "gold_not_retrieved" for item in outcome.quality.outcomes)
    assert sum(item.probe_id.startswith("quality-rerank-") for item in outcome.results) == 12

    with pytest.raises(ValueError, match="budget is exhausted"):
        executor.call(
            outcome.results[-1].probe_id,
            31,
            outcome.results[-1].request,
            kind="rerank",
            expected_count=6,
        )
    assert len(executor.results) == 31


def test_upper_batch_rejection_stops_ladder_but_preserves_stable_later_slots():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 8 and texts[0].startswith("contract passage"):
            return _error_response(413)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is True
    assert outcome.contract.largest_successful_batch == 4
    slots = [item.budget_slot for item in outcome.results]
    assert 5 not in slots and 6 not in slots
    assert slots[:7] == [1, 2, 3, 4, 7, 8, 9]
    assert [item.sequence for item in outcome.results] == list(range(1, len(outcome.results) + 1))
    assert len(outcome.quality.outcomes) == 12


def test_required_batch_four_rejection_blocks_all_later_phases():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 4 and texts[0].startswith("contract passage"):
            return _error_response(413)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert outcome.contract is None
    assert [item.budget_slot for item in outcome.results] == [1, 2, 3]
    assert outcome.results[-1].outcome == "failed"


def test_successful_10241_none_stops_before_end_or_capacity_calls():
    def override(request):
        if request.body.get("truncate") == "NONE" and len(request.body.get("input", [])) == 1:
            text = request.body["input"][0]
            if text.startswith("token token") and len(text) > 50000:
                return _embed_response(1, total=10241)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == list(range(1, 9))
    assert outcome.results[-1].error["kind"] == "contract_contradiction"


def test_rerank_30_failure_stops_before_31_or_quality():
    def override(request):
        if len(request.body.get("passages", [])) == 30:
            return _error_response(503)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == list(range(1, 11))
    assert outcome.contract is None


def test_hosted_delta_mismatch_stops_before_next_batch():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 2 and texts[0].startswith("contract passage"):
            return _embed_response(2, total=999)
        return None

    sender = OverrideSender(override)
    executor = _offline_executor(sender)
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == [1, 2]
    assert "hosted token usage" in outcome.error
    with pytest.raises(RuntimeError, match="stopped"):
        executor.call("embed-batch-04", 3, _embed_request(4), kind="embed", expected_count=4)
    assert len(sender.requests) == 2
    assert len(executor.results) == 2
```

The long-text condition in the contradiction double only identifies the prepared fixture;
it is not token counting. Production boundary validation always uses `build_boundary_text`
and tokenizer counts.

- [ ] **Step 2: Run orchestration tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_probe.py
```

Expected: collection fails because `run_procedure` does not exist. Executor unit tests from Task 12 remain unchanged.

- [ ] **Step 3: Implement shared outcome/calibration helpers and batch/token/capacity contract phase**

Before appending code, merge `Sequence` into the `collections.abc` import; merge `HOSTED_INPUT_LIMIT`,
`EmbedTokenizer`, `build_boundary_text`, `build_embed_batch_request`, `build_rerank_candidates_request`, and
`calibrate_hosted_delta` into the existing capability import; and merge `load_contracts` into the existing
contracts import. Add this multilingual import, preserving isort:

```python
from packages.eval.p0_multilingual import (
    Passage,
    Query,
    build_query_outcome,
    rank_passages,
    select_dense_candidates,
    summarize_all_languages,
    validate_dataset,
)
```

Append:

```python
CAPACITY_REJECTIONS = frozenset({400, 413, 422})


def _measurement(result: ProbeResult, expected_type: type) -> Any:
    if result.outcome != "passed":
        raise ProcedureStopped(result)
    if not isinstance(result.measurement, expected_type):
        raise ProcedureStopped(result, f"{result.probe_id}: missing {expected_type.__name__}")
    return result.measurement


def _calibrate(
    result: ProbeResult,
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    input_type: Literal["query", "passage"],
    hosted_delta: int | None,
) -> int:
    measurement = _measurement(result, EmbeddingMeasurement)
    try:
        return calibrate_hosted_delta(
            tokenizer,
            texts,
            input_type=input_type,
            usage=measurement.usage or {},
            known_delta=hosted_delta,
        )
    except (ResponseValidationError, ValueError) as exc:
        raise ProcedureStopped(result, f"{result.probe_id}: {exc}") from exc


def _strict_usage_total(result: ProbeResult) -> int:
    measurement = _measurement(result, EmbeddingMeasurement)
    value = (measurement.usage or {}).get("total_tokens")
    if type(value) is not int or value < 0:
        raise ProcedureStopped(result, f"{result.probe_id}: invalid usage.total_tokens")
    return value


def run_contract_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    *,
    expected_dimension: int | None,
) -> ContractState:
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    rerank_contract = contracts.for_role("rerank")
    hosted_delta = None
    largest_successful_batch = 0
    batch_four_passed = False
    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0

    for slot, size in enumerate((1, 2, 4, 8, 16, 32), 1):
        batch = texts[offset : offset + size]
        offset += size
        request = build_embed_batch_request(
            embed_contract, batch, input_type="passage", truncate="NONE"
        )
        result = executor.call(
            f"embed-batch-{size:02d}",
            slot,
            request,
            kind="embed",
            expected_count=size,
            expected_dimension=expected_dimension,
            anticipated_statuses=CAPACITY_REJECTIONS if size > 4 else frozenset(),
        )
        if result.outcome == "anticipated_rejection":
            break
        _measurement(result, EmbeddingMeasurement)
        hosted_delta = _calibrate(result, tokenizer, batch, "passage", hosted_delta)
        largest_successful_batch = size
        if size == 4:
            batch_four_passed = True

    if hosted_delta is None or not batch_four_passed:
        result = executor.results[-1]
        raise ProcedureStopped(result, "Required embed batch four did not pass")

    boundaries = (
        (7, "embed-token-10240-none", 10240, "NONE"),
        (8, "embed-token-10241-none", 10241, "NONE"),
        (9, "embed-token-10241-end", 10241, "END"),
    )
    for slot, probe_id, target, truncate in boundaries:
        text = build_boundary_text(
            tokenizer,
            target_hosted_tokens=target,
            input_type="passage",
            hosted_delta=hosted_delta,
        )
        request = build_embed_batch_request(
            embed_contract, [text], input_type="passage", truncate=truncate
        )
        result = executor.call(
            probe_id,
            slot,
            request,
            kind="embed",
            expected_count=1,
            expected_dimension=expected_dimension,
            anticipated_statuses=CAPACITY_REJECTIONS if slot == 8 else frozenset(),
            stop_on_success=slot == 8,
        )
        if slot == 8 and result.outcome == "anticipated_rejection":
            continue
        _measurement(result, EmbeddingMeasurement)
        if slot == 9:
            predicted = tokenizer.templated_count(text, input_type="passage") + hosted_delta
            used = _strict_usage_total(result)
            if predicted != HOSTED_INPUT_LIMIT + 1 or used != HOSTED_INPUT_LIMIT:
                raise ProcedureStopped(
                    result,
                    f"END truncation usage mismatch: predicted={predicted}, hosted={used}",
                )
        else:
            _calibrate(result, tokenizer, [text], "passage", hosted_delta)

    request = build_rerank_candidates_request(
        rerank_contract,
        "contract capacity query",
        [f"capacity candidate {index:02d} unique text" for index in range(30)],
        truncate="NONE",
    )
    result = executor.call(
        "rerank-capacity-30", 10, request, kind="rerank", expected_count=30
    )
    measurement = _measurement(result, ValidatedResponse)
    top_eight = measurement.data["rankings"][:8]
    if len(top_eight) != 8 or len({item["index"] for item in top_eight}) != 8:
        raise ProcedureStopped(result, "Cannot select eight unique candidates from valid 30-candidate response")

    request = build_rerank_candidates_request(
        rerank_contract,
        "contract capacity query",
        [f"capacity candidate {index:02d} unique text" for index in range(31)],
        truncate="NONE",
    )
    result = executor.call(
        "rerank-capacity-31",
        11,
        request,
        kind="rerank",
        expected_count=31,
        anticipated_statuses=CAPACITY_REJECTIONS,
    )
    if result.outcome != "anticipated_rejection":
        _measurement(result, ValidatedResponse)

    return ContractState(
        hosted_delta=hosted_delta,
        largest_successful_batch=largest_successful_batch,
        batch_four_passed=batch_four_passed,
        rerank_30_passed=True,
    )
```

- [ ] **Step 4: Implement frozen quality batching, dense selection, rerank mapping, and procedure boundary**

Append:

```python
def run_quality_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    hosted_delta: int,
    expected_dimension: int | None,
) -> QualityState:
    validate_dataset(passages, queries)
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    rerank_contract = contracts.for_role("rerank")
    passage_vectors = {}
    offset = 0

    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = passages[offset : offset + size]
        offset += size
        texts = [item.text for item in batch]
        request = build_embed_batch_request(
            embed_contract, texts, input_type="passage", truncate="NONE"
        )
        result = executor.call(
            f"quality-passages-{number:02d}",
            11 + number,
            request,
            kind="embed",
            expected_count=size,
            expected_dimension=expected_dimension,
        )
        _calibrate(result, tokenizer, texts, "passage", hosted_delta)
        measurement = _measurement(result, EmbeddingMeasurement)
        for item, vector in zip(batch, measurement.vectors_by_input):
            passage_vectors[item.passage_id] = vector

    query_vectors = {}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        texts = [item.text for item in batch]
        request = build_embed_batch_request(
            embed_contract, texts, input_type="query", truncate="NONE"
        )
        result = executor.call(
            f"quality-queries-{number:02d}",
            16 + number,
            request,
            kind="embed",
            expected_count=4,
            expected_dimension=expected_dimension,
        )
        _calibrate(result, tokenizer, texts, "query", hosted_delta)
        measurement = _measurement(result, EmbeddingMeasurement)
        for item, vector in zip(batch, measurement.vectors_by_input):
            query_vectors[item.query_id] = vector

    passages_by_id = {item.passage_id: item for item in passages}
    outcomes = []
    for index, query in enumerate(queries):
        full_ranking = rank_passages(query_vectors[query.query_id], passages, passage_vectors)
        candidates = select_dense_candidates(full_ranking)
        if len(candidates) != 6:
            raise ValueError("Every quality query must select exactly six dense candidates")
        request = build_rerank_candidates_request(
            rerank_contract,
            query.text,
            [passages_by_id[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
        result = executor.call(
            f"quality-rerank-{query.query_id}",
            20 + index,
            request,
            kind="rerank",
            expected_count=6,
        )
        measurement = _measurement(result, ValidatedResponse)
        outcome = build_query_outcome(query, full_ranking, measurement.data["rankings"])
        outcomes.append(outcome)

    return QualityState(
        passage_vectors=passage_vectors,
        outcomes=outcomes,
        language_summaries=summarize_all_languages(outcomes),
    )


def run_procedure(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    expected_dimension: int | None,
) -> ProcedureOutcome:
    if executor.results:
        raise ValueError("run_procedure requires a fresh executor with zero prior attempts")
    contract = None
    quality = None
    try:
        contract = run_contract_phase(executor, tokenizer, expected_dimension=expected_dimension)
        quality = run_quality_phase(
            executor,
            tokenizer,
            passages,
            queries,
            hosted_delta=contract.hosted_delta,
            expected_dimension=expected_dimension,
        )
    except ProcedureStopped as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    except (ResponseValidationError, ValueError) as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    return ProcedureOutcome(list(executor.results), contract, quality, True, None)
```

`run_quality_phase` does not inspect `query.gold_passage_id` until after its rerank call returns
and `build_query_outcome` is invoked. This preserves gold-free candidate selection in executable code,
not only tests. Every incomplete `run_procedure` path calls `executor.stop()` before returning, including
hosted-delta, boundary-construction, dataset-validation, ranking, and outcome-construction failures.

- [ ] **Step 5: Run full orchestration tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check apps/api/probe_model_capabilities.py tests/test_p0_t05_probe.py
```

Expected: all tests pass with zero failures; complete replay has 31 results and 12 rerank calls;
upper rejection skips slots 5/6 while retaining contiguous sequences; required failures stop
at slots 3, 8, 10, or 2 as injected.

- [ ] **Step 6: Add explicit 31-candidate anticipated-rejection continuation test**

Append:

```python
def test_rerank_31_rejection_preserves_slot_11_and_quality_continues():
    def override(request):
        if len(request.body.get("passages", [])) == 31:
            return _error_response(422)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is True
    assert outcome.contract.rerank_30_passed is True
    slots = [item.budget_slot for item in outcome.results]
    assert slots[9:12] == [10, 11, 12]
    assert outcome.results[10].outcome == "anticipated_rejection"
    assert outcome.results[10].budget_slot == 11
    assert outcome.results[10].sequence == 11
    assert len(outcome.quality.outcomes) == 12
```

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_probe.py::test_rerank_31_rejection_preserves_slot_11_and_quality_continues
```

Expected: one test passes. Slot 11 remains an attempted anticipated rejection with sequence 11;
quality continues at budget slot 12 with contiguous sequence 12.

- [ ] **Step 7: Run complete offline regressions and inspect no-retry/no-sleep boundaries**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_probe.py tests/test_p0_t05_fixtures.py tests/test_p0_t05_multilingual.py \
  tests/test_p0_t05_capabilities.py tests/test_p0_t05_tokenizer.py
conda run -n cv python -m pytest -q tests/test_nim_transport.py tests/test_nim_roles.py tests/test_nim_gateway.py
conda run -n cv python -m ruff check apps/api/probe_model_capabilities.py tests/test_p0_t05_probe.py
git diff --check
```

Expected: all tests pass with zero failures; Ruff reports no errors. Full replay uses 31 fixture sends,
zero sleeps, zero retries/fallbacks, and no hosted calls. Partial runs preserve every attempted result.

## Fragment verification checklist

- Exact batch/token/capacity schedules and native-dimension checks satisfy SC-24 through SC-27.
- Frozen passage/query batch composition, all-query reranking, and gold-free dense selection satisfy SC-28 and SC-29.
- Terminal state, per-slot anticipated statuses, 401/403/429 handling, and zero retries satisfy SC-36 and SC-37.
- Strict response/usage/model/dimension/calibration failures preserve partial results and stop dependencies,
  satisfying SC-38.
- Recursive response/error/header redaction and allowlisted headers support SC-39;
  `on_result` persists every attempt for SC-40.
- Live-only 1.6-second pacing enforces at most 37.5 send starts/minute; offline replay performs no sleeping.
- No CLI, evidence writer, verifier, live call, commit, push, or downstream task is introduced here.

---

### Task 14: Recompute capability summaries from raw attempt artifacts

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Produces the locked signature `summarize_capability_artifacts(artifacts) -> dict[str, Any]`.
- Output has exactly `batch_outcomes`, `largest_successful_batch`, `token_boundaries`,
  `rerank_capacity`, `observed_logit_min`, `observed_logit_max`, `attempted_calls`, and `complete`.
- Missing observations are `None` or empty mappings. Completion follows actual required outcomes,
  including valid optional upper-ladder skips and the attempted slot-11 anticipated rejection; it is not
  inferred from artifact count alone.

- [ ] **Step 1: Add failing full-replay, partial, range, and tamper tests**

Append these imports to `tests/test_p0_t05_capabilities.py`, preserving isort:

```python
import copy
from pathlib import Path

from apps.api.nim_gateway.capabilities import FixtureEmbedTokenizer, summarize_capability_artifacts
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries
```

Append:

```python
def _replay_artifacts():
    root = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
    executor = ProbeExecutor(ProbeFixtureSender(root), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(root / "corpus.jsonl"),
        load_queries(root / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete is True
    return [result.to_dict() for result in outcome.results]


def test_capability_summary_recomputes_complete_contract_and_all_rerank_logits():
    summary = summarize_capability_artifacts(_replay_artifacts())

    assert set(summary) == {
        "batch_outcomes",
        "largest_successful_batch",
        "token_boundaries",
        "rerank_capacity",
        "observed_logit_min",
        "observed_logit_max",
        "attempted_calls",
        "complete",
    }
    assert summary["attempted_calls"] == 31
    assert summary["largest_successful_batch"] == 32
    assert summary["observed_logit_min"] == -0.5
    assert summary["observed_logit_max"] == 31.0
    assert summary["rerank_capacity"]["30"]["outcome"] == "passed"
    assert summary["rerank_capacity"]["31"]["outcome"] == "passed"
    assert summary["token_boundaries"]["embed-token-10241-none"]["status_code"] == 413
    assert summary["complete"] is True


def test_capability_summary_preserves_partial_absence_and_rejects_drift():
    artifacts = _replay_artifacts()
    partial = summarize_capability_artifacts(artifacts[:3])

    assert partial["attempted_calls"] == 3
    assert partial["largest_successful_batch"] == 4
    assert partial["observed_logit_min"] is None
    assert partial["observed_logit_max"] is None
    assert partial["token_boundaries"] == {}
    assert partial["complete"] is False

    tampered = copy.deepcopy(artifacts)
    tampered[0]["validation"]["dimensions"] = 999
    with pytest.raises(ValueError, match="validation metadata"):
        summarize_capability_artifacts(tampered)

    reordered = copy.deepcopy(artifacts)
    reordered[0], reordered[1] = reordered[1], reordered[0]
    with pytest.raises(ValueError, match="sequence"):
        summarize_capability_artifacts(reordered)
```

- [ ] **Step 2: Run summary tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_capability_summary_recomputes_complete_contract_and_all_rerank_logits \
  tests/test_p0_t05_capabilities.py::test_capability_summary_preserves_partial_absence_and_rejects_drift
```

Expected: collection fails because `summarize_capability_artifacts` does not exist.

- [ ] **Step 3: Implement strict artifact ordering, raw-response remeasurement, and completion rules**

Append to `apps/api/nim_gateway/capabilities.py`; existing `copy`, `Mapping`, and `Sequence` imports are reused:

```python
def _artifact_measurement(artifact: Mapping[str, Any]) -> dict[str, Any] | None:
    outcome = artifact["outcome"]
    status = artifact["status_code"]
    if outcome == "passed":
        if type(status) is not int or not 200 <= status < 300:
            raise ValueError("Passed artifact requires a successful HTTP status")
        body = artifact["request"]["body"]
        if "input" in body:
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"])
            )
        else:
            measurement = measure_rerank_response(
                artifact["response_body"], expected_count=len(body["passages"])
            )
        if measurement.observed_model is not None and measurement.observed_model != artifact["request"]["model"]:
            raise ValueError("Artifact observed model differs from its request model")
        expected = measurement_validation_data(measurement)
        if artifact["validation"] != expected:
            raise ValueError("Artifact validation metadata differs from raw response measurement")
        return expected
    if outcome == "anticipated_rejection":
        if artifact["budget_slot"] not in {4, 5, 6, 8, 11} or status not in {400, 413, 422}:
            raise ValueError("Anticipated rejection appears outside its allowed probe context")
    elif outcome != "failed":
        raise ValueError("Unknown probe outcome")
    return None


def _summary_observation(
    artifact: Mapping[str, Any], validation: Mapping[str, Any] | None
) -> dict[str, Any]:
    return {
        "outcome": artifact["outcome"],
        "status_code": artifact["status_code"],
        "usage": copy.deepcopy((validation or {}).get("usage")),
        "dimensions": (validation or {}).get("dimensions"),
        "in_input_order": (validation or {}).get("in_input_order"),
    }


def _summary_complete(
    by_slot: Mapping[int, Mapping[str, Any]], largest_successful_batch: int | None
) -> bool:
    if largest_successful_batch is None or largest_successful_batch < 4:
        return False
    required = [1, 2, 3, 7, 9, 10, *range(12, 32)]
    if any(by_slot.get(slot, {}).get("outcome") != "passed" for slot in required):
        return False
    if by_slot.get(8, {}).get("outcome") != "anticipated_rejection":
        return False
    if by_slot.get(11, {}).get("outcome") not in {"passed", "anticipated_rejection"}:
        return False

    rejected = False
    for slot in (4, 5, 6):
        artifact = by_slot.get(slot)
        if rejected:
            if artifact is not None:
                return False
        elif artifact is None or artifact["outcome"] == "failed":
            return False
        elif artifact["outcome"] == "anticipated_rejection":
            rejected = True
    return True


def summarize_capability_artifacts(
    artifacts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if len(artifacts) > MAX_HOSTED_CALLS:
        raise ValueError("Capability summary exceeds the 31-call budget")
    by_slot = {}
    batch_outcomes = {}
    token_boundaries = {}
    rerank_capacity = {"30": None, "31": None}
    logits = []
    largest_successful_batch = None
    previous_slot = 0

    for sequence, artifact in enumerate(artifacts, 1):
        if not isinstance(artifact, Mapping):
            raise ValueError("Capability artifact must be a mapping")
        if artifact["sequence"] != sequence:
            raise ValueError("Capability artifact sequence must be contiguous")
        slot = artifact["budget_slot"]
        if type(slot) is not int or not 1 <= slot <= MAX_HOSTED_CALLS or slot <= previous_slot:
            raise ValueError("Capability artifact budget slots must be unique and increasing")
        if artifact["probe_id"] != PROBE_IDS[slot - 1]:
            raise ValueError("Capability artifact stable probe ID differs from budget slot")
        previous_slot = slot
        by_slot[slot] = artifact
        validation = _artifact_measurement(artifact)

        if slot <= 6:
            batch_outcomes[artifact["probe_id"]] = _summary_observation(artifact, validation)
            if artifact["outcome"] == "passed":
                largest_successful_batch = int(artifact["probe_id"].rsplit("-", 1)[1])
        elif 7 <= slot <= 9:
            token_boundaries[artifact["probe_id"]] = _summary_observation(artifact, validation)
        elif slot in {10, 11}:
            rerank_capacity[str(30 if slot == 10 else 31)] = _summary_observation(
                artifact, validation
            )
        if validation is not None and "rankings" in validation:
            logits.extend(item["logit"] for item in validation["rankings"])

    return {
        "batch_outcomes": batch_outcomes,
        "largest_successful_batch": largest_successful_batch,
        "token_boundaries": token_boundaries,
        "rerank_capacity": rerank_capacity,
        "observed_logit_min": min(logits) if logits else None,
        "observed_logit_max": max(logits) if logits else None,
        "attempted_calls": len(artifacts),
        "complete": _summary_complete(by_slot, largest_successful_batch),
    }
```

- [ ] **Step 4: Run summary and executor tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; full replay range is `-0.5` through `31.0`; partial summaries
contain no fabricated range or completion; Ruff reports no errors.

- [ ] **Step 5: Check summary dependency direction and regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_nim_roles.py
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path;
tree=ast.parse(Path("apps/api/nim_gateway/capabilities.py").read_text(encoding="utf-8"));
assert not any("probe_model_capabilities" in ast.dump(node) for node in ast.walk(tree));
print("Capability summarizer has no executor dependency")'
git diff --check
```

Expected: regressions pass; production capability module has no executor import. Tests may compose the two.

---

### Task 15: Add sanitized no-overwrite JSON, JSONL, and tokenizer evidence writers

**Files:**
- Create: `apps/api/nim_gateway/capability_evidence.py`
- Create: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Implements exact locked `write_probe_result`, `write_jsonl`, and `write_tokenizer_metadata` signatures.
- Probe filenames are `{sequence:02d}-{probe_id}.json`. Live schema is exact; replay-only `synthetic: true`
  is permitted. Writers use exclusive creation and never replace partial or complete proof.

- [ ] **Step 1: Write failing schema, redaction, LF-byte, and no-overwrite tests**

Create `tests/test_p0_t05_evidence.py`:

```python
import hashlib
import json
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import LIVE_REASON, PINNED_TOKENIZER_REVISION
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_probe_result,
    write_tokenizer_metadata,
)

SECRET = "fixture-evidence-secret"


def _probe(**changes):
    value = {
        "schema_version": 1,
        "task": "P0-T05",
        "reason": LIVE_REASON,
        "probe_id": "embed-batch-01",
        "budget_slot": 1,
        "sequence": 1,
        "outcome": "failed",
        "started_at": "2026-12-11T00:00:00.000Z",
        "latency_ms": 1.25,
        "request": {
            "model": "nvidia/nemotron-3.5-embed-8b",
            "method": "POST",
            "url": "https://integrate.api.nvidia.com/v1/embeddings",
            "body": {"input": ["synthetic"]},
        },
        "status_code": 401,
        "response_headers": {"content-type": "application/json"},
        "response_body": {"nested": [{"message": f"Bearer {SECRET}"}]},
        "validation": {},
        "error": {"kind": "http_status", "message": SECRET},
        "stop_after": True,
        "retry_count": 0,
        "fallback_executed": False,
    }
    value.update(changes)
    return value


def _outcome(query_id="en-q01"):
    return {
        "query_id": query_id,
        "language": "en",
        "text": "synthetic question",
        "gold_passage_id": "en-p01",
        "dense_gold_rank": 1,
        "dense_full_gold_rank": 1,
        "dense_top_six": [{"rank": 1, "passage_id": "en-p01", "score": 1.0}],
        "gold_candidate_present": True,
        "reranked": [
            {"rank": 1, "passage_id": "en-p01", "original_candidate_index": 0, "logit": 2.0}
        ],
        "rerank_gold_rank": 1,
        "outcome": "correct",
    }


def _tokenizer_metadata():
    return {
        "repo_id": "nvidia/Nemotron-3.5-Embed-8B-BF16",
        "revision": PINNED_TOKENIZER_REVISION,
        "local_files_only": True,
        "trust_remote_code": False,
        "add_special_tokens": False,
        "conversation": {
            "system_content": "query: or passage:",
            "user_content": [{"type": "text", "text": "input text"}],
        },
        "asset_sha256": {
            name: hashlib.sha256(name.encode()).hexdigest()
            for name in (
                "tokenizer.json",
                "tokenizer_config.json",
                "chat_template.jinja",
                "processor_config.json",
                "config.json",
                "source.json",
            )
        },
        "dependencies": {
            "transformers": "5.22.1",
            "tokenizers": "0.23.3",
            "huggingface_hub": "2.3.0",
        },
        "repeat_unit": "token",
        "repeat_unit_raw_count": 1,
        "template_counts": {
            "query": {"empty": 2, "one_unit": 3},
            "passage": {"empty": 2, "one_unit": 3},
        },
        "boundary_preflight_hosted_delta_zero": [
            {"target_local": 10240, "raw_count": 10238, "templated_count": 10240, "sha256": "a" * 64},
            {"target_local": 10241, "raw_count": 10239, "templated_count": 10241, "sha256": "b" * 64},
        ],
    }


def test_probe_writer_redacts_recursively_and_preserves_exact_lf_bytes(tmp_path):
    path = write_probe_result(_probe(), tmp_path, secrets=(SECRET,))

    assert path.name == "01-embed-batch-01.json"
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert SECRET.encode() not in raw
    value = json.loads(raw)
    assert value["response_body"]["nested"][0]["message"] == "Bearer [REDACTED]"
    assert value["error"]["message"] == "[REDACTED]"
    assert "synthetic" not in value
    with pytest.raises(FileExistsError):
        write_probe_result(_probe(), tmp_path, secrets=(SECRET,))
    assert path.read_bytes() == raw


def test_probe_writer_requires_stable_identity_and_explicit_replay_label(tmp_path):
    with pytest.raises(ValueError, match="stable probe ID"):
        write_probe_result(_probe(probe_id="embed-batch-02"), tmp_path)
    replay = write_probe_result(_probe(synthetic=True), tmp_path / "replay")
    assert json.loads(replay.read_text(encoding="utf-8"))["synthetic"] is True
    with pytest.raises(ValueError, match="synthetic"):
        write_probe_result(_probe(synthetic="yes"), tmp_path / "bad")
    with pytest.raises(ValueError, match="synthetic"):
        write_probe_result(_probe(synthetic=False), tmp_path / "false")


def test_jsonl_writer_validates_records_and_never_overwrites(tmp_path):
    path = tmp_path / "samples.jsonl"
    write_jsonl([_outcome(), _outcome("en-q02")], path, secrets=(SECRET,))
    lines = path.read_bytes().splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["query_id"] for line in lines] == ["en-q01", "en-q02"]
    assert path.read_bytes().endswith(b"\n") and b"\r" not in path.read_bytes()
    with pytest.raises(FileExistsError):
        write_jsonl([_outcome()], path)
    with pytest.raises(ValueError, match="unique"):
        write_jsonl([_outcome(), _outcome()], tmp_path / "duplicate.jsonl")
    with pytest.raises(ValueError, match="schema"):
        write_jsonl([{"query_id": "en-q01"}], tmp_path / "bad.jsonl")


def test_tokenizer_writer_requires_pinned_assets_versions_and_boundaries(tmp_path):
    path = write_tokenizer_metadata(_tokenizer_metadata(), tmp_path / "tokenizer.json")
    assert json.loads(path.read_text(encoding="utf-8"))["revision"] == PINNED_TOKENIZER_REVISION

    wrong = _tokenizer_metadata()
    wrong["trust_remote_code"] = True
    with pytest.raises(ValueError, match="remote code"):
        write_tokenizer_metadata(wrong, tmp_path / "remote.json")
    wrong = _tokenizer_metadata()
    wrong["dependencies"]["transformers"] = "0.0.0"
    with pytest.raises(ValueError, match="dependency"):
        write_tokenizer_metadata(wrong, tmp_path / "version.json")
    wrong = _tokenizer_metadata()
    wrong["boundary_preflight_hosted_delta_zero"].reverse()
    with pytest.raises(ValueError, match="boundary"):
        write_tokenizer_metadata(wrong, tmp_path / "boundary.json")
```

- [ ] **Step 2: Run writer tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
```

Expected: collection fails because `capability_evidence.py` does not exist.

- [ ] **Step 3: Implement strict serialization, exclusive writes, and probe/JSONL validation**

Create `apps/api/nim_gateway/capability_evidence.py`:

```python
"""Write sanitized P0-T05 evidence without importing probe execution code."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.capabilities import LIVE_REASON, PINNED_TOKENIZER_REVISION, PROBE_IDS
from apps.api.observability import redact

MD_FENCE = chr(96) * 3
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")
PROBE_KEYS = {
    "schema_version", "task", "reason", "probe_id", "budget_slot", "sequence", "outcome",
    "started_at", "latency_ms", "request", "status_code", "response_headers", "response_body",
    "validation", "error", "stop_after", "retry_count", "fallback_executed",
}
OUTCOME_KEYS = {
    "query_id", "language", "text", "gold_passage_id", "dense_gold_rank", "dense_full_gold_rank",
    "dense_top_six", "gold_candidate_present", "reranked", "rerank_gold_rank", "outcome",
}
TOKENIZER_ASSETS = {
    "tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "processor_config.json",
    "config.json", "source.json",
}
TOKENIZER_VERSIONS = {"transformers": "5.22.1", "tokenizers": "0.23.3", "huggingface_hub": "2.3.0"}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _read_json(path: Path) -> Any:
    raw = path.read_bytes()
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)


def _assert_safe_text(value: str, secrets: tuple[str, ...]) -> None:
    if UNREDACTED_BEARER.search(value):
        raise ValueError("Refusing to persist an unredacted bearer value")
    for secret in secrets:
        if secret and secret in value:
            raise ValueError("Refusing to persist an unredacted configured secret")


def _write_new(path: Path, payload: str, secrets: tuple[str, ...]) -> Path:
    if "\r" in payload or not payload.endswith("\n"):
        raise ValueError("Evidence must contain LF-only text with a final LF")
    _assert_safe_text(payload, secrets)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(payload)
    raw = path.read_bytes()
    if raw != payload.encode("utf-8") or b"\r" in raw:
        raise ValueError(f"Written evidence bytes differ from requested LF payload: {path}")
    _assert_safe_text(raw.decode("utf-8"), secrets)
    return path


def _json_payload(value: Any, secrets: tuple[str, ...]) -> str:
    safe = redact(value, secrets=secrets)
    return json.dumps(safe, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n"


def _write_json(path: Path, value: Any, secrets: tuple[str, ...]) -> Path:
    path = _write_new(path, _json_payload(value, secrets), secrets)
    if _read_json(path) != redact(value, secrets=secrets):
        raise ValueError(f"Reloaded JSON evidence differs from sanitized input: {path}")
    return path


def write_probe_result(
    value: Mapping[str, Any], output_dir: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    if not isinstance(value, Mapping):
        raise ValueError("Probe artifact must be a mapping")
    keys = set(value)
    if keys not in {PROBE_KEYS, PROBE_KEYS | {"synthetic"}}:
        raise ValueError("Probe artifact schema differs from P0-T05 contract")
    if "synthetic" in value and value["synthetic"] is not True:
        raise ValueError("Replay probe artifacts must set synthetic to true")
    if value["schema_version"] != 1 or value["task"] != "P0-T05" or value["reason"] != LIVE_REASON:
        raise ValueError("Probe artifact schema/task/reason mismatch")
    slot = value["budget_slot"]
    if type(slot) is not int or not 1 <= slot <= 31 or value["probe_id"] != PROBE_IDS[slot - 1]:
        raise ValueError("Probe artifact stable probe ID or budget slot mismatch")
    sequence = value["sequence"]
    if type(sequence) is not int or not 1 <= sequence <= 31:
        raise ValueError("Probe sequence must be between 1 and 31")
    if value["retry_count"] != 0 or value["fallback_executed"] is not False:
        raise ValueError("Probe artifact cannot claim retries or fallback execution")
    path = output_dir / f"{sequence:02d}-{value['probe_id']}.json"
    return _write_json(path, value, secrets)


def _validate_outcome(record: Mapping[str, Any]) -> None:
    if not isinstance(record, Mapping) or set(record) != OUTCOME_KEYS:
        raise ValueError("Multilingual outcome schema mismatch")
    if record["language"] not in {"en", "hi", "mr"} or not isinstance(record["query_id"], str):
        raise ValueError("Multilingual outcome language/query ID mismatch")
    if record["outcome"] not in {"correct", "incorrect", "gold_not_retrieved"}:
        raise ValueError("Unknown multilingual outcome")


def write_jsonl(
    records: Sequence[Mapping[str, Any]], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    if not records:
        raise ValueError("JSONL evidence requires at least one record")
    if len({record.get("query_id") for record in records}) != len(records):
        raise ValueError("JSONL outcome query IDs must be unique")
    for record in records:
        _validate_outcome(record)
    lines = []
    for record in records:
        safe = redact(record, secrets=secrets)
        lines.append(json.dumps(safe, ensure_ascii=False, allow_nan=False, sort_keys=True))
    path = _write_new(path, "\n".join(lines) + "\n", secrets)
    reloaded = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if reloaded != redact(list(records), secrets=secrets):
        raise ValueError("Reloaded JSONL evidence differs from sanitized input")
    return path
```

- [ ] **Step 4: Implement pinned tokenizer metadata validation and writer**

Append:

```python
def _validate_tokenizer_metadata(metadata: Mapping[str, Any]) -> None:
    expected = {
        "repo_id", "revision", "local_files_only", "trust_remote_code", "add_special_tokens",
        "conversation", "asset_sha256", "dependencies", "repeat_unit", "repeat_unit_raw_count",
        "template_counts", "boundary_preflight_hosted_delta_zero",
    }
    if not isinstance(metadata, Mapping) or set(metadata) != expected:
        raise ValueError("Tokenizer metadata schema mismatch")
    if metadata["repo_id"] != "nvidia/Nemotron-3.5-Embed-8B-BF16":
        raise ValueError("Tokenizer repository mismatch")
    if metadata["revision"] != PINNED_TOKENIZER_REVISION:
        raise ValueError("Tokenizer revision mismatch")
    if metadata["local_files_only"] is not True or metadata["trust_remote_code"] is not False:
        raise ValueError("Tokenizer must be local-only with remote code disabled")
    if metadata["add_special_tokens"] is not False:
        raise ValueError("Tokenizer special-token flag mismatch")
    if metadata["dependencies"] != TOKENIZER_VERSIONS:
        raise ValueError("Tokenizer dependency versions differ from pinned preflight")
    hashes = metadata["asset_sha256"]
    if not isinstance(hashes, dict) or set(hashes) != TOKENIZER_ASSETS or any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        for value in hashes.values()
    ):
        raise ValueError("Tokenizer asset hash inventory mismatch")
    boundaries = metadata["boundary_preflight_hosted_delta_zero"]
    if not isinstance(boundaries, list) or len(boundaries) != 2:
        raise ValueError("Tokenizer boundary preflight requires two records")
    if [item.get("templated_count") for item in boundaries] != [10240, 10241]:
        raise ValueError("Tokenizer boundary preflight counts must be 10240/10241")
    if len({item.get("sha256") for item in boundaries}) != 2:
        raise ValueError("Tokenizer boundary preflight hashes must be distinct")


def write_tokenizer_metadata(
    metadata: Mapping[str, Any], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    _validate_tokenizer_metadata(metadata)
    return _write_json(path, metadata, secrets)
```

- [ ] **Step 5: Run writer tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capability_evidence.py tests/test_p0_t05_evidence.py
```

Expected: all tests pass with zero failures; exclusive second writes raise `FileExistsError`; no secret,
CR byte, missing final LF, wrong revision, remote code, or schema drift survives. Ruff reports no errors.

- [ ] **Step 6: Verify module dependency and P0-T04 evidence regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_nim_evidence.py tests/test_hosted_smoke_verifier.py
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path;
tree=ast.parse(Path("apps/api/nim_gateway/capability_evidence.py").read_text(encoding="utf-8"));
assert not any("probe_model_capabilities" in ast.dump(node) for node in ast.walk(tree));
print("Evidence module does not import probe CLI")'
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests and both immutable P0-T04 verifiers pass; evidence module has no CLI dependency.

---

### Task 16: Write source-linked model-limits and multilingual reports with byte inventories

**Files:**
- Modify: `apps/api/nim_gateway/capability_evidence.py`
- Modify: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Implements exact locked `write_model_limits_report` and `write_multilingual_report` signatures.
- Model artifacts are matched against their persisted sanitized JSON before report generation. Every
  successful live embedding must have 4096 dimensions. Reports include immutable P0-T04 embed/rerank
  links and hashes, current exact-byte hashes, explicit status, failures, and approved limitations.
- Complete multilingual reports independently recompute all three language summaries from 12 outcomes;
  partial reports do not invent metrics. No pooled quality score or rerank denominator fallback is allowed.

- [ ] **Step 1: Add failing complete-report, partial-report, range, link, and tamper tests**

Merge these names into existing test imports, preserving isort and avoiding duplicate imports:

```python
from apps.api.nim_gateway.capabilities import (
    FixtureEmbedTokenizer,
    measure_embed_response,
    measurement_validation_data,
)
from apps.api.nim_gateway.capability_evidence import (
    write_model_limits_report,
    write_multilingual_report,
)
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries
```

Append:

```python
def _runtime(**changes):
    value = {
        "generated_at": "2026-12-11T00:00:00.000Z",
        "git_sha": "a" * 40,
        "git_dirty": False,
        "python": "3.12.0",
        "platform": "test-platform",
        "dependencies": {"httpx": "0.28.5"},
        "hosted_delta": 1,
        "procedure_error": None,
    }
    value.update(changes)
    return value


def _complete_report_inputs(tmp_path):
    fixture_root = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
    executor = ProbeExecutor(ProbeFixtureSender(fixture_root), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(fixture_root / "corpus.jsonl"),
        load_queries(fixture_root / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete and outcome.quality
    artifacts = []
    paths = {}
    for result in outcome.results:
        artifact = result.to_dict()
        body = artifact["request"]["body"]
        if artifact["outcome"] == "passed" and "input" in body:
            for item in artifact["response_body"]["data"]:
                item["embedding"] = (item["embedding"] + [0.0] * 4096)[:4096]
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"])
            )
            artifact["validation"] = measurement_validation_data(measurement)
        artifacts.append(artifact)
        paths[artifact["probe_id"]] = write_probe_result(
            artifact, tmp_path / "embed_rerank_responses"
        )

    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = tmp_path / directory / f"{role}.json"
            historical.parent.mkdir(parents=True, exist_ok=True)
            historical.write_bytes(f'{{"historical":"{directory}/{role}"}}\n'.encode())
    paths["tokenizer_preflight"] = write_tokenizer_metadata(
        _tokenizer_metadata(), tmp_path / "tokenizer_preflight.json"
    )
    manifest = json.loads((fixture_root / "manifest.json").read_text(encoding="utf-8"))
    return artifacts, paths, manifest, outcome.quality


def test_complete_reports_include_sources_history_range_metrics_and_exact_hashes(tmp_path):
    artifacts, paths, manifest, quality = _complete_report_inputs(tmp_path)
    limits = write_model_limits_report(
        artifacts,
        paths,
        _tokenizer_metadata(),
        tmp_path / "model_limits.md",
        runtime=_runtime(),
        secrets=(SECRET,),
    )
    text = limits.read_text(encoding="utf-8")
    assert "Status: **complete**" in text
    assert "Observed rerank logit range: **-0.5 through 31.0**" in text
    assert "largest observed successful batch is **32**" in text
    assert "10,240" in text and "32,768" in text and "4096" in text
    assert "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference" in text
    assert "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference" in text
    assert "https://github.com/pgvector/pgvector#hnsw" in text
    assert "https://github.com/pgvector/pgvector#ivfflat" in text
    assert "2,000" in text and "4,000" in text and "1,200" in text
    assert "P0-T08" in text and "not an exact hard maximum" in text
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = tmp_path / directory / f"{role}.json"
            assert f"({directory}/{role}.json)" in text
            assert hashlib.sha256(historical.read_bytes()).hexdigest() in text
    assert hashlib.sha256(paths["tokenizer_preflight"].read_bytes()).hexdigest() in text

    sample_path = write_jsonl(
        quality.outcomes, tmp_path / "multilingual_samples.jsonl", secrets=(SECRET,)
    )
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    quality_paths["multilingual_samples"] = sample_path
    report = write_multilingual_report(
        quality.outcomes,
        quality.language_summaries,
        manifest,
        quality_paths,
        tmp_path / "multilingual_probe.md",
        runtime=_runtime(),
        secrets=(SECRET,),
    )
    quality_text = report.read_text(encoding="utf-8")
    assert "Status: **complete**" in quality_text
    assert quality_text.count("| en-q") == 4
    assert quality_text.count("| hi-q") == 4
    assert quality_text.count("| mr-q") == 4
    assert "conditional rerank" in quality_text
    assert "No single cross-language quality score" in quality_text
    assert "not statistically significant" in quality_text
    assert "manual Hindi/Marathi translation review remains required" in quality_text
    assert manifest["corpus_sha256"] in quality_text
    assert manifest["queries_sha256"] in quality_text
    assert hashlib.sha256(sample_path.read_bytes()).hexdigest() in quality_text


def test_incomplete_reports_keep_absence_and_tampering_fails_closed(tmp_path):
    artifacts, paths, manifest, _quality = _complete_report_inputs(tmp_path)
    partial_dir = tmp_path / "partial"
    partial_dir.mkdir()
    partial_paths = {}
    for artifact in artifacts[:3]:
        partial_paths[artifact["probe_id"]] = write_probe_result(
            artifact, partial_dir / "embed_rerank_responses"
        )
    partial_paths["tokenizer_preflight"] = write_tokenizer_metadata(
        _tokenizer_metadata(), partial_dir / "tokenizer_preflight.json"
    )
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            target = partial_dir / directory / f"{role}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'{"historical":true}\n')
    report = write_model_limits_report(
        artifacts[:3],
        partial_paths,
        _tokenizer_metadata(),
        partial_dir / "model_limits.md",
        runtime=_runtime(hosted_delta=None, procedure_error="required probe failed"),
        secrets=(SECRET,),
    )
    text = report.read_text(encoding="utf-8")
    assert "Status: **incomplete**" in text
    assert "required probe failed" in text
    assert "Observed rerank logit range: **unavailable**" in text

    quality_paths = {key: value for key, value in partial_paths.items() if key != "tokenizer_preflight"}
    partial_quality = write_multilingual_report(
        [], {}, manifest, quality_paths, partial_dir / "multilingual_probe.md", runtime=_runtime()
    )
    assert "Status: **incomplete**" in partial_quality.read_text(encoding="utf-8")
    assert "Per-language metrics unavailable" in partial_quality.read_text(encoding="utf-8")

    tampered_path = paths["embed-batch-01"]
    tampered_path.write_bytes(tampered_path.read_bytes().replace(b'"sequence": 1', b'"sequence": 9'))
    with pytest.raises(ValueError, match="persisted artifact"):
        write_model_limits_report(
            artifacts,
            paths,
            _tokenizer_metadata(),
            tmp_path / "tampered.md",
            runtime=_runtime(),
            secrets=(SECRET,),
        )
    assert not (tmp_path / "tampered.md").exists()
```

- [ ] **Step 2: Run report tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
```

Expected: collection fails because both report writer imports are missing; writer tests remain unchanged.

- [ ] **Step 3: Implement shared report safety, model-limits evidence, and immutable history links**

Add `hashlib` to standard-library imports. Add `summarize_capability_artifacts` to the capability import
and `summarize_all_languages` to the multilingual import. Append:

```python
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _relative_link(path: Path, report_path: Path) -> str:
    try:
        return path.resolve().relative_to(report_path.parent.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"Evidence artifact is outside report directory: {path}") from exc


def _inventory(artifact_paths: Mapping[str, Path], report_path: Path, secrets) -> list[str]:
    lines = ["| Evidence | Exact-byte SHA-256 |", "|---|---|"]
    for key, path in sorted(artifact_paths.items()):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Evidence artifact is not a regular file: {path}")
        _assert_safe_text(path.read_text(encoding="utf-8"), secrets)
        lines.append(f"| [{key}]({_relative_link(path, report_path)}) | `{_sha256(path)}` |")
    return lines


def _json_block(value: Any, secrets: tuple[str, ...]) -> str:
    return MD_FENCE + "json\n" + _json_payload(value, secrets) + MD_FENCE


def _historical_lines(report_path: Path) -> list[str]:
    lines = []
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            path = report_path.parent / directory / f"{role}.json"
            if not path.is_file():
                raise ValueError(f"Missing immutable P0-T04 first-response evidence: {path}")
            lines.append(
                f"- P0-T04 `{directory}/{role}`: [{role}.json]({directory}/{role}.json); "
                f"SHA-256 `{_sha256(path)}`."
            )
    return lines


def _runtime_lines(runtime: Mapping[str, Any], secrets: tuple[str, ...]) -> list[str]:
    required = {"generated_at", "git_sha", "git_dirty", "python", "platform", "dependencies"}
    if not isinstance(runtime, Mapping) or not required <= set(runtime):
        raise ValueError("Report runtime provenance is incomplete")
    return ["## Runtime", "", _json_block(runtime, secrets), ""]


def write_model_limits_report(
    artifacts: Sequence[Mapping[str, Any]],
    artifact_paths: Mapping[str, Path],
    tokenizer_metadata: Mapping[str, Any],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path:
    safe_artifacts = redact(list(artifacts), secrets=secrets)
    if any(artifact.get("synthetic") is True for artifact in safe_artifacts):
        raise ValueError("Synthetic replay artifacts cannot be written as live model-limits proof")
    expected_paths = {artifact["probe_id"] for artifact in safe_artifacts} | {"tokenizer_preflight"}
    if set(artifact_paths) != expected_paths:
        raise ValueError("Model-limits artifact path inventory mismatch")
    for artifact in safe_artifacts:
        if _read_json(artifact_paths[artifact["probe_id"]]) != artifact:
            raise ValueError("Report input differs from persisted artifact")
        if artifact["outcome"] == "passed" and "input" in artifact["request"]["body"]:
            if artifact["validation"].get("dimensions") != 4096:
                raise ValueError("Live model-limits proof requires native 4096 dimensions")
    _validate_tokenizer_metadata(tokenizer_metadata)
    if _read_json(artifact_paths["tokenizer_preflight"]) != redact(
        tokenizer_metadata, secrets=secrets
    ):
        raise ValueError("Persisted tokenizer metadata differs from report input")

    summary = summarize_capability_artifacts(safe_artifacts)
    complete = summary["complete"] and runtime.get("procedure_error") is None
    status = "complete" if complete else "incomplete"
    largest = summary["largest_successful_batch"]
    largest_text = str(largest) if largest is not None else "unavailable"
    if summary["observed_logit_min"] is None:
        logit_range = "unavailable"
    else:
        logit_range = f"{summary['observed_logit_min']} through {summary['observed_logit_max']}"
    lines = [
        "# P0-T05 embedding/rerank model limits",
        "",
        f"Status: **{status}**",
        "",
        "This is bounded hosted-contract evidence, not an exhaustive undocumented-limit search.",
        "No production chunking, hybrid retrieval, migration, or threshold calibration is selected here.",
        "",
        "## Sources",
        "",
        "- [Embed model overview](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b), "
        "accessed 2026-12-06.",
        "- [Embed inference reference]("
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference), accessed 2026-12-06.",
        "- [Rerank model overview](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b), "
        "accessed 2026-12-06.",
        "- [Rerank inference reference]("
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference), accessed 2026-12-06.",
        "- [Pinned tokenizer model card]("
        "https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16), accessed 2026-12-06.",
        "- [pgvector HNSW limits](https://github.com/pgvector/pgvector#hnsw), accessed 2026-12-06.",
        "- [pgvector IVFFlat limits](https://github.com/pgvector/pgvector#ivfflat), accessed 2026-12-06.",
        "",
        "The overview documents 32,768 model-context tokens; the hosted embed API hypothesis measured",
        "here is 10,240 tokens. Native embedding output is 4096 dimensions. Rerank scores are raw",
        "relevance logits ordered from larger to smaller; numeric score bounds remain undocumented.",
        "",
        "## Immutable P0-T04 dimension evidence",
        "",
        *_historical_lines(path),
        "",
        "## Hosted measurements",
        "",
        f"Measured per-input hosted/template delta: `{runtime.get('hosted_delta', 'unavailable')}`.",
        f"Attempted calls: **{summary['attempted_calls']}**.",
        f"The largest observed successful batch is **{largest_text}**; this is not an exact hard maximum.",
        f"Observed rerank logit range: **{logit_range}**.",
        "",
        "### Batch outcomes",
        "",
        _json_block(summary["batch_outcomes"], secrets),
        "",
        "### Token boundaries",
        "",
        _json_block(summary["token_boundaries"], secrets),
        "",
        "### Rerank route, capacity, and ordering",
        "",
        "Route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.",
        "Capacity 30/31 outcomes and raw response validation follow; no numeric logit bound is inferred.",
        "",
        _json_block(summary["rerank_capacity"], secrets),
        "",
        "### Failures and incomplete observations",
        "",
        f"Procedure error: `{runtime.get('procedure_error') or 'none'}`.",
        "",
        _json_block(
            [
                {"probe_id": item["probe_id"], "outcome": item["outcome"], "error": item["error"]}
                for item in safe_artifacts
                if item["outcome"] != "passed"
            ],
            secrets,
        ),
        "",
        "## Pinned tokenizer preflight",
        "",
        _json_block(tokenizer_metadata, secrets),
        "",
        "## Storage compatibility and downstream ownership",
        "",
        "Unchanged 4096-wide full-precision vectors fit neither pgvector HNSW/IVFFlat `vector`",
        "(2,000 dimensions) nor `halfvec` (4,000 dimensions). This is compatibility evidence only.",
        "P0-T08 retains Qdrant-versus-pgvector and final configuration decisions. Its starting chunk",
        "recommendation remains 1,200 final embedded-input tokens including section path.",
        "",
        "## Limitations",
        "",
        "Batch success establishes support at least through the largest passing rung, not an exact hard",
        "maximum. Token and rerank boundaries apply to this hosted route and procedure only. Observed",
        "logits are not probabilities and do not establish numeric score bounds. Incomplete observations",
        "remain absent; no limit, range, or successful outcome is inferred from missing artifacts.",
        "",
        *_runtime_lines(runtime, secrets),
        "## Exact-byte artifact inventory",
        "",
        *_inventory(artifact_paths, path, secrets),
        "",
    ]
    return _write_new(path, "\n".join(lines), secrets)
```

- [ ] **Step 4: Implement independent multilingual recomputation and incomplete reporting**

Append:

```python
def write_multilingual_report(
    outcomes: Sequence[Mapping[str, Any]],
    summaries: Mapping[str, Mapping[str, Any]],
    fixture_manifest: Mapping[str, Any],
    artifact_paths: Mapping[str, Path],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path:
    safe_outcomes = redact(list(outcomes), secrets=secrets)
    safe_summaries = redact(dict(summaries), secrets=secrets)
    for outcome in safe_outcomes:
        _validate_outcome(outcome)
    query_ids = [outcome["query_id"] for outcome in safe_outcomes]
    if len(set(query_ids)) != len(query_ids):
        raise ValueError("Multilingual report query IDs must be unique")
    if any(f"quality-rerank-{query_id}" not in PROBE_IDS for query_id in query_ids):
        raise ValueError("Multilingual report contains an unknown frozen query")
    complete = len(safe_outcomes) == 12
    if complete:
        if safe_summaries != summarize_all_languages(safe_outcomes):
            raise ValueError("Multilingual summaries differ from independent recomputation")
        if "multilingual_samples" not in artifact_paths:
            raise ValueError("Complete multilingual report requires JSONL samples")
    elif safe_summaries:
        raise ValueError("Incomplete multilingual evidence cannot claim complete language summaries")

    allowed_paths = set(PROBE_IDS) | {"multilingual_samples"}
    if not set(artifact_paths) <= allowed_paths:
        raise ValueError("Multilingual artifact path inventory contains an unknown key")
    required_paths = {f"quality-rerank-{query_id}" for query_id in query_ids}
    if not required_paths <= set(artifact_paths):
        raise ValueError("Multilingual report is missing a quality response artifact")
    if fixture_manifest.get("synthetic") is not True:
        raise ValueError("Multilingual fixture manifest must identify synthetic inputs")
    if fixture_manifest.get("counts") != {"calls": 31, "passages": 18, "queries": 12}:
        raise ValueError("Multilingual fixture manifest counts mismatch")

    status = "complete" if complete else "incomplete"
    if complete:
        metrics = _json_block(safe_summaries, secrets)
    else:
        metrics = "Per-language metrics unavailable until all 12 hosted query outcomes exist."
    lines = [
        "# P0-T05 bounded multilingual dense/rerank probe",
        "",
        f"Status: **{status}**",
        "",
        "Synthetic English/Hindi/Marathi inputs measure preliminary dense-only and conditional rerank",
        "behavior on hosted responses. Gold is never injected into dense top-six candidates.",
        "",
        "## Frozen inputs",
        "",
        f"Passages: **{fixture_manifest['counts']['passages']}**; "
        f"queries: **{fixture_manifest['counts']['queries']}**.",
        f"Corpus SHA-256: `{fixture_manifest['corpus_sha256']}`.",
        f"Queries SHA-256: `{fixture_manifest['queries_sha256']}`.",
        "Sources: `tests/fixtures/nim/embed_rerank/corpus.jsonl` and `queries.jsonl`.",
        "The dataset is synthetic; hosted model responses, when present, are not fixture replay outputs.",
        "",
        "## Per-language metrics",
        "",
        metrics,
        "",
        "Conditional rerank metrics include only queries whose gold entered dense top six. End-to-end",
        "metrics include all queries. Zero conditional denominators remain null, never zero or one.",
        "No single cross-language quality score is reported; per-language denominators remain visible.",
        "",
        "## Per-query outcomes",
        "",
        "| Query | Dense full rank | Dense top-six rank | Gold candidate | Rerank rank | Outcome |",
        "|---|---:|---:|---|---:|---|",
    ]
    for outcome in safe_outcomes:
        lines.append(
            f"| {outcome['query_id']} | {outcome['dense_full_gold_rank']} | "
            f"{outcome['dense_gold_rank']} | {outcome['gold_candidate_present']} | "
            f"{outcome['rerank_gold_rank']} | {outcome['outcome']} |"
        )
    if not safe_outcomes:
        lines.append("| unavailable | unavailable | unavailable | unavailable | unavailable | incomplete |")
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "These 12 synthetic queries are not statistically significant and do not calibrate abstention.",
            "The probe is dense-only at retrieval: no BM25, RRF, production chunking, or hybrid retrieval",
            "is evaluated. Conditional rerank metrics cannot hide absent-gold dense failures. Results do",
            "not select final models, stores, thresholds, or production configuration; P0-T08 retains them.",
            "The manual Hindi/Marathi translation review remains required before broader quality claims.",
            "Incomplete reports contain no inferred per-language metrics or successful query outcomes.",
            "",
            *_runtime_lines(runtime, secrets),
            "## Exact-byte artifact inventory",
            "",
            *_inventory(artifact_paths, path, secrets),
            "",
        ]
    )
    return _write_new(path, "\n".join(lines), secrets)
```

- [ ] **Step 5: Run all evidence tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capability_evidence.py tests/test_p0_t05_evidence.py
```

Expected: all tests pass with zero failures. Complete replay-derived test proof has observed range `-0.5`
through `31.0`; all 12 query rows and three recomputed summaries appear. Partial proof stays incomplete;
artifact tampering fails before report creation. Ruff reports no errors.

- [ ] **Step 6: Verify no live-proof or P0-T04 mutation and run regressions**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py tests/test_p0_t05_probe.py \
  tests/test_p0_t05_fixtures.py tests/test_nim_evidence.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests/verifiers pass with zero failures. Tests use temporary directories only; no real live
proof is created or replaced. Report writers still have no executor/CLI import.

---

### Task 17: Add offline-default replay and separately gated live CLI

**Files:**
- Modify: `apps/api/probe_model_capabilities.py`
- Modify: `tests/test_p0_t05_probe.py`
- Modify: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Offline command remains exactly
  `conda run -n cv python -m apps.api.probe_model_capabilities --output storage/p0-t05-replay`.
- Live command remains exactly the approved `--live --settings storage/p0-t05-live.yaml` command with
  `CITERAG_ALLOW_LIVE_NIM=true` and the exact P0-T05 reason. This task does not authorize running it.
- Replay success marker is exactly `Offline capability replay passed; 31 probes; zero hosted calls.`
- Offline-check success marker consumed by live is `Offline P0-T05 checks passed; zero hosted calls.`
- Every live attempt is persisted immediately. Complete and partial procedures write honest reports;
  any existing live response/report path aborts before transport. No automatic retry or rerun exists.

- [ ] **Step 1: Add failing offline-default, replay-isolation, authorization, and redaction tests**

Merge `from apps.api import probe_model_capabilities as cli` into existing top-level test imports.
Append these helpers/tests to `tests/test_p0_t05_evidence.py`:

```python
def _write_live_settings(root: Path, *, fixtures_only=False):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "p0-t05-live.yaml"
    path.write_text(
        "environment: test\n"
        f"fixtures_only: {str(fixtures_only).lower()}\n"
        "development_user_id: p0-t05-test\n"
        "log_level: INFO\n",
        encoding="utf-8",
    )
    return path


def _authorize_test_environment(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-only-not-a-hosted-credential")
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)


def test_cli_defaults_to_complete_synthetic_replay_without_live_environment(
    tmp_path, monkeypatch, capsys
):
    replay_root = tmp_path / "storage"
    output = replay_root / "p0-t05-replay"
    monkeypatch.setattr(cli, "REPLAY_ROOT", replay_root)
    monkeypatch.setenv("NVIDIA_API_KEY", "must-not-be-used-offline")
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)

    assert cli.main(["--output", str(output)]) == 0
    captured = capsys.readouterr()
    assert cli.REPLAY_SUCCESS in captured.out
    assert "31" in captured.out
    artifacts = sorted((output / "responses").glob("*.json"))
    assert len(artifacts) == 31
    assert all(json.loads(path.read_text(encoding="utf-8"))["synthetic"] is True for path in artifacts)
    assert not (tmp_path / "proof").exists()

    assert cli.main(["--output", str(output)]) == 2
    assert len(list((output / "responses").glob("*.json"))) == 31


def test_live_settings_require_storage_path_key_optin_reason_and_nonfixtures(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(cli, "LIVE_SETTINGS_ROOT", tmp_path / "storage")
    settings_path = _write_live_settings(tmp_path / "storage")
    _authorize_test_environment(monkeypatch)
    assert cli._load_live_settings(settings_path).fixtures_only is False

    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", "wrong reason")
    with pytest.raises(cli.HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        cli._load_live_settings(settings_path)
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)
    monkeypatch.delenv("NVIDIA_API_KEY")
    with pytest.raises(cli.HostedCallError):
        cli._load_live_settings(settings_path)

    _authorize_test_environment(monkeypatch)
    fixture_settings = _write_live_settings(tmp_path / "storage", fixtures_only=True)
    with pytest.raises(cli.HostedCallError):
        cli._load_live_settings(fixture_settings)
    with pytest.raises(cli.HostedCallError, match="storage"):
        cli._load_live_settings(tmp_path / "outside.yaml")


def test_live_requires_successful_current_offline_logs_before_sender(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LIVE_SETTINGS_ROOT", tmp_path / "storage")
    monkeypatch.setattr(cli, "OFFLINE_LOG", tmp_path / "offline.log")
    monkeypatch.setattr(cli, "REPLAY_LOG", tmp_path / "replay.log")
    settings_path = _write_live_settings(tmp_path / "storage")
    _authorize_test_environment(monkeypatch)

    class ForbiddenSender:
        def __init__(self, *args, **kwargs):
            raise AssertionError("transport constructed before offline gates")

    monkeypatch.setattr(cli, "HttpxSender", ForbiddenSender)
    with pytest.raises(ValueError, match="offline"):
        cli._live(settings_path)

    (tmp_path / "offline.log").write_text(cli.OFFLINE_SUCCESS + "\n", encoding="utf-8")
    (tmp_path / "replay.log").write_text(cli.REPLAY_SUCCESS + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest SHA-256"):
        cli._read_successful_logs()
    manifest_hash = hashlib.sha256((cli.FIXTURES / "manifest.json").read_bytes()).hexdigest()
    (tmp_path / "replay.log").write_text(
        cli.REPLAY_SUCCESS + f"\nFixture manifest SHA-256: {manifest_hash}\n", encoding="utf-8"
    )
    cli._read_successful_logs()


def test_live_output_guard_and_main_error_redaction(tmp_path, monkeypatch, capsys):
    proof = tmp_path / "proof"
    proof.mkdir()
    (proof / "model_limits.md").write_text("existing\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        cli._prepare_live_output(proof)
    assert not (proof / "embed_rerank_responses").exists()

    secret = "test-error-secret"
    monkeypatch.setenv("NVIDIA_API_KEY", secret)

    def fail_replay(output):
        raise ValueError(f"unsafe {secret}")

    monkeypatch.setattr(cli, "_replay", fail_replay)
    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert "[REDACTED]" in captured.err
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py -k 'cli or live_'
```

Expected: tests fail with `AttributeError` for missing CLI constants/functions; the executor module
already exists, so this is test failure rather than missing-module collection failure. No transport or
tokenizer loader runs.

- [ ] **Step 3: Implement CLI constants, parser, runtime provenance, and strict local loaders**

Add these imports to `apps/api/probe_model_capabilities.py`, merging with existing executor imports and
preserving isort. Keep `LIVE_REASON` sourced from capabilities, not the P0-T04 transport default:

```python
import argparse
import hashlib
import json
import os
import platform
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from apps.api.config import ConfigurationError, Settings, load_settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.capabilities import (
    FixtureEmbedTokenizer,
    LIVE_REASON,
    NATIVE_EMBED_DIMENSION,
    load_pinned_embed_tokenizer,
)
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_model_limits_report,
    write_multilingual_report,
    write_probe_result,
    write_tokenizer_metadata,
)
from apps.api.nim_gateway.transport import HttpxSender, assert_live_reason
from apps.api.observability import redact
```

Retain existing `Sequence` and fixture-sender imports. Add missing `import sys`,
`from apps.api.nim_gateway.contracts import ContractError`, and add `load_corpus`/`load_queries` to the
existing `packages.eval.p0_multilingual` import before continuing; Step 4 needs them for replay/main.

Append:

```python
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim/embed_rerank"
REPLAY_ROOT = ROOT / "storage"
LIVE_SETTINGS_ROOT = ROOT / "storage"
TOKENIZER_ASSETS = ROOT / "storage/p0-t05-tokenizer"
TOKENIZER_PREFLIGHT = ROOT / "storage/p0-t05-tokenizer-preflight.json"
LIVE_PROOF = ROOT / "proof/P0"
OFFLINE_LOG = LIVE_PROOF / "t05_offline_check.log"
REPLAY_LOG = LIVE_PROOF / "t05_fixture_replay.log"
REPLAY_SUCCESS = "Offline capability replay passed; 31 probes; zero hosted calls."
OFFLINE_SUCCESS = "Offline P0-T05 checks passed; zero hosted calls."
OFFLINE_COMMAND = (
    "set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | "
    "tee proof/P0/t05_offline_check.log && printf '%s\\n' "
    "'Offline P0-T05 checks passed; zero hosted calls.' | tee -a proof/P0/t05_offline_check.log"
)
REPLAY_COMMAND = (
    "set -o pipefail; conda run -n cv python -m apps.api.probe_model_capabilities "
    "--output storage/p0-t05-replay 2>&1 | tee proof/P0/t05_fixture_replay.log"
)
LIVE_COMMAND = (
    "CITERAG_ALLOW_LIVE_NIM=true "
    "CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' "
    "conda run -n cv python -m apps.api.probe_model_capabilities --live "
    "--settings storage/p0-t05-live.yaml"
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="run separately authorized hosted procedure")
    parser.add_argument("--settings", type=Path, default=ROOT / "storage/p0-t05-live.yaml")
    parser.add_argument(
        "--output", type=Path, default=REPLAY_ROOT / "p0-t05-replay", help="fresh replay output only"
    )
    return parser


def _secrets() -> tuple[str, ...]:
    value = os.environ.get("NVIDIA_API_KEY", "")
    return (value,) if value else ()


def _git_sha() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def _git_dirty() -> bool:
    return bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip())


def _runtime() -> dict[str, Any]:
    dependencies = {
        name: version(name)
        for name in ["anyio", "certifi", "h11", "httpcore", "httpx", "idna", "PyYAML", "typing_extensions"]
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "git_sha": _git_sha(),
        "git_dirty": _git_dirty(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
        "dependencies": dependencies,
    }


def _load_strict_json(path: Path) -> Any:
    def reject_constant(value):
        raise ValueError(f"Non-finite JSON constant: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def _print_results(results) -> None:
    for result in results:
        print(
            f"{result.sequence:02d} slot={result.budget_slot:02d} "
            f"{result.probe_id}: {result.outcome}"
        )
```

- [ ] **Step 4: Implement offline replay with synthetic labels and fresh storage-only output**

Append:

```python
def _replay(output: Path) -> int:
    settings = load_settings(ROOT / "config/settings.yaml", environ={})
    if not settings.fixtures_only:
        raise ConfigurationError("Offline replay requires tracked fixtures_only: true")
    resolved = output.resolve()
    if resolved == REPLAY_ROOT.resolve() or not resolved.is_relative_to(REPLAY_ROOT.resolve()):
        raise ValueError("Replay output must be a fresh directory beneath ignored storage/")
    if resolved.exists():
        raise FileExistsError(f"Replay output already exists: {resolved}")

    def persist(result: ProbeResult) -> None:
        write_probe_result(
            {**result.to_dict(), "synthetic": True},
            resolved / "responses",
            secrets=_secrets(),
        )

    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False, on_result=persist)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
    )
    _print_results(outcome.results)
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    print(f"Fixture manifest SHA-256: {manifest_hash}")
    if not outcome.complete or len(outcome.results) != MAX_HOSTED_CALLS:
        raise ValueError(outcome.error or "Offline replay did not complete all 31 probes")
    print(REPLAY_SUCCESS)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _live(args.settings) if args.live else _replay(args.output)
    except (ConfigurationError, ContractError, HostedCallError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {redact(str(exc), secrets=_secrets())}", file=sys.stderr)
        return 2
```

`_live` is resolved when `main` runs, so offline tests can pass before the later live helper exists. The
module entrypoint remains at the end of Task 17 after `_live` is defined.

Run only the offline test:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_evidence.py::test_cli_defaults_to_complete_synthetic_replay_without_live_environment
```

Expected: PASS. Exactly 31 synthetic JSON files are written beneath temporary storage; live-like environment
values do not select live transport. Reusing output returns exit 2 without replacing artifacts.

- [ ] **Step 5: Implement live authorization/log/tokenizer gates and fresh-proof guard**

Append:

```python
def _load_live_settings(path: Path) -> Settings:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    assert_live_reason(settings, expected_reason=LIVE_REASON)
    return settings


def _read_successful_logs() -> None:
    try:
        offline_text = OFFLINE_LOG.read_text(encoding="utf-8")
        replay_text = REPLAY_LOG.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("Successful offline/replay logs are required before live") from exc
    if OFFLINE_SUCCESS not in offline_text:
        raise ValueError("Successful P0-T05 offline check log is required before live")
    if REPLAY_SUCCESS not in replay_text:
        raise ValueError("Successful 31-probe offline replay log is required before live")
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    if f"Fixture manifest SHA-256: {manifest_hash}" not in replay_text:
        raise ValueError("Replay log lacks current fixture manifest SHA-256 review marker")


def _load_live_tokenizer():
    if not TOKENIZER_ASSETS.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer assets must remain beneath ignored storage/")
    if not TOKENIZER_PREFLIGHT.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer preflight must remain beneath ignored storage/")
    metadata = _load_strict_json(TOKENIZER_PREFLIGHT)
    if not isinstance(metadata, dict):
        raise ValueError("Tokenizer preflight must be a JSON object")
    tokenizer = load_pinned_embed_tokenizer(TOKENIZER_ASSETS)
    expected = {
        **tokenizer.metadata(),
        "boundary_preflight_hosted_delta_zero": metadata.get(
            "boundary_preflight_hosted_delta_zero"
        ),
    }
    if metadata != expected:
        raise ValueError("Tokenizer preflight differs from current pinned local assets/runtime")
    return tokenizer, metadata


def _prepare_live_output(root: Path) -> Path:
    responses = root / "embed_rerank_responses"
    final_paths = [
        root / "tokenizer_preflight.json",
        root / "model_limits.md",
        root / "multilingual_probe.md",
        root / "multilingual_samples.jsonl",
    ]
    if responses.exists() or any(path.exists() for path in final_paths):
        raise FileExistsError("P0-T05 live proof already exists; automatic rerun is forbidden")
    root.mkdir(parents=True, exist_ok=True)
    responses.mkdir()
    return responses
```

- [ ] **Step 6: Implement one-shot live orchestration, immediate persistence, reports, and main**

Append:

```python
def _live(settings_path: Path) -> int:
    settings = _load_live_settings(settings_path)
    _read_successful_logs()
    tokenizer, tokenizer_metadata = _load_live_tokenizer()
    manifest = _load_strict_json(FIXTURES / "manifest.json")
    passages = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    responses = _prepare_live_output(LIVE_PROOF)

    def persist(result: ProbeResult) -> None:
        write_probe_result(result.to_dict(), responses, secrets=_secrets())

    with HttpxSender(settings, expected_reason=LIVE_REASON) as sender:
        executor = ProbeExecutor(
            sender,
            live=True,
            secrets=_secrets(),
            on_result=persist,
        )
        outcome = run_procedure(
            executor,
            tokenizer,
            passages,
            queries,
            expected_dimension=NATIVE_EMBED_DIMENSION,
        )

    artifacts = [result.to_dict() for result in outcome.results]
    paths = {
        result.probe_id: responses / f"{result.sequence:02d}-{result.probe_id}.json"
        for result in outcome.results
    }
    paths["tokenizer_preflight"] = write_tokenizer_metadata(
        tokenizer_metadata,
        LIVE_PROOF / "tokenizer_preflight.json",
        secrets=_secrets(),
    )
    runtime = {
        **_runtime(),
        "hosted_delta": outcome.contract.hosted_delta if outcome.contract else None,
        "procedure_error": outcome.error,
    }
    write_model_limits_report(
        artifacts,
        paths,
        tokenizer_metadata,
        LIVE_PROOF / "model_limits.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    quality_outcomes = outcome.quality.outcomes if outcome.quality else []
    quality_summaries = outcome.quality.language_summaries if outcome.quality else {}
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    if quality_outcomes:
        quality_paths["multilingual_samples"] = write_jsonl(
            quality_outcomes,
            LIVE_PROOF / "multilingual_samples.jsonl",
            secrets=_secrets(),
        )
    write_multilingual_report(
        quality_outcomes,
        quality_summaries,
        manifest,
        quality_paths,
        LIVE_PROOF / "multilingual_probe.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    _print_results(outcome.results)
    if not outcome.complete:
        print(f"Live procedure incomplete: {redact(outcome.error, secrets=_secrets())}")
        return 2
    print(
        f"Live capability procedure complete; {len(outcome.results)} probes; "
        "independent verification required."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 7: Run all CLI/evidence tests, complete offline suite, and static safety checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check \
  apps/api/probe_model_capabilities.py apps/api/nim_gateway/capability_evidence.py \
  tests/test_p0_t05_probe.py tests/test_p0_t05_evidence.py
conda run -n cv python scripts/check.py
```

Expected: all tests and checks pass with zero failures; Ruff reports no errors. CLI tests use synthetic
settings and forbidden sender doubles only; no hosted call, real live proof write, or tokenizer download.
Full `scripts/check.py` is offline and ends with its existing success marker; Step 18 captures the P0-T05
log with the exact `OFFLINE_SUCCESS` marker only after reviewing this output.

- [ ] **Step 8: Verify command contract, P0-T04 regressions, and absence of live side effects**

Run:

```bash
conda run -n cv python -m apps.api.probe_model_capabilities --help
conda run -n cv python -m pytest -q tests/test_nim_transport.py tests/test_nim_gateway.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
git status --short
```

Expected: help documents offline default and explicit `--live`; tests and both P0-T04 verifiers pass.
No `proof/P0/embed_rerank_responses/`, P0-T05 live report, or live verification log is generated by tests.
Only planned source/tests/fixtures/spec/plan changes appear. Live execution remains unauthorized until the
later checkpoint explicitly approves the exact command and at-most-31 serial procedure.

## Step 9 Fragment Verification Checklist

- [ ] Task 14 recomputes raw artifacts, observed logit range, required completion, and optional skips.
- [ ] Task 15 writes sanitized deterministic LF-only JSON/JSONL/tokenizer files without overwrites.
- [ ] Task 16 writes complete/incomplete reports with sources, immutable history, limitations, and hashes.
- [ ] Task 17 defaults to 31-probe synthetic replay and gates live mode before sender construction.
- [ ] Exact locked function signatures, CLI commands, success markers, proof paths, and schema keys appear.
- [ ] Live proof requires native 4096 dimensions; replay is explicitly synthetic and storage-only.
- [ ] No test or verification step performs hosted calls, downloads tokenizer assets, commits, or pushes.
- [ ] SC-03, SC-05, SC-08, SC-09, SC-16, SC-23, SC-30, SC-33 through SC-35, and SC-39 through SC-43
  are covered. Actual hosted limits and multilingual quality remain unmeasured.

---

### Task 18: Build independent live-artifact verification and tamper tests

**Files:**
- Create: `proof/P0/verify_p0_t05.py`
- Create: `tests/test_p0_t05_verifier.py`
- Test: existing fixture, response, tokenizer, multilingual, and evidence modules from Tasks 3–16

**Interfaces:**
- Consumes `measure_embed_response`, `measure_rerank_response`, `measurement_validation_data`,
  `calibrate_hosted_delta`, `load_pinned_embed_tokenizer`, `build_rerank_candidates_request`, and pure
  multilingual functions.
- Produces `verify(proof_root: Path, fixture_root: Path, tokenizer: EmbedTokenizer, *,
  require_complete: bool = True) -> dict[str, Any]`.
- The verifier must not import `apps.api.probe_model_capabilities` or
  `apps.api.nim_gateway.capability_evidence`; tests may use those modules only to construct temporary
  synthetic proof.

- [ ] **Step 1: Write temporary-proof acceptance and dependency-direction tests**

Create `tests/test_p0_t05_verifier.py`. The helper deliberately pads fixture embeddings to 4096 dimensions
only in temporary synthetic live-shaped proof; this tests live dimension enforcement without representing
replay as live evidence.

<!-- VERIFIER_TESTS_START -->
```python
import ast
import hashlib
import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REVISION,
    FixtureEmbedTokenizer,
    measure_embed_response,
    measurement_validation_data,
)
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_model_limits_report,
    write_multilingual_report,
    write_probe_result,
    write_tokenizer_metadata,
)
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries

FIXTURES = Path(__file__).parent / "fixtures/nim/embed_rerank"
VERIFIER_PATH = Path(__file__).parents[1] / "proof/P0/verify_p0_t05.py"
SPEC = importlib.util.spec_from_file_location("verify_p0_t05", VERIFIER_PATH)
assert SPEC and SPEC.loader
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)
SECRET = "verifier-test-secret"


def _metadata():
    return {
        "repo_id": "nvidia/Nemotron-3.5-Embed-8B-BF16",
        "revision": PINNED_TOKENIZER_REVISION,
        "local_files_only": True,
        "trust_remote_code": False,
        "add_special_tokens": False,
        "conversation": {
            "system_content": "query: or passage:",
            "user_content": [{"type": "text", "text": "input text"}],
        },
        "asset_sha256": {
            name: hashlib.sha256(name.encode()).hexdigest()
            for name in (
                "tokenizer.json",
                "tokenizer_config.json",
                "chat_template.jinja",
                "processor_config.json",
                "config.json",
                "source.json",
            )
        },
        "dependencies": {
            "transformers": "5.22.1",
            "tokenizers": "0.23.3",
            "huggingface_hub": "2.3.0",
        },
        "repeat_unit": "token",
        "repeat_unit_raw_count": 1,
        "template_counts": {
            "query": {"empty": 2, "one_unit": 3},
            "passage": {"empty": 2, "one_unit": 3},
        },
        "boundary_preflight_hosted_delta_zero": [
            {"target_local": 10240, "raw_count": 10238, "templated_count": 10240, "sha256": "a" * 64},
            {"target_local": 10241, "raw_count": 10239, "templated_count": 10241, "sha256": "b" * 64},
        ],
    }


class _TokenizerDouble(FixtureEmbedTokenizer):
    def metadata(self):
        return {key: value for key, value in _metadata().items() if key != "boundary_preflight_hosted_delta_zero"}


def _runtime(*, partial=False):
    return {
        "generated_at": "2026-12-11T00:00:00.000Z",
        "git_sha": "a" * 40,
        "git_dirty": False,
        "python": "3.12.0",
        "platform": "test-platform",
        "dependencies": {"httpx": "0.28.5"},
        "hosted_delta": 1,
        "procedure_error": "synthetic partial test" if partial else None,
    }


def _write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _make_proof(root, *, limit=None, require_complete=True, contradict_slot_8=False):
    assert not contradict_slot_8 or limit == 8
    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete and outcome.quality
    selected = outcome.results if limit is None else outcome.results[:limit]
    artifacts = []
    paths = {}
    start = datetime(2026, 12, 11, tzinfo=UTC)
    for result in selected:
        artifact = result.to_dict()
        artifact["started_at"] = (start + timedelta(seconds=1.6 * result.sequence)).isoformat(
            timespec="milliseconds"
        ).replace("+00:00", "Z")
        body = artifact["request"]["body"]
        if contradict_slot_8 and artifact["budget_slot"] == 8:
            artifact.update(
                outcome="failed",
                status_code=200,
                response_body={
                    "model": artifact["request"]["model"],
                    "data": [{"index": 0, "embedding": [1.0] + [0.0] * 4095}],
                    "usage": {"total_tokens": 10241},
                },
                error={
                    "kind": "contract_contradiction",
                    "message": "Synthetic successful over-limit response",
                },
                stop_after=True,
            )
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=1, expected_dimension=4096
            )
            artifact["validation"] = measurement_validation_data(measurement)
        if artifact["outcome"] == "passed" and "input" in body:
            for item in artifact["response_body"]["data"]:
                item["embedding"] = (item["embedding"] + [0.0] * 4096)[:4096]
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"]), expected_dimension=4096
            )
            artifact["validation"] = measurement_validation_data(measurement)
        artifacts.append(artifact)
        paths[artifact["probe_id"]] = write_probe_result(artifact, root / "embed_rerank_responses")

    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = root / directory / f"{role}.json"
            historical.parent.mkdir(parents=True, exist_ok=True)
            historical.write_bytes(f'{{"historical":"{directory}/{role}"}}\n'.encode())
    metadata = _metadata()
    paths["tokenizer_preflight"] = write_tokenizer_metadata(metadata, root / "tokenizer_preflight.json")
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    (root / "t05_offline_check.log").write_text(
        "Offline P0-T05 checks passed; zero hosted calls.\n", encoding="utf-8", newline="\n"
    )
    (root / "t05_fixture_replay.log").write_text(
        f"Fixture manifest SHA-256: {manifest_hash}\n"
        "Offline capability replay passed; 31 probes; zero hosted calls.\n",
        encoding="utf-8",
        newline="\n",
    )
    complete = limit is None
    runtime = _runtime(partial=not complete)
    write_model_limits_report(
        artifacts, paths, metadata, root / "model_limits.md", runtime=runtime
    )
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    outcomes = outcome.quality.outcomes if complete else []
    summaries = outcome.quality.language_summaries if complete else {}
    if complete:
        quality_paths["multilingual_samples"] = write_jsonl(
            outcomes, root / "multilingual_samples.jsonl"
        )
    write_multilingual_report(
        outcomes, summaries, manifest, quality_paths, root / "multilingual_probe.md", runtime=runtime
    )
    return verifier.verify(root, FIXTURES, FixtureEmbedTokenizer(), require_complete=require_complete)


def test_complete_live_shaped_proof_passes_and_recomputes_dynamic_quality(tmp_path):
    result = _make_proof(tmp_path)
    assert result["complete"] is True
    assert result["attempted_calls"] == 31
    assert len(result["outcomes"]) == 12
    assert result["observed_logit_min"] == -0.5
    assert result["observed_logit_max"] == 31.0


def test_cli_loads_only_supplied_pinned_tokenizer_and_prints_completion(tmp_path, monkeypatch, capsys):
    _make_proof(tmp_path)
    monkeypatch.setattr(verifier, "load_pinned_embed_tokenizer", lambda path: _TokenizerDouble())
    assert verifier.main(
        ["--proof", str(tmp_path), "--fixtures", str(FIXTURES), "--tokenizer-assets", str(tmp_path)]
    ) == 0
    assert "P0-T05 independent verification passed; 31 attempted calls; complete=true." in capsys.readouterr().out


def test_verifier_has_no_executor_or_report_writer_dependency():
    tree = ast.parse(VERIFIER_PATH.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any(name.startswith("apps.api.probe_model_capabilities") for name in imported)
    assert not any(name.startswith("apps.api.nim_gateway.capability_evidence") for name in imported)
```
<!-- VERIFIER_TESTS_END -->

- [ ] **Step 2: Add dynamic-boundary, tamper, secret, pacing, and partial-proof rejection tests**

Append inside the same test-module region:

<!-- VERIFIER_TESTS_START -->
```python
def test_static_request_and_native_dimension_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    path = tmp_path / "embed_rerank_responses/02-embed-batch-02.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    value["request"]["body"]["input"][0] = "request drift"
    _write_json(path, value)
    with pytest.raises(AssertionError, match="request mismatch"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_native_dimension_and_rerank_order_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    embed = tmp_path / "embed_rerank_responses/01-embed-batch-01.json"
    value = json.loads(embed.read_text(encoding="utf-8"))
    value["response_body"]["data"][0]["embedding"].pop()
    _write_json(embed, value)
    with pytest.raises(ValueError, match="dimension"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_rerank_order_and_dense_outcome_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    rerank = tmp_path / "embed_rerank_responses/20-quality-rerank-en-q01.json"
    value = json.loads(rerank.read_text(encoding="utf-8"))
    value["response_body"]["rankings"].reverse()
    _write_json(rerank, value)
    with pytest.raises(ValueError, match="descending"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_multilingual_samples_cannot_replace_recomputed_dense_outcomes(tmp_path):
    _make_proof(tmp_path)
    path = tmp_path / "multilingual_samples.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    records[0]["dense_top_six"].reverse()
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(AssertionError, match="multilingual samples"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_report_hash_pacing_and_configured_secret_tampering_fail(tmp_path, monkeypatch):
    _make_proof(tmp_path)
    report = tmp_path / "model_limits.md"
    text = report.read_text(encoding="utf-8")
    report.write_text(re.sub(r"(?<=\| `)[0-9a-f]{64}(?=` \|)", "0" * 64, text, count=1), encoding="utf-8")
    with pytest.raises(AssertionError, match="artifact hash"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_send_pacing_tampering_fails(tmp_path):
    _make_proof(tmp_path)
    first = tmp_path / "embed_rerank_responses/01-embed-batch-01.json"
    second = tmp_path / "embed_rerank_responses/02-embed-batch-02.json"
    value = json.loads(second.read_text(encoding="utf-8"))
    value["started_at"] = json.loads(first.read_text(encoding="utf-8"))["started_at"]
    _write_json(second, value)
    with pytest.raises(AssertionError, match="send pacing"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_configured_secret_is_rejected_even_in_report_comment(tmp_path, monkeypatch):
    _make_proof(tmp_path)
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    with (tmp_path / "multilingual_probe.md").open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"<!-- {SECRET} -->\n")
    with pytest.raises(AssertionError, match="Configured credential"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_overlimit_http_200_is_verified_as_terminal_contradiction_not_anticipated(tmp_path):
    result = _make_proof(
        tmp_path, limit=8, require_complete=False, contradict_slot_8=True
    )
    assert result["complete"] is False and result["attempted_calls"] == 8
    assert result["hosted_delta"] == 1
    artifact = json.loads(
        (tmp_path / "embed_rerank_responses/08-embed-token-10241-none.json").read_text(
            encoding="utf-8"
        )
    )
    assert artifact["status_code"] == 200 and artifact["outcome"] == "failed"
    assert artifact["error"]["kind"] == "contract_contradiction"
    assert artifact["validation"]["dimensions"] == 4096
    with pytest.raises(AssertionError, match="complete evidence required"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_partial_proof_is_explicit_and_never_satisfies_default_closure(tmp_path):
    result = _make_proof(tmp_path, limit=3, require_complete=False)
    assert result["complete"] is False and result["attempted_calls"] == 3
    assert result["outcomes"] == []
    with pytest.raises(AssertionError, match="complete evidence required"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())
```
<!-- VERIFIER_TESTS_END -->

- [ ] **Step 3: Run verifier tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_verifier.py
```

Expected: collection fails because `proof/P0/verify_p0_t05.py` does not exist. No socket, tokenizer
download, live proof write, or hosted call occurs.

- [ ] **Step 4: Implement strict loading, request order, measurement, calibration, and pacing**

Create `proof/P0/verify_p0_t05.py` with this first module section:

<!-- VERIFIER_MODULE_START -->
```python
"""Independently verify P0-T05 raw proof; never construct transport or generate evidence."""

import argparse
import hashlib
import json
import math
import os
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.capabilities import (
    LIVE_REASON,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    EmbedTokenizer,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    load_pinned_embed_tokenizer,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
    summarize_capability_artifacts,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS
from apps.api.observability import redact
from packages.eval.p0_multilingual import (
    build_query_outcome,
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    summarize_all_languages,
)
from scripts.check import scan_for_secrets, scan_for_whitespace

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim/embed_rerank"
PROOF = ROOT / "proof/P0"
TOKENIZER_ASSETS = ROOT / "storage/p0-t05-tokenizer"
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")
MD_FENCE = "`" * 3
PROBE_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)
ARTIFACT_KEYS = {
    "schema_version", "task", "reason", "probe_id", "budget_slot", "sequence", "outcome",
    "started_at", "latency_ms", "request", "status_code", "response_headers", "response_body",
    "validation", "error", "stop_after", "retry_count", "fallback_executed",
}
ANTICIPATED_REJECTION_SLOTS = {4, 5, 6, 8, 11}


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _loads(text):
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_object)


def _read_text(path):
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw, f"Evidence must be LF-only with final LF: {path}"
    assert not path.is_symlink(), f"Evidence must be a regular file: {path}"
    return raw.decode("utf-8")


def _read_json(path):
    return _loads(_read_text(path))


def _read_jsonl(path):
    return [_loads(line) for line in _read_text(path).splitlines()]


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_fixtures(fixture_root):
    manifest = _read_json(fixture_root / "manifest.json")
    assert manifest["schema_version"] == 1 and manifest["synthetic"] is True
    assert manifest["counts"] == {"calls": 31, "passages": 18, "queries": 12}
    assert tuple(manifest["probe_ids"]) == PROBE_IDS == tuple(manifest["fixtures"])
    assert manifest["corpus_sha256"] == _sha256(fixture_root / "corpus.jsonl")
    assert manifest["queries_sha256"] == _sha256(fixture_root / "queries.jsonl")
    fixtures = {}
    for probe_id, entry in manifest["fixtures"].items():
        path = fixture_root / entry["file"]
        assert _sha256(path) == entry["sha256"]
        value = _read_json(path)
        assert value["probe_id"] == probe_id and value["synthetic"] is True
        fixtures[probe_id] = value
    return manifest, fixtures


def _request_dict(request):
    return {"model": request.model, "method": request.method, "url": request.url, "body": request.body}


def _load_and_measure_artifacts(proof_root, fixtures, tokenizer):
    response_dir = proof_root / "embed_rerank_responses"
    paths = sorted(response_dir.glob("*.json"))
    assert 1 <= len(paths) <= 31, "P0-T05 requires one through 31 attempted artifacts"
    artifacts = []
    measurements = {}
    hosted_delta = None
    previous_started = None
    previous_slot = 0
    for index, path in enumerate(paths, 1):
        artifact = _read_json(path)
        assert set(artifact) == ARTIFACT_KEYS
        assert artifact["schema_version"] == 1 and artifact["task"] == "P0-T05"
        assert artifact["reason"] == LIVE_REASON
        assert artifact["sequence"] == index and artifact["retry_count"] == 0
        assert artifact["fallback_executed"] is False
        slot = artifact["budget_slot"]
        assert type(slot) is int and previous_slot < slot <= 31
        previous_slot = slot
        probe_id = PROBE_IDS[slot - 1]
        assert artifact["probe_id"] == probe_id
        assert path.name == f"{index:02d}-{probe_id}.json"
        assert artifact["outcome"] in {"passed", "anticipated_rejection", "failed"}
        latency = artifact["latency_ms"]
        assert not isinstance(latency, bool) and isinstance(latency, (int, float))
        assert math.isfinite(latency) and latency >= 0
        started = datetime.fromisoformat(artifact["started_at"].replace("Z", "+00:00"))
        offset = started.utcoffset()
        assert artifact["started_at"].endswith("Z") and offset is not None and offset.total_seconds() == 0
        if previous_started is not None:
            elapsed = (started - previous_started).total_seconds()
            assert elapsed >= MIN_LIVE_START_INTERVAL_SECONDS - 0.001, "live send pacing below 1.6 seconds"
        previous_started = started
        request = artifact["request"]
        assert set(request) == {"model", "method", "url", "body"}
        body = request["body"]
        kind = "embed" if "input" in body else "rerank"
        expected_count = len(body["input"]) if kind == "embed" else len(body["passages"])
        if slot not in {7, 8, 9} and slot < 20:
            assert request == fixtures[probe_id]["request"], f"{probe_id} request mismatch"
        elif slot in {7, 8, 9}:
            expected = fixtures[probe_id]["request"]
            assert {key: request[key] for key in ("model", "method", "url")} == {
                key: expected[key] for key in ("model", "method", "url")
            }
            assert len(body["input"]) == 1
            assert {key: value for key, value in body.items() if key != "input"} == {
                key: value for key, value in expected["body"].items() if key != "input"
            }
            assert hosted_delta is not None, "boundary attempted before hosted-delta calibration"
            predicted = tokenizer.templated_count(body["input"][0], input_type="passage") + hosted_delta
            assert predicted == {7: 10240, 8: 10241, 9: 10241}[slot], "boundary token count mismatch"
        headers = artifact["response_headers"]
        assert isinstance(headers, dict) and set(headers) <= ALLOWED_RESPONSE_HEADERS
        assert all(isinstance(key, str) and isinstance(value, str) for key, value in headers.items())
        outcome = artifact["outcome"]
        status = artifact["status_code"]
        successful_status = type(status) is int and 200 <= status < 300
        successful_contradiction = slot == 8 and outcome == "failed" and successful_status
        if outcome == "passed" or successful_contradiction:
            assert successful_status
            if outcome == "passed":
                assert slot != 8, "successful 10,241 NONE must be a contract contradiction"
                assert artifact["error"] is None and artifact["stop_after"] is False
            else:
                assert isinstance(artifact["error"], dict)
                assert artifact["error"].get("kind") == "contract_contradiction"
                assert artifact["stop_after"] is True
            if kind == "embed":
                measurement = measure_embed_response(
                    artifact["response_body"], expected_count=expected_count,
                    expected_dimension=NATIVE_EMBED_DIMENSION,
                )
                assert measurement.observed_model in {None, request["model"]}
                if slot != 9:
                    hosted_delta = calibrate_hosted_delta(
                        tokenizer, body["input"], input_type=body["input_type"],
                        usage=measurement.usage or {}, known_delta=hosted_delta,
                    )
                else:
                    assert (measurement.usage or {}).get("total_tokens") == 10240
            else:
                measurement = measure_rerank_response(
                    artifact["response_body"], expected_count=expected_count
                )
                assert measurement.observed_model in {None, request["model"]}
            assert artifact["validation"] == measurement_validation_data(measurement)
            measurements[slot] = measurement
        else:
            assert artifact["validation"] == {}
            if outcome == "anticipated_rejection":
                assert artifact["error"] is None
                assert slot in ANTICIPATED_REJECTION_SLOTS
                assert status in {400, 413, 422}
                assert artifact["stop_after"] is False
            else:
                assert isinstance(artifact["error"], dict)
                assert artifact["stop_after"] is True
                assert not (
                    slot in ANTICIPATED_REJECTION_SLOTS and status in {400, 413, 422}
                ), "anticipated HTTP rejection was mislabeled as failure"
        if artifact["stop_after"]:
            assert index == len(paths), "terminal result has later hosted attempts"
        artifacts.append(artifact)
    return artifacts, measurements, hosted_delta
```
<!-- VERIFIER_MODULE_END -->

The `0.001` tolerance covers millisecond timestamp serialization only; executor monotonic spacing remains
exactly at least 1.6 seconds. Slots 20–31 are intentionally deferred because their passages depend on real
dense rankings.

- [ ] **Step 5: Implement live dense-candidate, outcome, report, hash, and log verification**

Append:

<!-- VERIFIER_MODULE_START -->
```python
def _verify_dynamic_quality(proof_root, fixture_root, artifacts, measurements):
    passages = load_corpus(fixture_root / "corpus.jsonl")
    queries = load_queries(fixture_root / "queries.jsonl")
    by_slot = {item["budget_slot"]: item for item in artifacts}
    embedding_slots = set(range(12, 20))
    if not all(slot in measurements for slot in embedding_slots):
        assert not set(range(20, 32)).intersection(by_slot), "quality rerank lacks complete embeddings"
        return []
    passage_vectors = {}
    offset = 0
    for slot, size in zip(range(12, 17), (4, 4, 4, 4, 2)):
        vectors = measurements[slot].vectors_by_input
        assert len(vectors) == size
        for passage, vector in zip(passages[offset : offset + size], vectors):
            passage_vectors[passage.passage_id] = vector
        offset += size
    query_vectors = {}
    for slot in range(17, 20):
        vectors = measurements[slot].vectors_by_input
        for query, vector in zip(queries[(slot - 17) * 4 : (slot - 16) * 4], vectors):
            query_vectors[query.query_id] = vector
    passage_by_id = {item.passage_id: item for item in passages}
    rerank_contract = load_contracts().for_role("rerank")
    outcomes = []
    for index, query in enumerate(queries):
        slot = 20 + index
        if slot not in by_slot:
            break
        artifact = by_slot[slot]
        ranking = rank_passages(query_vectors[query.query_id], passages, passage_vectors)
        candidates = select_dense_candidates(ranking)
        expected = build_rerank_candidates_request(
            rerank_contract,
            query.text,
            [passage_by_id[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
        assert artifact["request"] == _request_dict(expected), f"{artifact['probe_id']} request mismatch"
        if artifact["outcome"] != "passed":
            assert artifact["outcome"] == "failed" and artifact["stop_after"]
            break
        outcomes.append(
            build_query_outcome(query, ranking, measurements[slot].data["rankings"])
        )
    return outcomes


def _section_json(text, heading):
    section = text.split(heading, 1)[1]
    return _loads(section.split(MD_FENCE + "json\n", 1)[1].split("\n" + MD_FENCE, 1)[0])


def _verify_inventory(report, report_path, expected):
    rows = re.findall(r"\| \[([^]]+)\]\(([^)]+)\) \| `([0-9a-f]{64})` \|", report)
    assert {key for key, _link, _digest in rows} == set(expected), "report inventory mismatch"
    for key, link, digest in rows:
        path = expected[key]
        assert (report_path.parent / link).resolve() == path.resolve()
        assert _sha256(path) == digest, f"artifact hash mismatch: {key}"


def _verify_immutable_history(proof_root, model_report):
    pattern = re.compile(
        r"- P0-T04 `(model_responses|mistral_model_responses)/(embed|rerank)`: "
        r"\[[^]]+\]\(([^)]+)\); SHA-256 `([0-9a-f]{64})`\."
    )
    rows = pattern.findall(model_report)
    assert len(rows) == 4
    assert {(directory, role) for directory, role, _link, _digest in rows} == {
        (directory, role)
        for directory in ("model_responses", "mistral_model_responses")
        for role in ("embed", "rerank")
    }
    for directory, role, link, digest in rows:
        path = proof_root / directory / f"{role}.json"
        assert link == f"{directory}/{role}.json" and _sha256(path) == digest


def _verify_reports(proof_root, fixture_root, manifest, artifacts, outcomes, summary, require_complete):
    model_path = proof_root / "model_limits.md"
    quality_path = proof_root / "multilingual_probe.md"
    model = _read_text(model_path)
    quality = _read_text(quality_path)
    paths = {
        item["probe_id"]: proof_root / "embed_rerank_responses" / f"{item['sequence']:02d}-{item['probe_id']}.json"
        for item in artifacts
    }
    model_paths = {**paths, "tokenizer_preflight": proof_root / "tokenizer_preflight.json"}
    sample_path = proof_root / "multilingual_samples.jsonl"
    quality_paths = dict(paths)
    if sample_path.exists():
        quality_paths["multilingual_samples"] = sample_path
    _verify_inventory(model, model_path, model_paths)
    _verify_inventory(quality, quality_path, quality_paths)
    _verify_immutable_history(proof_root, model)
    for url in (
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b",
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference",
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b",
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference",
        "https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16",
        "https://github.com/pgvector/pgvector#hnsw",
        "https://github.com/pgvector/pgvector#ivfflat",
    ):
        assert url in model
    assert _section_json(model, "### Batch outcomes") == summary["batch_outcomes"]
    assert _section_json(model, "### Token boundaries") == summary["token_boundaries"]
    assert _section_json(model, "### Rerank route, capacity, and ordering") == summary["rerank_capacity"]
    largest = summary["largest_successful_batch"]
    largest = "unavailable" if largest is None else str(largest)
    assert f"The largest observed successful batch is **{largest}**; this is not an exact hard maximum." in model
    if summary["observed_logit_min"] is None:
        observed = "unavailable"
    else:
        observed = f"{summary['observed_logit_min']} through {summary['observed_logit_max']}"
    assert f"Observed rerank logit range: **{observed}**." in model
    assert f"Attempted calls: **{summary['attempted_calls']}**." in model
    assert "2,000 dimensions" in model and "4,000 dimensions" in model
    assert "P0-T08 retains Qdrant-versus-pgvector" in model
    offline = _read_text(proof_root / "t05_offline_check.log")
    replay = _read_text(proof_root / "t05_fixture_replay.log")
    assert "Offline P0-T05 checks passed; zero hosted calls." in offline
    assert "Offline capability replay passed; 31 probes; zero hosted calls." in replay
    manifest_hash = _sha256(fixture_root / "manifest.json")
    assert f"Fixture manifest SHA-256: {manifest_hash}" in replay
    assert f"Corpus SHA-256: `{manifest['corpus_sha256']}`." in quality
    assert f"Queries SHA-256: `{manifest['queries_sha256']}`." in quality
    if len(outcomes) == 12:
        records = _read_jsonl(sample_path)
        assert records == outcomes, "multilingual samples differ from independent recomputation"
        assert _section_json(quality, "## Per-language metrics") == summarize_all_languages(outcomes)
        assert "Status: **complete**" in quality
        for outcome in outcomes:
            row = (
                f"| {outcome['query_id']} | {outcome['dense_full_gold_rank']} | "
                f"{outcome['dense_gold_rank']} | {outcome['gold_candidate_present']} | "
                f"{outcome['rerank_gold_rank']} | {outcome['outcome']} |"
            )
            assert row in quality
    else:
        assert not sample_path.exists()
        assert "Status: **incomplete**" in quality and "Per-language metrics unavailable" in quality
    complete = (
        summary["complete"] and len(outcomes) == 12
        and "Status: **complete**" in model and "Status: **complete**" in quality
        and "Procedure error: `none`." in model
    )
    if require_complete:
        assert complete, "complete evidence required; partial proof cannot close P0-T05"
    return complete


def _verify_security(proof_root, artifacts):
    paths = [
        proof_root / "model_limits.md",
        proof_root / "multilingual_probe.md",
        proof_root / "tokenizer_preflight.json",
        proof_root / "t05_offline_check.log",
        proof_root / "t05_fixture_replay.log",
        Path(__file__),
    ]
    paths.extend(
        proof_root / "embed_rerank_responses" / f"{item['sequence']:02d}-{item['probe_id']}.json"
        for item in artifacts
    )
    samples = proof_root / "multilingual_samples.jsonl"
    if samples.exists():
        paths.append(samples)
    assert not scan_for_secrets(paths), "provider credential or private key in proof"
    assert not scan_for_whitespace(paths), "trailing whitespace in proof"
    key = os.environ.get("NVIDIA_API_KEY")
    for path in paths:
        text = path.read_text(encoding="utf-8") if path == Path(__file__) else _read_text(path)
        assert not UNREDACTED_BEARER.search(text), f"Unredacted bearer value in {path.name}"
        if key:
            assert key not in text, f"Configured credential in {path.name}"
```
<!-- VERIFIER_MODULE_END -->

- [ ] **Step 6: Implement public verification entrypoint, pinned-tokenizer identity check, and CLI**

Append:

<!-- VERIFIER_MODULE_START -->
```python
def verify(
    proof_root: Path,
    fixture_root: Path,
    tokenizer: EmbedTokenizer,
    *,
    require_complete: bool = True,
) -> dict[str, Any]:
    manifest, fixtures = _load_fixtures(fixture_root)
    artifacts, measurements, hosted_delta = _load_and_measure_artifacts(proof_root, fixtures, tokenizer)
    summary = summarize_capability_artifacts(artifacts)
    outcomes = _verify_dynamic_quality(proof_root, fixture_root, artifacts, measurements)
    report_complete = _verify_reports(
        proof_root, fixture_root, manifest, artifacts, outcomes, summary, require_complete
    )
    _verify_security(proof_root, artifacts)
    return {
        **summary,
        "hosted_delta": hosted_delta,
        "outcomes": outcomes,
        "complete": report_complete,
    }


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proof", type=Path, default=PROOF)
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--tokenizer-assets", type=Path, default=TOKENIZER_ASSETS)
    parser.add_argument("--allow-incomplete", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    secrets = (os.environ["NVIDIA_API_KEY"],) if os.environ.get("NVIDIA_API_KEY") else ()
    try:
        tokenizer = load_pinned_embed_tokenizer(args.tokenizer_assets)
        metadata = _read_json(args.proof / "tokenizer_preflight.json")
        expected = {
            **tokenizer.metadata(),
            "boundary_preflight_hosted_delta_zero": metadata.get("boundary_preflight_hosted_delta_zero"),
        }
        assert metadata == expected, "Tokenizer preflight differs from pinned local assets/runtime"
        result = verify(
            args.proof, args.fixtures, tokenizer, require_complete=not args.allow_incomplete
        )
    except (AssertionError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {redact(str(exc), secrets=secrets)}")
        return 2
    label = "independent verification" if result["complete"] else "partial artifact verification"
    print(
        f"P0-T05 {label} passed; {result['attempted_calls']} attempted calls; "
        f"complete={str(result['complete']).lower()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```
<!-- VERIFIER_MODULE_END -->

`--allow-incomplete` prints `complete=false` and is diagnostic only. Default verification and closure require
complete raw artifacts, all 12 outcomes, both complete reports, and no procedure error.

- [ ] **Step 7: Run verifier GREEN, lint, regressions, and socket-safety checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_verifier.py
conda run -n cv python -m ruff check proof/P0/verify_p0_t05.py tests/test_p0_t05_verifier.py
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_verifier.py tests/test_p0_t05_evidence.py tests/test_p0_t05_probe.py \
  tests/test_hosted_smoke_verifier.py
conda run -n cv python scripts/check.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; routine checks end with
`Offline checks passed; no hosted model procedure was invoked.` Temporary synthetic proof remains under
pytest directories, not `proof/P0/`. No real tokenizer load or hosted call occurs.

### Task 19: Capture offline gates and stop at explicit live authorization

**Files:**
- Create after Tasks 1–18: `proof/P0/t05_offline_check.log`
- Create after Tasks 1–18: `proof/P0/t05_fixture_replay.log`
- Review: `tests/fixtures/nim/embed_rerank/{corpus.jsonl,queries.jsonl,manifest.json}`
- Review: `storage/p0-t05-tokenizer-preflight.json` and ignored tokenizer assets
- No live response or report may exist before approval

**Interfaces:**
- Consumes exact `OFFLINE_SUCCESS`, `REPLAY_SUCCESS`, current manifest SHA-256, and pinned tokenizer
  metadata required by Task 17.
- Produces fresh logs and a review checkpoint, not hosted evidence.

- [ ] **Step 1: Run full credential-free offline gate and append marker only after success**

From repository root in Bash, run exactly:

```bash
set -o pipefail; env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/t05_offline_check.log && \
  printf '%s\n' 'Offline P0-T05 checks passed; zero hosted calls.' | \
  tee -a proof/P0/t05_offline_check.log
```

Expected: pipeline exits zero, existing `Offline checks passed; no hosted model procedure was invoked.`
appears, then exact P0-T05 marker is appended. `pipefail` and `&&` prevent a failed suite from acquiring
the marker. Do not edit the log afterward.

- [ ] **Step 2: Run one complete fresh deterministic replay and capture its log**

Confirm `storage/p0-t05-replay` does not exist; if it exists, stop for inspection rather than deleting or
reusing it. Then run:

```bash
test ! -e storage/p0-t05-replay
set -o pipefail; env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -m apps.api.probe_model_capabilities \
  --output storage/p0-t05-replay 2>&1 | tee proof/P0/t05_fixture_replay.log
```

Expected: exactly 31 synthetic replay artifacts, `Fixture manifest SHA-256: <current digest>`, and
`Offline capability replay passed; 31 probes; zero hosted calls.` No sleep, network, credential, or live
proof write occurs. Replay output is not acceptable live proof.

- [ ] **Step 3: Re-run immutable P0-T04 verifiers and prove byte-preservation scope**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --exit-code -- \
  proof/P0/model_responses proof/P0/mistral_model_responses \
  proof/P0/hosted_smoke.md proof/P0/mistral_hosted_smoke.md
git check-attr text whitespace -- \
  proof/P0/model_limits.md proof/P0/multilingual_probe.md \
  proof/P0/multilingual_samples.jsonl proof/P0/tokenizer_preflight.json \
  proof/P0/embed_rerank_responses/01-embed-batch-01.json \
  proof/P0/t05_offline_check.log proof/P0/t05_fixture_replay.log proof/P0/t05_live_verification.log
```

Expected: both historical evidence sets pass; immutable paths have no diff; new P0-T05 proof paths have
`text: unset` from scoped `-text` rules. Existing P0-T04 `.gitattributes` lines remain unchanged.

- [ ] **Step 4: Review frozen multilingual inputs and isolated pinned tokenizer**

Print only hashes and nonsecret synthetic fixture text for review:

```bash
sha256sum \
  tests/fixtures/nim/embed_rerank/corpus.jsonl \
  tests/fixtures/nim/embed_rerank/queries.jsonl \
  tests/fixtures/nim/embed_rerank/manifest.json
conda run -n cv python - <<'PY'
from pathlib import Path
from packages.eval.p0_multilingual import load_corpus, load_queries

root = Path("tests/fixtures/nim/embed_rerank")
passages = load_corpus(root / "corpus.jsonl")
queries = load_queries(root / "queries.jsonl")
assert len(passages) == 18 and len(queries) == 12
for passage in passages:
    print(passage.passage_id, passage.language, passage.text)
for query in queries:
    print(query.query_id, query.language, query.gold_passage_id, query.text)
PY
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -I - <<'PY'
import sys

sys.path.insert(0, "E:/RAG")
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REVISION,
    load_pinned_embed_tokenizer,
)

tokenizer = load_pinned_embed_tokenizer(Path("storage/p0-t05-tokenizer"))
current = tokenizer.metadata()
saved = json.loads(Path("storage/p0-t05-tokenizer-preflight.json").read_text(encoding="utf-8"))
expected = {
    **current,
    "boundary_preflight_hosted_delta_zero": saved.get("boundary_preflight_hosted_delta_zero"),
}
assert saved == expected and current["revision"] == PINNED_TOKENIZER_REVISION
boundaries = saved["boundary_preflight_hosted_delta_zero"]
assert [row["templated_count"] for row in boundaries] == [10240, 10241]
print(json.dumps({
    "revision": current["revision"],
    "dependencies": current["dependencies"],
    "asset_sha256": current["asset_sha256"],
    "boundaries": boundaries,
}, indent=2))
PY
```

Review all 18 passages, 12 questions, one-gold labels, near-miss/unqueried distractors, and Hindi/Marathi
translations. Record reviewer outcome in the authorization request. If competent manual translation review
remains unavailable, state that limitation explicitly; do not claim translations were validated. Any
text/hash drift requires renewed fixture tests and review. Any tokenizer identity/count mismatch stops
before live settings or transport.

- [ ] **Step 5: Present exact one-shot live procedure for separate approval**

Before presenting the checkpoint, verify live output paths do not exist and ignored settings has
`fixtures_only: false` without printing any environment value:

```bash
test ! -e proof/P0/embed_rerank_responses
test ! -e proof/P0/model_limits.md
test ! -e proof/P0/multilingual_probe.md
test ! -e proof/P0/multilingual_samples.jsonl
test ! -e proof/P0/tokenizer_preflight.json
test ! -e proof/P0/t05_live_verification.log
conda run -n cv python - <<'PY'
from pathlib import Path
from apps.api.config import load_settings

path = Path("storage/p0-t05-live.yaml")
settings = load_settings(path)
assert path.resolve().is_relative_to(Path("storage").resolve())
assert settings.fixtures_only is False
print("Live settings shape passed; no credential was read from settings or printed.")
PY
```

Present this exact command and budget for separate user approval; do not execute it in this task:

```bash
CITERAG_ALLOW_LIVE_NIM=true \
CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' \
conda run -n cv python -m apps.api.probe_model_capabilities --live --settings storage/p0-t05-live.yaml
```

Approval request must state:

- At most 31 serial hosted attempts; at least 1.6 seconds between send starts (at most 37.5 starts/minute).
- Zero retries/fallbacks/reruns; terminal stop on policy/contract failures; immediate sanitized persistence.
- Slots 1–6 batch ladder, 7–9 token boundaries, 10–11 rerank capacity, 12–19 quality embeddings, and
  20–31 six-candidate reranks.
- Fresh offline/replay log paths, fixture hash/review result, pinned revision, and unresolved
  translation-review limitation if applicable.

Approval of planning or implementation is not approval of this command. If live exits incomplete, stop and
report preserved partial artifacts; another run requires new explicit authorization.

### Task 20: Verify real proof, inspect findings, and apply honest closure

**Files:**
- Create by authorized live run: `proof/P0/embed_rerank_responses/*.json`
- Create by authorized live run: `proof/P0/tokenizer_preflight.json`, `model_limits.md`,
  `multilingual_probe.md`, and `multilingual_samples.jsonl` under `proof/P0/`
- Create by final verification: `proof/P0/t05_live_verification.log`
- Modify after verification: `TASKS.md`
- Modify after verification: `DECISION.md`
- Do not modify P0-T04 evidence, `PRD.md`, or P0-T06

**Interfaces:**
- Consumes real raw artifacts and independent `verify_p0_t05.py` output.
- Produces evidence-linked review state; committed `done` still requires separately authorized proof commit.

- [ ] **Step 1: Run independent default verification against real pinned assets**

After the one authorized live command finishes, do not rerun it. If it produced partial proof, use
`--allow-incomplete` only for diagnosis. For complete closure, run:

```bash
set -o pipefail; env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python proof/P0/verify_p0_t05.py \
  --tokenizer-assets storage/p0-t05-tokenizer 2>&1 | tee proof/P0/t05_live_verification.log
```

Expected closure marker:
`P0-T05 independent verification passed; <attempted> attempted calls; complete=true.` Attempted count may
be below 31 only for valid optional upper-ladder skips; an anticipated slot-11 rejection remains attempted.
A partial marker, verifier error, invalid
response, inconsistent usage, wrong dense candidate, report drift, secret, or missing artifact blocks closure.

- [ ] **Step 2: Re-run final offline and immutable regressions without invoking live**

Run:

```bash
conda run -n cv python scripts/check.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --exit-code -- \
  proof/P0/model_responses proof/P0/mistral_model_responses \
  proof/P0/hosted_smoke.md proof/P0/mistral_hosted_smoke.md
git diff --check
conda run -n cv python - <<'PY'
import os
from pathlib import Path

from scripts.check import scan_for_secrets, scan_for_whitespace

paths = [
    Path("proof/P0/t05_live_verification.log"),
    *Path("proof/P0/embed_rerank_responses").glob("*.json"),
]
assert not scan_for_secrets(paths)
assert not scan_for_whitespace(paths)
key = os.environ.get("NVIDIA_API_KEY")
assert not key or all(key not in path.read_text(encoding="utf-8") for path in paths)
print("Final live-log and response secret scans passed.")
PY
```

Expected: all checks pass and P0-T04 bytes remain unchanged. Do not edit generated artifacts to make hashes
pass; stop and preserve the failure evidence instead.

- [ ] **Step 3: Inspect actual measurements and record limitations without resolving decisions**

Read `model_limits.md`, `multilingual_probe.md`, all 12 JSONL outcomes, and failures. Confirm reports
distinguish:

- native measured 4096 dimensions from pgvector `vector` 2,000 and `halfvec` 4,000 index limits;
- 32,768 model-context overview from hosted 10,240-token API hypothesis and observed 10,240/10,241 behavior;
- largest observed successful batch from an exact undocumented maximum;
- rerank 30/31 observed capacity from an undocumented hard maximum;
- observed raw logit minimum/maximum from numeric bounds or probabilities;
- preliminary 12-query dense-only synthetic quality from statistically significant or production hybrid
  evaluation;
- conditional rerank denominators from end-to-end denominators; gold-not-retrieved remains visible;
- tokenizer provenance, hosted delta, runtime, failures, missing observations, and unresolved manual
  translation review.

Do not infer a quality threshold, select Qdrant/pgvector, choose final chunking, or claim
cross-lingual/general-domain quality. D-P0-03/04/05 receive evidence only; P0-T08 retains final choices.

- [ ] **Step 4: Update task tracking to verified review state before commit authorization**

Only after Steps 1–3 pass, update the single P0-T05 row/section in `TASKS.md`:

- Set status to `in_review`, not `done`, while real proof remains uncommitted.
- Check each of the four P0-T05 step boxes only when its corresponding real evidence passed; leave any
  unmet box unchecked and record the blocker.
- Link `model_limits.md`, `multilingual_probe.md`, `multilingual_samples.jsonl`, all three logs, and
  `verify_p0_t05.py`.
- Record actual attempted-call count, zero retries/fallbacks, measured findings, and explicit limitations.
  Do not copy anticipated fixture outcomes into live result fields.
- Leave P0-T06 and all other task rows unchanged.

Run:

```bash
git diff --check
git diff -- TASKS.md
```

Expected: only P0-T05 tracking and evidence links change. No `done` claim appears before an authorized
commit contains required real proof.

- [ ] **Step 5: Append evidence/history while preserving open decision ownership**

In `DECISION.md`, update only D-P0-03, D-P0-04, and D-P0-05 evidence/history material with dated links to
`model_limits.md`, `multilingual_probe.md`, `tokenizer_preflight.json`, and final verification log.
Summarize measured dimensions, boundaries, tokenizer, rerank route/capacity/order/range, and bounded quality
as applicable.

Keep each status exactly `open (**Open — P0 gate**)`. Keep P0-T08 as final selection/configuration owner.
Do not change D-P0-01 or D-P0-02; P0-T07 terms/status verification and P0-T08 model/fallback choices remain
separate. No store, model, fallback, chunk, threshold, or production retrieval decision is resolved here.

Run:

```bash
git diff --check
git diff -- DECISION.md
```

Expected: evidence links/history only; all three statuses and decision ownership remain open.

- [ ] **Step 6: Stop for commit/push authorization and final committed-closure check**

Review `git status --short` and the complete scoped diff. Confirm no `.env`, settings, tokenizer asset,
ignored replay output, credential, or unplanned file is staged. Do not stage, commit, push, or open a PR
in this task.

Request separate authorization naming the exact source/tests/fixtures/proof/plan/TASKS/DECISION paths to
commit and whether to push. After such authorization, rerun `scripts/check.py`, both P0-T04 verifiers, and
default P0-T05 verification immediately before committing. Only after required real proof is included in
the authorized commit may P0-T05 status become `done`; if push/CI is authorized, verify that result before
reporting remote closure. Never mark P0-T05 `done` merely because working-tree evidence passed.

Stop after reporting verified state. Do not start P0-T06, resolve D-P0-03/04/05, perform another hosted run,
or create a PR without separate explicit approval.

## Step 10 Fragment Verification Checklist

- [ ] SC-02: both immutable P0-T04 evidence sets are verified and protected before/after live proof.
- [ ] SC-20–SC-22: pinned tokenizer identity, hosted delta, and 10,240/10,241 counts are recomputed.
- [ ] SC-31–SC-35: frozen multilingual inputs, dynamic dense candidates, all outcomes/metrics, and
  limitations are independently checked.
- [ ] SC-36–SC-39: stop behavior, 31-call ceiling, 1.6-second pacing, headers, exact bytes, and secrets
  are checked.
- [ ] SC-40–SC-43: raw artifacts, reports, three logs, links, exact-byte hashes, and independent verifier
  are covered.
- [ ] SC-44–SC-48: honest partial/complete states, explicit live/commit authorization, invalid-input
  evidence, and open P0-T08 decisions are preserved.
- [ ] Dynamic live token strings and dense-selected rerank bodies are not blindly compared with fixture
  bodies.
- [ ] No implementation, hosted call, commit, push, PR, or next task is performed by writing this planning fragment.

---

# P0-T05 Spec Coverage Matrix

**Purpose:** Working coverage matrix for the detailed P0-T05 implementation plan. This is not an implementation-completion record.

**Requirements authority:** `PRD.md`; approved design: `docs/superpowers/specs/2026-12-06-p0-t05-embed-rerank-design.md`; task acceptance: `TASKS.md` P0-T05; decision ownership: `DECISION.md` D-P0-03/04/05.

**Planning status:** All implementation and verification rows below are planned. No P0-T05 branch, code, fixture, proof, hosted call, commit, or push is asserted by this matrix.

## Requirement mapping

| ID | Source | Requirement | Planned implementation task | Planned verification and evidence |
| --- | --- | --- | --- | --- |
| SC-01 | Spec §1; TASKS P0-T05 | Measure embed/rerank contracts and bounded English/Hindi/Marathi quality without starting later tasks. | Global constraints; offline implementation tasks; separately authorized live task; closure task. | Full offline gate, explicit live checkpoint, final evidence review. P0-T06 remains untouched. |
| SC-02 | Spec §1 | Preserve immutable P0-T04 current and historical evidence. | Global constraints; evidence task; final verification task. | Run existing independent verifier against original Ultra and current Mistral evidence; compare recorded hashes before and after P0-T05. |
| SC-03 | Spec §1, §2; D-P0-03 | Reuse the original first real embedding response's 4096 dimensions and independently reproduced current dimension; require consistency in every new live response. | Capability measurement task; live contract phase; model-limits report task. | Offline dimension fixtures plus live response validation; `proof/P0/model_limits.md` links and hashes for both P0-T04 responses. |
| SC-04 | Spec §1, §9; D-P0-03/04/05 | Do not implement production chunking, hybrid retrieval, migrations, threshold calibration, full P5 evaluation, or P0-T06; do not resolve D-P0-02. | Global constraints and closure task. | Diff/file-scope review; decisions remain open; no production configuration migration. |
| SC-05 | Spec §2, §8 | Record official NVIDIA/Hugging Face/pgvector sources and access dates, including the 32,768 overview versus 10,240 hosted-input discrepancy. | Documentation provenance and model-limits evidence task. | Source-link checks in `proof/P0/model_limits.md` and independent verifier. |
| SC-06 | Spec §2, §4 | Test the hosted 10,240-token API hypothesis; do not copy the 32,768 model-context value into chunk configuration. | Tokenizer/calibration task; token-boundary live phase. | Exact 10,240 `NONE` success, 10,241 `NONE` anticipated rejection, and 10,241 `END` truncation-consistent usage, or an explicit blocking contradiction. |
| SC-07 | Spec §2, §5 | Preserve native float output, omit `dimensions`, support `input_type=query|passage`, and keep production `truncate=NONE`. | Request-builder task; batch and quality request phases. | Exact request assertions in unit tests, fixture replay, raw live artifacts, and independent request-order verification. |
| SC-08 | Spec §2, §5; D-P0-05 | Verify the existing rerank route, 10,240-token pair documentation, raw-logit semantics, candidate capacity, and observed numeric range without assuming undocumented bounds. | Rerank builder/validator task; 30/31-candidate phase; evidence aggregation task. | Exact route/request assertions, capacity artifacts, finite-logit checks, observed min/max report, explicit no-calibration limitation. |
| SC-09 | Spec §2, §8; D-P0-03 | Record pgvector HNSW/IVFFlat limits: 2,000 `vector`, 4,000 `halfvec`; unchanged 4096-wide full-precision vectors fit neither. | Model-limits evidence task. | Source-linked compatibility statement; P0-T08 retains Qdrant-versus-pgvector choice. |
| SC-10 | Spec §3 `capabilities.py` | Add batch request construction, strict response measurement, token-boundary construction, and result summarization while reusing existing contracts and transport. | Create `apps/api/nim_gateway/capabilities.py` with focused TDD tasks. | Builder, measurement, ordering, dimensions, token-schedule, invalid-input, and summary tests under blocked sockets. |
| SC-11 | Spec §3 `roles.py` compatibility | Extend existing validators with `expected_count`, preserving defaults `validate_embed_response(body, expected_count=1)` and `validate_rerank_response(body, expected_count=2)`. | Modify `apps/api/nim_gateway/roles.py`; add focused tests and rerun all P0-T04 tests. | Existing default fixtures and validators pass unchanged; new counts cover 1/2/4/6/8/16/30/31/32 as applicable. |
| SC-12 | Spec §3 embedding validation | Require exact count, unique integer indices covering original positions, input-index vector mapping, response-order observation, finite nonempty equal-dimension vectors, and 4096 dimensions live. | Generalized validators plus `measure_embed_response`. | Out-of-order, duplicate, missing, non-finite, empty, inconsistent-dimension, wrong-native-dimension fixtures; live assertion at every successful embed call. |
| SC-13 | Spec §3 rerank validation | Support arbitrary expected counts including 6/30/31; require unique original indices, finite logits, non-increasing order, original-index mapping, and explicit ties. | Generalized rerank validator and measurement task. | Six/30/31-candidate fixtures, duplicate/missing/ascending/non-finite rejection, adjacent-equal-logit tie assertions. |
| SC-14 | Spec §3 local validation | Reject empty/whitespace text, empty batches, non-string entries, invalid input types, and invalid candidate counts before transport. | Capability builders with pre-transport tests. | Parameterized offline tests assert zero sender invocations for every malformed request. |
| SC-15 | Spec §3 `p0_multilingual.py` | Implement standard-library-only cosine similarity, deterministic dense ranking/top-six selection, outcomes, Recall@k, MRR, conditional rerank, end-to-end, and per-language summaries. | Create `packages/eval/p0_multilingual.py` using pure Python and immutable input records. | Hand-calculated metric tests, exact-tie/stable-ID tests, zero-denominator behavior, dependency/import review. |
| SC-16 | Spec §3 CLI/transport | Create offline-default replay and separately gated live CLI with stable IDs, contiguous attempted sequences, deterministic filenames, dependency checks, sanitized writes, and a pre-transport 31-call budget. | Create `apps/api/probe_model_capabilities.py`; generalize transport expected reason while preserving its P0-T04 default. | CLI authorization tests, budget-exhaustion pre-transport test, artifact naming/order tests, existing transport regression tests. |
| SC-17 | Spec §3 CLI safety; user rate instruction | Use one serial procedure with zero retry/fallback/rerun; pace live calls below 40 RPM. | Probe executor with one attempt per stable ID and minimum 1.6-second spacing between live send starts (maximum 37.5 starts/minute). | Injected-clock pacing tests, serial request-order assertions, no-sleep offline replay, attempted-sequence/budget verification. |
| SC-18 | Spec §3 fixtures | Create deterministic request/response fixtures for batches, dimensions, index order, token boundaries, truncation, rerank capacity/order/errors, plus tiny synthetic vectors and a manifest. | Create `tests/fixtures/nim/embed_rerank/` and deterministic generator; add `ProbeFixtureSender`. | Fixture hash/schema/count checks, request-drift rejection, complete offline replay with zero hosted calls. |
| SC-19 | Spec §3, §6 dataset | Freeze `corpus.jsonl` with 18 records and `queries.jsonl` with 12 records, six passages/four queries per language, exactly one gold per question, and two unqueried distractors per language. | Author and review exact synthetic multilingual text in the implementation plan; generate hashes before live. | Loader invariants, unique IDs/gold references, per-language counts, unqueried-ID assertions, manifest hashes, explicit review checkpoint. |
| SC-20 | Spec §4 tokenizer assets | Download only public embed tokenizer/processor assets at revision `bb53a521a740a113625b1d24794af5aefd2dfea7`, remote code disabled; record hashes and runtime versions. | Pinned tokenizer preflight task using local ignored storage and lazy imports. | Asset allowlist/hash/revision metadata, local-only reload, no model weights, no tokenizer import during routine tests. |
| SC-21 | Spec §4 calibration | Use documented text chat template; compare raw/local-templated/hosted counts; derive constant per-input delta from the first one-input passage response and verify it across later batches. | `EmbedTokenizer` protocol, Hugging Face adapter, hosted-usage calibration function, contract executor integration. | Exact formula `hosted_total = sum(local_templated) + delta * input_count`; missing/inconsistent/nonintegral counts stop before dependent calls. |
| SC-22 | Spec §4 boundaries | Build boundary text from a verified repeatable token unit, asserting raw and locally templated lengths before transport; never use character length as token proxy. | `build_boundary_text` plus deterministic offline tokenizer double and pinned real-tokenizer preflight. | Exact local hosted-count predictions of 10,240/10,241; mismatch stops before send. |
| SC-23 | Spec §4 safe maximum | Recommend 1,200 final embedded-input tokens including section path for P0-T08; P2 enforces after all prefixes. | Model-limits report and decision-evidence task only. | Report states recommendation and ownership; no production chunking/configuration implementation in P0-T05. |
| SC-24 | Spec §5 slots 1–6 | Run embed passage batches 1/2/4/8/16/32 with unique short synthetic texts, native dimensions, `NONE`; calibrate from batch one. | Static contract executor, six budget slots. | Accepted/rejected status, usage, dimension, index coverage/order evidence; largest success is observed safe batch, not hard maximum. |
| SC-25 | Spec §5 batch failure policy | On anticipated upper-rung rejection stop the ladder; continue only if size four passed; success at 32 means support for at least 32. | Dependency-aware batch-ladder logic and report wording. | Rejection/continuation tests; failed size four blocks quality; report never claims an untested exact maximum. |
| SC-26 | Spec §5 slots 7–9 | Measure exact 10,240 `NONE`, 10,241 `NONE`, and 10,241 `END`; production remains `NONE`. | Three token-boundary probes with explicit anticipated/contradictory outcome handling. | Raw status/body/usage evidence; successful over-limit `NONE` stops for review; `END` requires success and truncation-consistent usage. |
| SC-27 | Spec §5 slots 10–11 | Rerank 30 candidates, then optionally 31 only after valid 30; 30 establishes PRD compatibility and local top-eight selection. | Two rerank capacity probes and local top-eight result check. | Valid 30 response required; 31 success means at least 31, anticipated rejection records 30/31 boundary; 30 failure stops all later calls. |
| SC-28 | Spec §5 slots 12–19 | Embed 18 passages in 4/4/4/4/2 and 12 queries in 4/4/4 using passage/query flags. | Quality embedding orchestration with eight stable probe IDs. | Exact frozen batch composition, input flags, request order, usage calibration, dimension/index validation. |
| SC-29 | Spec §5 slots 20–31 | Rerank six dense-selected candidates once for each of 12 queries, including queries whose gold is absent. | Quality rerank orchestration with twelve stable probe IDs. | Exactly six original candidates per request, no gold injection, twelve calls on complete replay/live path, complete source/rank/logit records. |
| SC-30 | Spec §5 observed range | Aggregate min/max finite logits across every successful rerank response, including quality calls. | Capability result summarizer and model-limits writer. | Independent recomputation from raw artifacts; range labeled observed-only, never a threshold or probability calibration. |
| SC-31 | Spec §6 construction | Use structurally aligned but non-equivalent cross-language facts; near misses change entity/value/action; no unlabeled valid duplicate translation competes with gold. | Exact corpus/query author task and live-authorization fixture review. | Manual multilingual review recorded; unresolved translation limitations stated in `multilingual_probe.md`. |
| SC-32 | Spec §6 fixed execution | Embed passages then queries; cosine-rank all 18 mixed passages; descending score with passage-ID exact-tie break; select top six before consulting gold; rerank once; map indices. | Pure ranking API separated from labeled outcome builder; quality orchestrator. | Gold-free candidate-selection test, relabeled-gold invariance test, full mixed-corpus ranking and source-mapping checks. |
| SC-33 | Spec §6 per-query record | Write query ID/language/text/gold, dense gold rank or null, ordered top-six IDs/scores, candidate presence, complete reranked IDs/indices/logits, rerank gold rank or null, and outcome. | `build_query_outcome` and JSONL evidence writer. | Schema tests and all 12 records in `proof/P0/multilingual_samples.jsonl`; absent gold yields `gold_not_retrieved`. |
| SC-34 | Spec §6 metrics | Per language report `n=4`, dense Recall@1/3/6/MRR, top-six gold coverage, conditional rerank top-one/MRR, end-to-end Recall@1/MRR with absent gold as miss. | Pure per-language summarizer and multilingual report writer. | Hand-calculated fixtures including zero conditional denominator; no replacement by a single aggregate. |
| SC-35 | Spec §6 limitations | Do not claim cross-lingual retrieval, unanswerable behavior, hybrid retrieval, top-30-to-top-8 quality, threshold performance, statistical significance, or owner-document quality. | Mandatory report limitations and closure review. | Exact limitation section in `multilingual_probe.md`; P5 retains full evaluation. |
| SC-36 | Spec §7 stop policy | Stop all later calls on 401/403/429; zero retries/fallbacks/reruns. | Probe executor stop handling and CLI nonzero exit. | Parameterized sender-double tests assert persisted failure, contiguous attempts, and zero subsequent sends. |
| SC-37 | Spec §7 anticipated rejection | Permit HTTP 400/413/422 only for 10,241 `NONE`, upper batch rungs, or 31 candidates; preserve status and sanitized body. | Per-probe anticipated-status policy; no global acceptance of client errors. | Accepted-context and rejected-context tests; unexpected 400/413/422 stops dependent work. |
| SC-38 | Spec §7 strict failures | Stop on required-rung/30-candidate failure, unexpected status, transport failure, invalid JSON/schema/non-finite/dimension/tokenizer mismatch; leave task incomplete absent newly authorized resolution. | Executor exception/outcome normalization and closure gate. | Failure-injection tests, partial proof preservation, `TASKS.md` remains incomplete on any required failure. |
| SC-39 | Spec §7 transport/secrets | Disable redirects/environment proxy trust, persist allowlisted response headers only, recursively redact configured secrets, never print/commit key. | Reuse hardened HTTPX transport; expected-reason extension; evidence writer and verifier. | Existing transport security tests plus recursive success/failure redaction tests, bearer/configured-secret scans, output review. |
| SC-40 | Spec §8 raw artifacts | Write one sanitized JSON per attempted call with stable ID, attempt sequence, exact request, status, latency, allowlisted headers, raw body/error, usage, validation. | Capability evidence writer to `proof/P0/embed_rerank_responses/*.json`. | Independent schema/order/request/hash/link/budget verification; failed attempts retained. |
| SC-41 | Spec §8 reports/samples | Write `model_limits.md`, `multilingual_probe.md`, and `multilingual_samples.jsonl` with sources, measurements, hashes, outcomes, failures, and limitations. | Probe-specific evidence writer, separate from immutable P0-T04 writers. | Reload artifacts, recompute measurements/metrics, verify links/hashes and per-language records. |
| SC-42 | Spec §8 logs/verifier | Capture offline/replay/live verification logs and create independent `proof/P0/verify_p0_t05.py`. | Verification task using independent artifact checks rather than trusting report generation. | `t05_offline_check.log`, `t05_fixture_replay.log`, `t05_live_verification.log` contain fresh passing output before closure. |
| SC-43 | Spec §8 byte preservation | Add scoped `.gitattributes` rules before live generation for new Markdown, JSONL, JSON responses, and preflight metadata; replay uses temporary/ignored output. | Evidence setup task before any live artifact exists. | `git check-attr` assertions, exact-byte hashes, Linux/Windows-safe verification; offline replay cannot overwrite live proof. |
| SC-44 | Spec §8 closure | Update P0-T05 checkboxes/status and D-P0-03/04/05 evidence only after all required evidence passes; decisions remain open and history is dated. | Closure task touching only P0-T05 and relevant decision evidence/history. | Final diff review, explicit open statuses, no PRD change, no P0-T06 start. |
| SC-45 | Spec §9 workflow | Use approved plan, branch from `119812e43ee0b33903e9d37d3dc28180cbdec957`, inline TDD, offline gates, fixture review, separate live authorization, final verification. | Plan header/global constraints and ordered execution tasks. | Branch/base/status checks, RED/GREEN evidence, complete offline checkpoint before live request. |
| SC-46 | Spec §9 delivery boundaries | Do not commit, push, close incomplete evidence, or start P0-T06 without separate authorization. | Global constraints and final handoff. | Final `git status`/diff summary; uncommitted work remains until task-specific user authorization. |
| SC-47 | TASKS P0-T05 step 1 | Test empty/invalid input handling in addition to dimensions and consistency. | Local builder rejection fixtures plus one-input real-response dimension baseline; no extra hosted invalid-input call outside the approved 31 slots. | Offline pre-transport tests and live dimension consistency evidence; report distinguishes local validation from hosted behavior. |
| SC-48 | D-P0-03/04/05 ownership | Supply measurement evidence only; P0-T08 selects final store/configuration, P3/P5 own later integration/calibration/evaluation. | Decision-evidence update task and explicit limitations. | D-P0-03/04/05 remain open; evidence links point to actual P0-T05 proof; no downstream task marked complete. |

## Call-budget reconciliation

| Probe group | Stable IDs planned | Maximum calls |
| --- | --- | ---: |
| Embed batch ladder | `embed-batch-01`, `embed-batch-02`, `embed-batch-04`, `embed-batch-08`, `embed-batch-16`, `embed-batch-32` | 6 |
| Token boundaries | `embed-token-10240-none`, `embed-token-10241-none`, `embed-token-10241-end` | 3 |
| Rerank capacity | `rerank-capacity-30`, `rerank-capacity-31` | 2 |
| Quality passage embeddings | `quality-passages-01` through `quality-passages-05` | 5 |
| Quality query embeddings | `quality-queries-01` through `quality-queries-03` | 3 |
| Quality reranking | `quality-rerank-en-q01` through `quality-rerank-en-q04`, `quality-rerank-hi-q01` through `quality-rerank-hi-q04`, `quality-rerank-mr-q01` through `quality-rerank-mr-q04` | 12 |
| **Total** | **31 stable probe IDs** | **31** |

## Coverage conclusion

The matrix covers all nine approved-spec sections, all four P0-T05 task steps, the 31-slot procedure, D-P0-03/04/05 evidence ownership, the below-40-RPM instruction, and existing authorization boundaries. Detailed TDD tasks in the implementation plan must retain every SC-01 through SC-48 row; a missing row blocks plan approval.

---

# P0-T05 Final Plan Review Handoff

Step 11 complete-plan review is recorded in `docs/superpowers/plans/2026-12-11-p0-t05-plan-self-review.md`. Its findings are incorporated verbatim into the tasks above. SC-01 through SC-48 above remain mandatory coverage rows; no implementation test or hosted measurement is claimed by this plan.

After final-plan approval, use inline `superpowers:executing-plans`. Stop after offline implementation and fixture/tokenizer review to request separate authorization for the exact live procedure. Do not begin P0-T06.

## Execution corrections

- 2026-12-12, Task 1: replaced direct-file P0-T04 verifier invocation with `conda run -n cv python -m proof.P0.verify_hosted_smoke`. Direct-file execution omits repository root from `sys.path` and failed with `ModuleNotFoundError: No module named 'apps'`; module invocation passed both immutable evidence sets without changing proof bytes.
