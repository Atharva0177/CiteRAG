"""Retry with exponential backoff + jitter, retry-after handling, and circuit breaking."""

from __future__ import annotations

import json
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from apps.api.nim_gateway.rate_limit import CallLedger, ModelBuckets
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, Sender, TransportFailure, TransportResponse

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504, 529}
RETRYABLE_KINDS = {"timeout", "transport_error"}


def is_retryable(*, status_code: int | None = None, kind: str | None = None) -> bool:
    if status_code is not None and status_code in RETRYABLE_STATUS_CODES:
        return True
    return kind in RETRYABLE_KINDS


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 8.0
    jitter_ratio: float = 0.25

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if not 0.0 <= self.jitter_ratio <= 1.0:
            raise ValueError("jitter_ratio must be within [0, 1]")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("delays must satisfy 0 <= base <= max")

    def delay_seconds(self, attempt: int, *, retry_after: float | None, rand: Callable[[], float]) -> float:
        """Backoff for attempt (1-based, after the attempt failed). retry-after wins when larger."""
        backoff = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (attempt - 1)))
        jitter = backoff * self.jitter_ratio * (2.0 * rand() - 1.0)
        delay = max(0.0, backoff + jitter)
        if retry_after is not None:
            delay = max(delay, retry_after)
        return delay


