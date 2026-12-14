# P0-T05 Serial Probe Executor Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 12–13 of the final plan.
> Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this
> fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Execute the 31-slot contract and multilingual procedure serially with strict response
measurement, deterministic dependencies, zero retries, and live send starts below 40 RPM.

**Architecture:** `ProbeExecutor` owns budget, terminal-stop state, timestamps, pacing, redacted raw
results, and one-attempt semantics. Contract/quality orchestration builds requests and interprets
outcomes; optional upper-batch rejections skip later ladder slots without renumbering attempts, while a
31-candidate anticipated rejection remains an attempted slot-11 result.
`run_procedure` returns partial results on every stopped path and never converts failure into success.

**Tech Stack:** Python standard library, existing `RequestSpec`/transport/response contracts,
deterministic fixture sender, pure multilingual metrics, pytest, Conda `cv`.

## Global Constraints

- Execute only after Tasks 1–11 and final-plan approval; work inline in Conda `cv`.
- At most 31 attempts. `budget_slot` remains 1–31; `sequence` is contiguous across actual attempts.
  Optional skipped slots consume no sequence number.
- Live send starts are at least 1.6 seconds apart: at most 37.5 starts/minute. Offline replay never sleeps.
- Zero retries, fallback calls, reruns, parallel sends, or automatic procedure restarts.
  Terminal failure denies later transport even if a caller mistakenly invokes `call` again.
- HTTP 401/403/429 always stop. HTTP 400/413/422 are anticipated only where per-slot policy allows them.
- Successful responses still require strict schema/count/index/order/dimension/usage/model checks.
  Live embed calls require 4096 dimensions; only tiny offline replay may pass `expected_dimension=None`.
- First successful one-input passage response derives hosted delta. Every later successful
  non-truncating embed response recalibrates with that known delta.
- Upper-batch anticipated rejection stops only the ladder. Later phases require exact batch-four success.
  Thirty-candidate failure stops everything; 31-candidate anticipated rejection retains slot 11 as an
  attempted result and quality continues at slot 12.
- Quality embeds all passages then all queries, ranks the full mixed corpus without labels,
  and reranks six selected candidates once for every query, including absent gold.
- Persist every attempt through `on_result` before returning/raising orchestration failure.
  Partial evidence remains incomplete; no live proof is written by these tests.
- No CLI, report writer, live call, commit, push, PR, production integration, or downstream task.
- Coverage: SC-24, SC-25, SC-26, SC-27, SC-28, SC-29, SC-36, SC-37, and SC-38;
  redaction supports SC-39; partial attempt preservation supports SC-40.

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
