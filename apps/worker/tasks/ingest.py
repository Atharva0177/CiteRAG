"""P1-T05 ingestion orchestration: privacy gate, render, parse with retry, resume.

Chain render -> parse -> postprocess per page under deterministic keys
(`apps/worker/services/checkpoints.py`). Idempotent: rerunning a document skips
pages already `done` and never re-renders when page rows exist. A failed page
is retried twice (3 attempts) then marked `failed` without failing the
document. A parse-service outage pauses the job (page stays queued, document
not failed). Confidential collections are denied before any chunk leaves the
machine (D-F10). No hosted calls here; the parser is injected.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from apps.api.privacy import PrivacyPolicy, PrivacyPolicyError, load_privacy_policy
from apps.worker.observability import JobTrace, new_trace_id
from apps.worker.services.checkpoints import (
    MAX_PAGE_ATTEMPTS,
    ParseServiceOutage,
    classify_error,
    job_key,
    page_key,
    pages_done_count,
)
from apps.worker.tasks import render as render_task
from apps.worker.tasks.parse import ParseError, parse_page


def plan_ingestion(*, confidential: bool, policy_path: str | Path | None = None) -> PrivacyPolicy:
    """Return the policy if hosted indexing is allowed; raise before any hosted call."""

    policy = load_privacy_policy(policy_path) if policy_path else load_privacy_policy()
    policy.assert_hosted_allowed(confidential=confidential)
    return policy


def _run_page_with_retry(*, repo, page, image_path: Path, parser: Any, trace: JobTrace | None = None) -> str:
    """Parse one page; retry up to MAX_PAGE_ATTEMPTS; outage pauses without consuming attempts."""

    for attempt in range(MAX_PAGE_ATTEMPTS):  # initial try + two retries
        if page.parse_status == "done":
            return "done"
        try:
            parse_page(repo=repo, page_id=page.id, image_path=image_path, parser=parser)
            return "done"
        except ParseError as exc:
            if classify_error(exc.__cause__ or exc) == "outage":
                # pause: page stays non-failed, retry budget not consumed
                repo.set_page_error(page_id=page.id, error=str(exc))
                if trace:
                    trace.event(stage="parse", event="outage", page_id=page.id, page_no=page.page_no, error=str(exc))
                raise ParseServiceOutage(str(exc)) from exc
            if attempt < MAX_PAGE_ATTEMPTS - 1:
                repo.increment_page_retry(page_id=page.id)  # retry_count = retries done
                if trace:
                    trace.event(stage="parse", event="retry", page_id=page.id, page_no=page.page_no,
                                attempt=attempt + 1, error=str(exc))
                continue
            repo.set_page_parse_result(
                page_id=page.id, status="failed", raw_output=None, parse_ms=None, error=str(exc)
            )
            if trace:
                trace.event(stage="parse", event="failed", page_id=page.id, page_no=page.page_no,
                            attempts=MAX_PAGE_ATTEMPTS, error=str(exc))
            return "failed"
    return "failed"  # unreachable: last attempt always returns above


def run_ingestion(
    *,
    repo,
    document_id: int,
    source_path: Path,
    parser_factory: Callable[[], Any],
    renders_root: Path,
    confidential: bool = False,
    job_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Run (or resume) ingestion for one document. Returns a job summary."""

    plan_ingestion(confidential=confidential)  # D-F10: deny before any hosted-bound work
    # P1-T06: one trace ID per job — keep the API-stamped trace if present, else mint one
    existing = repo.get_document_by_id(document_id=document_id)
    trace_id = trace_id or (existing.trace_id if existing else None) or new_trace_id()
    trace = JobTrace(trace_id=trace_id)
    job = job_id or job_key(document_id)
    repo.set_document_job(document_id=document_id, job_id=job, trace_id=trace_id)
    trace.event(stage="job", event="start", job_id=job, document_id=document_id)
    repo.set_document_status(document_id=document_id, status="rendering")

    # Render is idempotent: page rows already present => skip rendering entirely.
    pages = repo.list_pages(document_id=document_id)
    if not pages:
        with trace.stage("render"):
            records = render_task.render_document(source_path, document_id=document_id, renders_root=renders_root)
            render_task.persist_pages(repo, document_id=document_id, records=records)
        trace.event(stage="render", event="persisted", page_count=len(records))
        pages = repo.list_pages(document_id=document_id)
    else:
        trace.event(stage="render", event="skipped", reason="page rows already present", page_count=len(pages))

    repo.set_document_status(document_id=document_id, status="parsing")
    parser = parser_factory()
    summary: dict[str, Any] = {
        "job": job, "trace_id": trace_id, "pages": [], "paused": False, "completed": False,
    }
    try:
        for page in pages:
            if page.parse_status == "done":
                summary["pages"].append(
                    {"page": page.page_no, "status": "done", "key": page_key(document_id, page.page_no)}
                )
                continue
            image_path = renders_root / str(document_id) / (page.artifact_path or f"page_{page.page_no:04d}.png")
            with trace.stage("parse"):
                status = _run_page_with_retry(
                    repo=repo, page=page, image_path=image_path, parser=parser, trace=trace
                )
            refreshed = repo.get_page(page_id=page.id)
            trace.event(stage="parse", event="page", page_no=page.page_no, status=status,
                        parse_ms=refreshed.parse_ms if refreshed else None)
            summary["pages"].append(
                {"page": page.page_no, "status": status, "key": page_key(document_id, page.page_no)}
            )
    except ParseServiceOutage as exc:
        # pause, do not fail: document stays resumable, page not marked failed
        summary["paused"] = True
        summary["error"] = str(exc)
        repo.set_document_status(document_id=document_id, status="parsing", error=str(exc))
        repo.set_pages_done(
            document_id=document_id, pages_done=pages_done_count(repo.list_pages(document_id=document_id))
        )
        trace.event(stage="job", event="paused", error=str(exc))
        summary["trace"] = trace.summary()
        return summary

    done = pages_done_count(repo.list_pages(document_id=document_id))
    repo.set_pages_done(document_id=document_id, pages_done=done)
    summary["completed"] = all(p.parse_status in {"done", "failed"} for p in repo.list_pages(document_id=document_id))
    summary["pages_done"] = done
    summary["page_count"] = len(pages)
    trace.event(stage="job", event="done" if summary["completed"] else "partial",
                pages_done=done, page_count=len(pages))
    # document is not failed when individual pages failed (D-F04); final stage
    # advancement (chunking+) belongs to later tasks, so status stays 'parsing'.
    summary["trace"] = trace.summary()
    return summary


def register_tasks(celery_app) -> None:
    """Register the ingestion task on a Celery app (eager in tests)."""

    @celery_app.task(name="apps.worker.tasks.ingest.ingest_document")
    def ingest_document(document_id: int, source_path: str, *, confidential: bool = False) -> dict[str, Any]:
        import os

        from apps.api.db.repository import PsycopgRepository

        repo = PsycopgRepository(os.environ["DATABASE_URL"])
        renders_root = Path(os.environ.get("CITERAG_RENDERS_ROOT", "storage/renders"))

        def parser_factory():
            from apps.parse_service.client import build_parser

            return build_parser(os.environ.get("PARSE_SERVICE_URL", "http://127.0.0.1:8000/v1"))

        return run_ingestion(
            repo=repo,
            document_id=document_id,
            source_path=Path(source_path),
            parser_factory=parser_factory,
            renders_root=renders_root,
            confidential=confidential,
        )


__all__ = ["plan_ingestion", "run_ingestion", "register_tasks", "PrivacyPolicyError", "ParseServiceOutage"]
