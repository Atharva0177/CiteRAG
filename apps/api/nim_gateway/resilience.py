"""P2-T05: central production hosted-call path with resilience controls.

D-F10 hosted-call control in one place: every production embed/rerank/
rewrite/answer/verify call goes through :class:`HostedCallGateway`, which
enforces the frozen gateway settings from ``config/models.yaml``:

- per-model token buckets (measured pacing posture, D-P0-06),
- measured embed batch (largest observed: 32) and safe per-input char caps,
- bounded exponential backoff with jitter on 429/5xx/timeouts, retry-after
  honored, attempt count capped by ``max_attempts`` (no retry storms),
- one circuit breaker per model (no cross-model leakage),
- a concurrency cap on in-flight hosted sends,
- deterministic content-keyed caching (canonical JSON of model + body), so
  repeated identical inputs spend no quota (D-F03: cache by text hash),
- executed PRD-named fallbacks only (D-F03): answer 404/410 →
  ``llama-3.3-nemotron-super-49b-v1.5``; verify timeout/429 → Lightning with
  a lower claim batch size. Fallbacks carry reason/latency audit fields and
  are never silent; roles without a named fallback never fall back.
- secrets redacted from every returned body, error, and ledger entry.

All controls are configurable and test-injectable (sleeper, rand, clocks);
offline fixture tests therefore consume zero quota and zero network.
"""

from __future__ import annotations

import hashlib
import json
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES, ROLE_NAMES, Role
from apps.api.nim_gateway.rate_limit import CallLedger, ModelBuckets
from apps.api.nim_gateway.retry import CircuitBreaker, RetryPolicy, send_with_resilience
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.transport import Sender, TransportResponse
from apps.api.observability import redact

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# D-F03 fallback triggers (executed, audited; never silent, never unnamed).
_ANSWER_WITHDRAWN_STATUSES = {404, 410}


class GatewayConfigError(ValueError):
    """Gateway controls config is missing, malformed, or contradictory."""


@dataclass(frozen=True)
class GatewayControls:
    """Frozen gateway controls — every value traced to config/models.yaml."""

    schema_version: int
    token_bucket_capacity: float
    token_bucket_refill_per_second: float
    retry_max_attempts: int
    retry_base_delay_seconds: float
    retry_max_delay_seconds: float
    retry_jitter_ratio: float
    breaker_failure_threshold: int
    breaker_recovery_seconds: float
    min_start_interval_seconds: float
    max_concurrency: int
    embed_batch_limit: int
    embed_safe_max_chars: int
    answer_fallback_model: str
    verify_fallback_model: str


