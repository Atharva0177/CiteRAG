"""Per-model token buckets and a secret-safe request/credit ledger for P0-T06."""

from __future__ import annotations

import csv
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.api.observability import redact

RATE_LIMIT_HEADERS = ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset", "retry-after")
LEDGER_FIELDS = (
    "timestamp",
    "role",
    "model",
    "outcome",
    "status_code",
    "latency_ms",
    "retry_count",
    "usage",
    "rate_limit_headers",
    "error_kind",
)


class TokenBucket:
    """Thread-safe token bucket refilled from a monotonic clock."""

    def __init__(
        self,
        capacity: float,
        refill_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if capacity <= 0 or refill_per_second <= 0:
            raise ValueError("Token bucket capacity and refill rate must be positive")
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self._clock = clock
        self._tokens = float(capacity)
        self._updated = clock()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = now - self._updated
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
            self._updated = now

    def try_acquire(self, cost: float = 1.0) -> bool:
        with self._lock:
            self._refill()
            if self._tokens >= cost:
                self._tokens -= cost
                return True
            return False

    def wait_seconds(self, cost: float = 1.0) -> float:
        with self._lock:
            self._refill()
            if self._tokens >= cost:
                return 0.0
            return (cost - self._tokens) / self.refill_per_second


class ModelBuckets:
    """One token bucket per model name; unknown models get a fresh full bucket."""

    def __init__(
        self,
        capacity: float,
        refill_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._capacity = capacity
        self._refill_per_second = refill_per_second
        self._clock = clock
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def bucket(self, model: str) -> TokenBucket:
        with self._lock:
            bucket = self._buckets.get(model)
            if bucket is None:
                bucket = TokenBucket(self._capacity, self._refill_per_second, clock=self._clock)
                self._buckets[model] = bucket
            return bucket

    def wait_seconds(self, model: str, cost: float = 1.0) -> float:
        return self.bucket(model).wait_seconds(cost)


@dataclass(frozen=True)
class LedgerEntry:
    """One attempted hosted call. Content is never stored; only metadata and usage."""

    timestamp: str
    role: str
    model: str
    outcome: str
    status_code: int | None
    latency_ms: float
    retry_count: int
    usage: dict[str, Any] | None
    rate_limit_headers: dict[str, str]
    error_kind: str | None = None

    def to_dict(self, *, secrets: tuple[str, ...] = ()) -> dict[str, Any]:
        data = asdict(self)
        data["usage"] = redact(self.usage, secrets=secrets)
        data["rate_limit_headers"] = redact(self.rate_limit_headers, secrets=secrets)
        return data


@dataclass
class CallLedger:
    """Append-only, thread-safe ledger with reconciliation helpers."""

    secrets: tuple[str, ...] = ()
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    entries: list[LedgerEntry] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(
        self,
        *,
        role: str,
        model: str,
        outcome: str,
        status_code: int | None,
        latency_ms: float,
        retry_count: int,
        usage: dict[str, Any] | None,
        headers: dict[str, str] | None = None,
        error_kind: str | None = None,
    ) -> LedgerEntry:
        safe_headers = {
            key: value for key, value in (headers or {}).items() if key.lower() in RATE_LIMIT_HEADERS
        }
        entry = LedgerEntry(
            timestamp=self.clock().isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            role=role,
            model=model,
            outcome=outcome,
            status_code=status_code,
            latency_ms=round(max(0.0, latency_ms), 3),
            retry_count=retry_count,
            usage=redact(usage, secrets=self.secrets),
            rate_limit_headers=redact(safe_headers, secrets=self.secrets),
            error_kind=error_kind,
        )
        with self._lock:
            self.entries.append(entry)
        return entry

    def to_list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [entry.to_dict(secrets=self.secrets) for entry in self.entries]

    def write_csv(self, path: Path) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(LEDGER_FIELDS)
            for row in self.to_list():
                writer.writerow(
                    [
                        row["timestamp"],
                        row["role"],
                        row["model"],
                        row["outcome"],
                        "" if row["status_code"] is None else row["status_code"],
                        row["latency_ms"],
                        row["retry_count"],
                        "" if row["usage"] is None else json.dumps(row["usage"], ensure_ascii=False),
                        json.dumps(row["rate_limit_headers"], ensure_ascii=False),
                        "" if row["error_kind"] is None else row["error_kind"],
                    ]
                )


def reconcile(entries: Sequence[LedgerEntry]) -> dict[str, Any]:
    """Count outcomes, retries, and measure RPM over the observed window."""
    attempted = len(entries)
    by_outcome: dict[str, int] = {}
    total_retries = 0
    total_tokens = 0
    for entry in entries:
        by_outcome[entry.outcome] = by_outcome.get(entry.outcome, 0) + 1
        total_retries += entry.retry_count
        if entry.usage:
            total = entry.usage.get("total_tokens")
            if isinstance(total, int):
                total_tokens += total
            else:
                for value in entry.usage.values():
                    if isinstance(value, int):
                        total_tokens += value
    timestamps = sorted(entry.timestamp for entry in entries)
    measured_rpm = None
    if len(timestamps) >= 2:
        first = datetime.fromisoformat(timestamps[0].replace("Z", "+00:00"))
        last = datetime.fromisoformat(timestamps[-1].replace("Z", "+00:00"))
        window_seconds = (last - first).total_seconds()
        if window_seconds > 0:
            measured_rpm = round(attempted / window_seconds * 60.0, 3)
    return {
        "attempted": attempted,
        "by_outcome": by_outcome,
        "total_retries": total_retries,
        "usage_tokens_total": total_tokens,
        "window_seconds": None if measured_rpm is None else round((last - first).total_seconds(), 3),
        "measured_rpm": measured_rpm,
    }