class CircuitBreaker:
    """Closed -> open after failure_threshold consecutive failures; half-open probe after recovery."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_seconds: float = 30.0,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1 or recovery_seconds <= 0:
            raise ValueError("failure_threshold >= 1 and recovery_seconds > 0 required")
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._clock = clock
        self._state = "closed"
        self._consecutive_failures = 0
        self._opened_at = 0.0
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == "open" and self._clock() - self._opened_at >= self.recovery_seconds:
                self._state = "half_open"
            return self._state

    def allow(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        with self._lock:
            self._state = "closed"
            self._consecutive_failures = 0

    def record_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.failure_threshold:
                self._state = "open"
                self._opened_at = self._clock()


@dataclass(frozen=True)
class AttemptResult:
    response: TransportResponse | None
    attempts: int
    status_code: int | None
    error_kind: str | None
    latency_ms: float
    gave_up: bool


def _retry_after_seconds(headers: dict[str, str]) -> float | None:
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def send_with_resilience(
    sender: Sender,
    request: RequestSpec,
    *,
    policy: RetryPolicy,
    breaker: CircuitBreaker,
    ledger: CallLedger,
    buckets: ModelBuckets | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
    monotonic_clock: Callable[[], float] = time.perf_counter,
) -> AttemptResult:
    """Send one request with bucket pacing, retries, and circuit-breaker accounting."""
    if buckets is not None:
        wait = buckets.wait_seconds(request.model)
        if wait > 0:
            sleeper(wait)
            if buckets is not None:
                buckets.bucket(request.model).try_acquire()
    if not breaker.allow():
        ledger.record(
            role=request.role,
            model=request.model,
            outcome="circuit_open",
            status_code=None,
            latency_ms=0.0,
            retry_count=0,
            usage=None,
            error_kind="circuit_open",
        )
        return AttemptResult(None, 0, None, "circuit_open", 0.0, True)

    total_started = monotonic_clock()
    last_status: int | None = None
    last_kind: str | None = None
    response: TransportResponse | None = None
    attempts = 0
    for attempt in range(1, policy.max_attempts + 1):
        attempts = attempt
        try:
            response = sender.send(request)
        except TransportFailure as exc:
            last_status, last_kind = exc.status_code, exc.kind
            if not is_retryable(status_code=exc.status_code, kind=exc.kind) or attempt == policy.max_attempts:
                break
            sleeper(policy.delay_seconds(attempt, retry_after=_retry_after_seconds(exc.headers), rand=rand))
            continue
        last_status = response.status_code
        if 200 <= response.status_code < 300:
            breaker.record_success()
            latency = (monotonic_clock() - total_started) * 1000.0
            usage = response.body.get("usage") if isinstance(response.body, dict) else None
            ledger.record(
                role=request.role,
                model=request.model,
                outcome="passed",
                status_code=response.status_code,
                latency_ms=latency,
                retry_count=attempt - 1,
                usage=usage if isinstance(usage, dict) else None,
                headers=response.headers,
            )
            return AttemptResult(response, attempt, response.status_code, None, latency, False)
        if not is_retryable(status_code=response.status_code) or attempt == policy.max_attempts:
            break
        sleeper(
            policy.delay_seconds(attempt, retry_after=_retry_after_seconds(response.headers), rand=rand)
        )

    breaker.record_failure()
    latency = (monotonic_clock() - total_started) * 1000.0
    retried = is_retryable(status_code=last_status, kind=last_kind)
    outcome = "retry_exhausted" if retried else "http_error"
    if isinstance(response, TransportResponse):
        usage = response.body.get("usage") if isinstance(response.body, dict) else None
        headers = response.headers
    else:
        usage = None
        headers = {}
    ledger.record(
        role=request.role,
        model=request.model,
        outcome=outcome,
        status_code=last_status,
        latency_ms=latency,
        retry_count=attempts - 1,
        usage=usage if isinstance(usage, dict) else None,
        headers=headers,
        error_kind=last_kind,
    )
    return AttemptResult(response, attempts, last_status, last_kind, latency, True)


class SequenceSender:
    """Fixture-only sender that replays a named step sequence (errors then success)."""

    def __init__(self, fixture_dir: Path) -> None:
        manifest = yaml.safe_load((fixture_dir / "manifest.yaml").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
            raise ValueError("Error fixture manifest requires schema_version: 1")
        scenarios = manifest.get("scenarios")
        if not isinstance(scenarios, dict) or not scenarios:
            raise ValueError("Error fixture manifest requires a non-empty scenarios map")
        self._scenarios: dict[str, list[dict[str, Any]]] = {}
        for name, steps in scenarios.items():
            if not isinstance(steps, list) or not steps:
                raise ValueError(f"Scenario {name!r} must be a non-empty list of steps")
            for step in steps:
                if not isinstance(step, dict) or "status_code" not in step:
                    raise ValueError(f"Scenario {name!r} steps need status_code")
            self._scenarios[name] = steps
        self._cursors: dict[str, int] = {}

    def scenarios(self) -> list[str]:
        return sorted(self._scenarios)

    def send(self, request: RequestSpec) -> TransportResponse:
        raise TransportFailure("sequence_mismatch", "SequenceSender.send needs a scenario; use send_scenario")

    def send_scenario(self, scenario: str) -> TransportResponse:
        steps = self._scenarios.get(scenario)
        if steps is None:
            raise TransportFailure("fixture_mismatch", f"Unknown scenario {scenario!r}")
        cursor = self._cursors.get(scenario, 0)
        if cursor >= len(steps):
            raise TransportFailure("fixture_mismatch", f"Scenario {scenario!r} exhausted")
        self._cursors[scenario] = cursor + 1
        step = steps[cursor]
        headers = {k: v for k, v in step.get("headers", {}).items() if k.lower() in ALLOWED_RESPONSE_HEADERS}
        if step.get("fail_kind"):
            raise TransportFailure(step["fail_kind"], step.get("message", "simulated failure"), headers=headers)
        body = step.get("body")
        if isinstance(body, (dict, list)):
            body = json.loads(json.dumps(body))
        return TransportResponse(int(step["status_code"]), headers, body)

    def reset(self, scenario: str | None = None) -> None:
        if scenario is None:
            self._cursors.clear()
        else:
            self._cursors.pop(scenario, None)


def load_sequences(fixture_dir: Path) -> SequenceSender:
    return SequenceSender(fixture_dir)


def replay_scenario(
    fixture_dir: Path,
    scenario: str,
    *,
    policy: RetryPolicy | None = None,
    breaker: CircuitBreaker | None = None,
    ledger: CallLedger | None = None,
    sleeper: Callable[[float], None] = lambda _seconds: None,
    rand: Callable[[], float] = lambda: 0.5,
    monotonic_clock: Callable[[], float] = lambda: 0.0,
    request: RequestSpec | None = None,
) -> tuple[SequenceSender, AttemptResult]:
    """Deterministically replay one error scenario through the resilience path."""
    policy = policy or RetryPolicy()
    breaker = breaker or CircuitBreaker()
    ledger = ledger or CallLedger()
    sender = SequenceSender(fixture_dir)
    if request is None:
        request = RequestSpec(
            role="embed",
            model="nvidia/nemotron-3.5-embed-8b-bf16",
            method="POST",
            url="https://embed.api.nim.nvidia.com/v1/embeddings",
            body={"model": "nvidia/nemotron-3.5-embed-8b-bf16", "input": ["probe"]},
        )

    class _ScenarioAdapter:
        def send(self, _request: RequestSpec) -> TransportResponse:
            return sender.send_scenario(scenario)

    result = send_with_resilience(
        _ScenarioAdapter(),
        request,
        policy=policy,
        breaker=breaker,
        ledger=ledger,
        sleeper=sleeper,
        rand=rand,
        monotonic_clock=monotonic_clock,
    )
    return sender, result
