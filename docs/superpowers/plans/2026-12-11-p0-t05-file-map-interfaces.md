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
