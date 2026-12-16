"""P1-T06 structured observability: one trace ID per ingestion job, JSON logs.

`JobTrace` accumulates per-stage events (latency, call counts, retries, errors)
and `log_event` emits single-line JSON logs that correlate by `trace_id`
(PRD §12 Observability). No stack traces, credentials, or raw confidential
text are ever logged — callers pass only sanitized fields.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

LOGGER_NAME = "citerag.worker"


def new_trace_id() -> str:
    return uuid.uuid4().hex


def get_logger() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)


def log_event(logger: logging.Logger, *, trace_id: str, stage: str, event: str, **fields: Any) -> None:
    """Emit one structured JSON log line. Fields must be sanitized by the caller."""

    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "trace_id": trace_id, "stage": stage, "event": event}
    record.update(fields)
    logger.info(json.dumps(record, sort_keys=True, default=str))


@dataclass
class JobTrace:
    """Accumulates stage events for one ingestion job; `summary()` feeds proofs/logs."""

    trace_id: str
    logger: logging.Logger = field(default_factory=get_logger)
    events: list[dict[str, Any]] = field(default_factory=list)

    def event(self, *, stage: str, event: str, **fields: Any) -> None:
        entry = {"stage": stage, "event": event, **fields}
        self.events.append(entry)
        log_event(self.logger, trace_id=self.trace_id, stage=stage, event=event, **fields)

    def stage(self, stage: str):
        """Context manager timing one stage; records latency_ms on exit."""

        return _StageTimer(self, stage)

    def summary(self) -> dict[str, Any]:
        return {"trace_id": self.trace_id, "events": list(self.events)}


class _StageTimer:
    def __init__(self, trace: JobTrace, stage: str) -> None:
        self._trace = trace
        self._stage = stage
        self._start: float | None = None

    def __enter__(self) -> _StageTimer:
        self._start = time.perf_counter()
        self._trace.event(stage=self._stage, event="start")
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        elapsed_ms = int((time.perf_counter() - (self._start or time.perf_counter())) * 1000)
        self._trace.event(
            stage=self._stage, event="error" if exc_type else "done", latency_ms=elapsed_ms,
            error=None if exc_type is None else f"{exc_type.__name__}: {exc}",
        )
        return False


__all__ = ["LOGGER_NAME", "JobTrace", "get_logger", "log_event", "new_trace_id"]
