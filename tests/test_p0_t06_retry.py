"""P0-T06 offline tests: backoff/jitter, retry-after, circuit breaker, fixture replay."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.api.nim_gateway.rate_limit import CallLedger
from apps.api.nim_gateway.retry import (
    CircuitBreaker,
    RetryPolicy,
    SequenceSender,
    is_retryable,
    replay_scenario,
)

FIXTURES = Path("tests/fixtures/nim/errors")


def test_is_retryable_classification() -> None:
    assert is_retryable(status_code=429)
    assert is_retryable(status_code=503)
    assert is_retryable(status_code=529)
    assert is_retryable(kind="timeout")
    assert not is_retryable(status_code=401)
    assert not is_retryable(status_code=400)
    assert not is_retryable(kind="contract_mismatch")


def test_retry_policy_backoff_grows_and_caps() -> None:
    policy = RetryPolicy(max_attempts=5, base_delay_seconds=0.5, max_delay_seconds=4.0, jitter_ratio=0.0)
    assert policy.delay_seconds(1, retry_after=None, rand=lambda: 0.5) == pytest.approx(0.5)
    assert policy.delay_seconds(2, retry_after=None, rand=lambda: 0.5) == pytest.approx(1.0)
    assert policy.delay_seconds(3, retry_after=None, rand=lambda: 0.5) == pytest.approx(2.0)
    assert policy.delay_seconds(4, retry_after=None, rand=lambda: 0.5) == pytest.approx(4.0)
    assert policy.delay_seconds(5, retry_after=None, rand=lambda: 0.5) == pytest.approx(4.0)


def test_retry_after_header_wins() -> None:
    policy = RetryPolicy(base_delay_seconds=0.1, max_delay_seconds=1.0, jitter_ratio=0.0)
    assert policy.delay_seconds(1, retry_after=3.0, rand=lambda: 0.5) == pytest.approx(3.0)


def test_retry_policy_validation() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(jitter_ratio=2.0)


def test_circuit_breaker_opens_and_half_opens() -> None:
    now = [100.0]
    breaker = CircuitBreaker(failure_threshold=3, recovery_seconds=10.0, clock=lambda: now[0])
    assert breaker.allow()
    for _ in range(2):
        breaker.record_failure()
    assert breaker.allow()
    breaker.record_failure()
    assert not breaker.allow()
    assert breaker.state == "open"
    now[0] += 10.0
    assert breaker.allow()
    assert breaker.state == "half_open"
    breaker.record_success()
    assert breaker.state == "closed"
    assert breaker.allow()


def test_replay_rate_limited_then_ok_succeeds_after_retry() -> None:
    ledger = CallLedger()
    sleeps: list[float] = []
    _, result = replay_scenario(
        FIXTURES,
        "rate_limited_then_ok",
        ledger=ledger,
        sleeper=sleeps.append,
        rand=lambda: 0.5,
    )
    assert result.attempts == 2
    assert result.status_code == 200
    assert not result.gave_up
    assert sleeps and sleeps[0] >= 2.0  # retry-after honored
    rows = ledger.to_list()
    assert len(rows) == 1
    assert rows[0]["outcome"] == "passed"
    assert rows[0]["retry_count"] == 1
    assert rows[0]["rate_limit_headers"].get("x-ratelimit-remaining") == "39"
    assert rows[0]["usage"] == {"prompt_tokens": 2, "total_tokens": 2}


def test_replay_persistent_rate_limit_exhausts_and_marks_retry_exhausted() -> None:
    ledger = CallLedger()
    _, result = replay_scenario(
        FIXTURES,
        "persistent_rate_limit",
        policy=RetryPolicy(max_attempts=4, base_delay_seconds=0.1, max_delay_seconds=0.2, jitter_ratio=0.0),
        ledger=ledger,
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
    )
    assert result.gave_up
    assert result.attempts == 4
    row = ledger.to_list()[0]
    assert row["outcome"] == "retry_exhausted"
    assert row["retry_count"] == 3
    assert row["status_code"] == 429


def test_replay_non_retryable_auth_fails_immediately() -> None:
    ledger = CallLedger()
    _, result = replay_scenario(
        FIXTURES,
        "non_retryable_auth",
        ledger=ledger,
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
    )
    assert result.attempts == 1
    assert result.status_code == 401
    row = ledger.to_list()[0]
    assert row["outcome"] == "http_error"
    assert row["retry_count"] == 0


def test_replay_timeout_then_ok() -> None:
    _, result = replay_scenario(FIXTURES, "timeout_then_ok", sleeper=lambda _s: None, rand=lambda: 0.5)
    assert result.attempts == 2
    assert result.status_code == 200


def test_sequence_sender_rejects_unknown_and_exhausted() -> None:
    from apps.api.nim_gateway.transport import TransportFailure

    sender = SequenceSender(FIXTURES)
    with pytest.raises(TransportFailure):
        sender.send_scenario("nope")
    sender.send_scenario("non_retryable_auth")
    with pytest.raises(TransportFailure):
        sender.send_scenario("non_retryable_auth")


def test_breaker_blocks_call_when_open() -> None:
    from apps.api.nim_gateway.retry import send_with_resilience
    from apps.api.nim_gateway.roles import RequestSpec

    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=1, recovery_seconds=100.0, clock=lambda: now[0])
    breaker.record_failure()
    ledger = CallLedger()
    request = RequestSpec(
        role="embed",
        model="m",
        method="POST",
        url="https://example.invalid/v1/embeddings",
        body={"model": "m"},
    )

    class _Never:
        def send(self, _req: RequestSpec):  # pragma: no cover - must not be called
            raise AssertionError("sender called while circuit open")

    result = send_with_resilience(
        _Never(), request, policy=RetryPolicy(), breaker=breaker, ledger=ledger, sleeper=lambda _s: None
    )
    assert result.error_kind == "circuit_open"
    assert ledger.to_list()[0]["outcome"] == "circuit_open"
