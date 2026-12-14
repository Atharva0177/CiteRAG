"""P0-T06 offline tests: token bucket, per-model buckets, ledger, reconciliation."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from apps.api.nim_gateway.rate_limit import CallLedger, ModelBuckets, TokenBucket, reconcile


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_token_bucket_blocks_when_empty_and_refills() -> None:
    clock = FakeClock()
    bucket = TokenBucket(capacity=2, refill_per_second=1.0, clock=clock)
    assert bucket.try_acquire()
    assert bucket.try_acquire()
    assert not bucket.try_acquire()
    assert bucket.wait_seconds() == pytest.approx(1.0)
    clock.advance(1.5)
    assert bucket.try_acquire()
    assert not bucket.try_acquire()


def test_token_bucket_rejects_invalid_config() -> None:
    with pytest.raises(ValueError):
        TokenBucket(capacity=0, refill_per_second=1.0)
    with pytest.raises(ValueError):
        TokenBucket(capacity=1, refill_per_second=0)


def test_model_buckets_are_independent_per_model() -> None:
    clock = FakeClock()
    buckets = ModelBuckets(1, 1.0, clock=clock)
    assert buckets.bucket("a") is buckets.bucket("a")
    assert buckets.wait_seconds("a") == 0.0
    buckets.bucket("a").try_acquire()
    assert buckets.wait_seconds("a") == pytest.approx(1.0)
    assert buckets.wait_seconds("b") == 0.0


def test_ledger_redacts_secrets_and_filters_headers() -> None:
    ledger = CallLedger(secrets=("secret-key-123",))
    entry = ledger.record(
        role="embed",
        model="m",
        outcome="passed",
        status_code=200,
        latency_ms=12.3456,
        retry_count=1,
        usage={"prompt_tokens": 2, "note": "secret-key-123"},
        headers={
            "x-ratelimit-remaining": "39",
            "retry-after": "2",
            "Authorization": "Bearer secret-key-123",
        },
    )
    row = entry.to_dict(secrets=("secret-key-123",))
    assert row["usage"]["note"] == "[REDACTED]"
    assert set(row["rate_limit_headers"]) == {"x-ratelimit-remaining", "retry-after"}
    assert row["latency_ms"] == 12.346


def test_reconcile_counts_and_measures_rpm() -> None:
    base = datetime(2026, 12, 14, tzinfo=UTC)

    entries = [
        CallLedger(clock=lambda: datetime.fromtimestamp(base.timestamp() + i, UTC))
        .record(
            role="embed",
            model="m",
            outcome="passed" if i % 2 == 0 else "http_error",
            status_code=200 if i % 2 == 0 else 429,
            latency_ms=10.0,
            retry_count=i % 3,
            usage={"total_tokens": 5},
            headers={"x-ratelimit-remaining": "1"},
        )
        for i in range(4)
    ]
    summary = reconcile(entries)
    assert summary["attempted"] == 4
    assert summary["by_outcome"] == {"passed": 2, "http_error": 2}
    assert summary["total_retries"] == 0 + 1 + 2 + 0
    assert summary["usage_tokens_total"] == 20
    assert summary["window_seconds"] == pytest.approx(3.0)
    assert summary["measured_rpm"] == pytest.approx(4 / 3.0 * 60.0, rel=1e-3)


def test_ledger_csv_roundtrip(tmp_path) -> None:
    ledger = CallLedger(secrets=("k",))
    ledger.record(
        role="embed",
        model="m",
        outcome="passed",
        status_code=200,
        latency_ms=5.0,
        retry_count=0,
        usage={"total_tokens": 3},
        headers={"x-ratelimit-limit": "40"},
    )
    path = tmp_path / "quota_ledger.csv"
    ledger.write_csv(path)
    import csv

    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0][:4] == ["timestamp", "role", "model", "outcome"]
    assert json.loads(rows[1][7]) == {"total_tokens": 3}
    assert json.loads(rows[1][8]) == {"x-ratelimit-limit": "40"}
