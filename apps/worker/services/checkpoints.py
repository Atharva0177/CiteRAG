"""P1-T05 durable checkpoints + deterministic keys (idempotent, resumable).

Job/page keys are deterministic functions of IDs, so a rerun after a worker
restart reattaches to the same logical work instead of duplicating it. Page
state lives in `pages` (parse_status, retry_count, raw_output); document state
in `documents` (status, pages_done, job_id, trace_id, error).
"""

from __future__ import annotations

from typing import Any

MAX_PAGE_ATTEMPTS = 3  # initial try + two retries (D-F04 "retry twice")


class ParseServiceOutage(RuntimeError):
    """Parse service unreachable: job pauses instead of terminally failing."""


def job_key(document_id: int) -> str:
    return f"ingest:doc:{document_id}"


def page_key(document_id: int, page_no: int) -> str:
    return f"{job_key(document_id)}:page:{page_no}"


def classify_error(exc: BaseException) -> str:
    """Outage (connection-level) vs parse failure vs other."""

    if isinstance(exc, ParseServiceOutage):
        return "outage"
    name = type(exc).__name__.lower()
    if any(tok in name for tok in ("connection", "timeout", "unavailable", "refused")):
        return "outage"
    return "parse"


def next_page_to_process(pages: list[Any]) -> Any | None:
    """First page not done; failed pages are eligible again only via a fresh job run."""

    for page in sorted(pages, key=lambda p: p.page_no):
        if page.parse_status in {"queued", "rendering", "parsing"}:
            return page
    return None


def pages_done_count(pages: list[Any]) -> int:
    return sum(1 for p in pages if p.parse_status == "done")


def should_retry(page: Any) -> bool:
    """D-F04: retry a failed page twice (3 attempts total), then mark failed."""

    return page.retry_count < MAX_PAGE_ATTEMPTS - 1