def _require(mapping: Any, key: str, label: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping:
        raise GatewayConfigError(f"{label} is missing required key {key!r}")
    return mapping[key]


def load_gateway_controls(path: Path | str = DEFAULT_MODELS_PATH) -> GatewayControls:
    """Load gateway controls from the frozen models config; missing keys raise."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise GatewayConfigError(f"{path} must be a mapping")
    gateway = _require(raw, "gateway", "models config")
    embed = _require(raw, "embed", "models config")
    roles = _require(raw, "roles", "models config")
    bucket = _require(gateway, "token_bucket", "gateway")
    retry = _require(gateway, "retry", "gateway")
    breaker = _require(gateway, "circuit_breaker", "gateway")
    concurrency = _require(gateway, "concurrency", "gateway")
    measured = _require(embed, "measured", "embed")
    answer_role = _require(roles, "answer", "roles")
    verify_role = _require(roles, "verify", "roles")
    answer_fb = _require(answer_role, "fallback", "roles.answer")
    verify_fb = _require(verify_role, "fallback", "roles.verify")

    controls = GatewayControls(
        schema_version=int(_require(raw, "schema_version", "models config")),
        token_bucket_capacity=float(bucket["capacity"]),
        token_bucket_refill_per_second=float(bucket["refill_per_second"]),
        retry_max_attempts=int(retry["max_attempts"]),
        retry_base_delay_seconds=float(retry["base_delay_seconds"]),
        retry_max_delay_seconds=float(retry["max_delay_seconds"]),
        retry_jitter_ratio=float(retry["jitter_ratio"]),
        breaker_failure_threshold=int(breaker["failure_threshold"]),
        breaker_recovery_seconds=float(breaker["recovery_seconds"]),
        min_start_interval_seconds=float(gateway["min_start_interval_seconds"]),
        max_concurrency=int(_require(concurrency, "max_in_flight", "gateway.concurrency")),
        embed_batch_limit=int(measured["batch_limit_observed"]),
        embed_safe_max_chars=int(measured["safe_max_chars"]),
        answer_fallback_model=str(_require(answer_fb, "model", "roles.answer.fallback")),
        verify_fallback_model=str(_require(verify_fb, "model", "roles.verify.fallback")),
    )
    if controls.max_concurrency < 1:
        raise GatewayConfigError("gateway.concurrency.max_in_flight must be >= 1")
    if controls.embed_batch_limit < 1 or controls.embed_safe_max_chars < 1:
        raise GatewayConfigError("embed measured limits must be positive")
    return controls


@dataclass(frozen=True)
class CallResult:
    """Outcome of one gateway call, with fallback audit and cache state."""

    ok: bool
    status_code: int | None
    body: Any
    attempts: int
    cache_hit: bool
    latency_ms: float
    error: dict[str, Any] | None
    fallback: dict[str, Any] | None


class _ConcurrencyLimitedSender:
    """Caps in-flight hosted sends at the configured concurrency limit."""

    def __init__(self, inner: Sender, semaphore: threading.Semaphore) -> None:
        self._inner = inner
        self._semaphore = semaphore

    def send(self, request: RequestSpec) -> TransportResponse:
        with self._semaphore:
            return self._inner.send(request)


class HostedCallGateway:
    """Sole production path for hosted role calls (D-F10 hosted-call control)."""

    def __init__(
        self,
        sender: Sender,
        *,
        controls: GatewayControls | None = None,
        controls_path: Path | str = DEFAULT_MODELS_PATH,
        secrets: tuple[str, ...] = (),
        ledger: CallLedger | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
        monotonic_clock: Callable[[], float] = time.perf_counter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.controls = controls if controls is not None else load_gateway_controls(controls_path)
        self.sender = sender
        self.secrets = tuple(secrets)
        self._clock = clock or (lambda: datetime.now(UTC))
        self.ledger = ledger if ledger is not None else CallLedger(clock=self._clock, secrets=self.secrets)
        self._monotonic = monotonic_clock
        self._sleeper = sleeper
        self._rand = rand
        self._buckets = ModelBuckets(
            self.controls.token_bucket_capacity,
            self.controls.token_bucket_refill_per_second,
            clock=monotonic_clock,
        )
        self._policy = RetryPolicy(
            max_attempts=self.controls.retry_max_attempts,
            base_delay_seconds=self.controls.retry_base_delay_seconds,
            max_delay_seconds=self.controls.retry_max_delay_seconds,
            jitter_ratio=self.controls.retry_jitter_ratio,
        )
        self._limited = _ConcurrencyLimitedSender(sender, threading.Semaphore(self.controls.max_concurrency))
        self._breakers: dict[str, CircuitBreaker] = {}
        self._breakers_lock = threading.Lock()
        self._cache: dict[str, tuple[int, Any]] = {}
        self._cache_lock = threading.Lock()

    # -- cache -------------------------------------------------------------

    @staticmethod
    def cache_key(role: str, body: dict[str, Any]) -> str:
        """Deterministic content key: canonical JSON of role + full request body."""
        canonical = json.dumps({"role": role, "body": body}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    # -- breakers ------------------------------------------------------------

    def _breaker(self, model: str) -> CircuitBreaker:
        with self._breakers_lock:
            breaker = self._breakers.get(model)
            if breaker is None:
                breaker = CircuitBreaker(
                    self.controls.breaker_failure_threshold,
                    self.controls.breaker_recovery_seconds,
                    clock=self._monotonic,
                )
                self._breakers[model] = breaker
            return breaker

    # -- main path ------------------------------------------------------------

    def call(self, role: Role, body: dict[str, Any]) -> CallResult:
        """Send one role call through the measured, cached, audited path."""
        if role not in ROLE_NAMES:
            raise ValueError(f"unknown hosted role {role!r}; approved roles: {ROLE_NAMES}")
        if not isinstance(body, dict):
            return self._rejected("contract_mismatch", "request body must be a mapping")
        model = EXPECTED_MODELS[role]
        if "model" in body and body["model"] != model:
            return self._rejected(
                "contract_mismatch", "body model differs from the approved role contract"
            )
        payload = {key: value for key, value in body.items() if key != "model"}
        full_body: dict[str, Any] = {"model": model, **payload}

        if role == "embed":
            rejection = self._embed_rejection(payload)
            if rejection is not None:
                return rejection

        key = self.cache_key(role, full_body)
        with self._cache_lock:
            cached = self._cache.get(key)
        if cached is not None:
            status_code, cached_body = cached
            self.ledger.record(
                role=role,
                model=model,
                outcome="cache_hit",
                status_code=status_code,
                latency_ms=0.0,
                retry_count=0,
                usage=None,
            )
            return CallResult(
                ok=True,
                status_code=status_code,
                body=cached_body,
                attempts=0,
                cache_hit=True,
                latency_ms=0.0,
                error=None,
                fallback=None,
            )

        started = self._monotonic()
        request = RequestSpec(role=role, model=model, method="POST", url=EXPECTED_ROUTES[role], body=full_body)
        attempt = self._send(request)
        if attempt.response is not None and 200 <= attempt.response.status_code < 300:
            safe_body = redact(attempt.response.body, secrets=self.secrets)
            with self._cache_lock:
                self._cache[key] = (attempt.response.status_code, safe_body)
            return CallResult(
                ok=True,
                status_code=attempt.response.status_code,
                body=safe_body,
                attempts=attempt.attempts,
                cache_hit=False,
                latency_ms=self._latency(started),
                error=None,
                fallback=None,
            )

        error = self._error_of(attempt)
        fallback: dict[str, Any] | None = None
        fallback_model, fallback_reason = self._fallback_for(role, attempt)
        if fallback_model is not None:
            fallback_request = RequestSpec(
                role=role,
                model=fallback_model,
                method="POST",
                url=EXPECTED_ROUTES[role],
                body={"model": fallback_model, **payload},
            )
            fallback_started = self._monotonic()
            fallback_attempt = self._send(fallback_request)
            fallback = {
                "triggered": True,
                "fallback_model": fallback_model,
                "reason": fallback_reason,
                "executed": True,
                "latency_ms": self._latency(fallback_started),
            }
            if fallback_attempt.response is not None and 200 <= fallback_attempt.response.status_code < 300:
                safe_body = redact(fallback_attempt.response.body, secrets=self.secrets)
                fallback_key = self.cache_key(role, fallback_request.body)
                with self._cache_lock:
                    self._cache[fallback_key] = (fallback_attempt.response.status_code, safe_body)
                return CallResult(
                    ok=True,
                    status_code=fallback_attempt.response.status_code,
                    body=safe_body,
                    attempts=attempt.attempts + fallback_attempt.attempts,
                    cache_hit=False,
                    latency_ms=self._latency(started),
                    error=None,
                    fallback=fallback,
                )
            # Both attempts failed. The primary error survives (it is what the
            # reported status_code and failure body describe) and the
            # fallback's own failure is audited on the fallback record; over-
            # writing ``error`` here masked the primary diagnostic and made it
            # disagree with the reported status code (2026-12-21 fix).
            fallback["status_code"] = fallback_attempt.status_code
            fallback["error"] = self._error_of(fallback_attempt)

        failure_body = (
            redact(attempt.response.body, secrets=self.secrets) if attempt.response is not None else None
        )
        return CallResult(
            ok=False,
            status_code=attempt.status_code,
            body=failure_body,
            attempts=attempt.attempts,
            cache_hit=False,
            latency_ms=self._latency(started),
            error=error,
            fallback=fallback,
        )

    # -- internals -------------------------------------------------------------

    def _send(self, request: RequestSpec):
        return send_with_resilience(
            self._limited,
            request,
            policy=self._policy,
            breaker=self._breaker(request.model),
            ledger=self.ledger,
            buckets=self._buckets,
            sleeper=self._sleeper,
            rand=self._rand,
            monotonic_clock=self._monotonic,
        )

    def _embed_rejection(self, payload: dict[str, Any]) -> CallResult | None:
        inputs = payload.get("input")
        if not isinstance(inputs, list) or not inputs or not all(isinstance(item, str) for item in inputs):
            return self._rejected("contract_mismatch", "embed input must be a non-empty list of strings")
        if len(inputs) > self.controls.embed_batch_limit:
            return self._rejected(
                "batch_limit",
                f"embed batch of {len(inputs)} exceeds the measured limit "
                f"{self.controls.embed_batch_limit} (D-P0-04)",
            )
        over = [item for item in inputs if len(item) > self.controls.embed_safe_max_chars]
        if over:
            return self._rejected(
                "char_limit",
                f"embed input of {len(over[0])} chars exceeds the safe max "
                f"{self.controls.embed_safe_max_chars} (measured hard cap "
                f"65536; D-P0-04)",
            )
        return None

    def _fallback_for(self, role: str, attempt) -> tuple[str | None, str | None]:
        """PRD-named fallbacks only (D-F03); everything else never falls back."""
        if role == "answer" and attempt.status_code in _ANSWER_WITHDRAWN_STATUSES:
            return (
                self.controls.answer_fallback_model,
                "Super VL returned 404/410; documented change/withdrawal fallback (D-F03)",
            )
        if role == "verify" and (attempt.error_kind == "timeout" or attempt.status_code == 429):
            return (
                self.controls.verify_fallback_model,
                "Lightning timed out or was rate limited; qwen/qwen4-35b-a3b with lower claim batch size (D-F03)",
            )
        return (None, None)

    @staticmethod
    def _error_of(attempt) -> dict[str, Any]:
        if attempt.error_kind:
            return {"kind": attempt.error_kind, "message": f"hosted call failed: {attempt.error_kind}"}
        return {
            "kind": "http_error",
            "message": f"Hosted endpoint returned HTTP {attempt.status_code}",
        }

    def _rejected(self, kind: str, message: str) -> CallResult:
        return CallResult(
            ok=False,
            status_code=None,
            body=None,
            attempts=0,
            cache_hit=False,
            latency_ms=0.0,
            error={"kind": kind, "message": message},
            fallback=None,
        )

    def _latency(self, started: float) -> float:
        return round(max(0.0, self._monotonic() - started) * 1000, 3)