"""P1-T05 offline tests: idempotent, resumable, failure-safe ingestion.

Fake repo + scripted fake parser; Celery app built eager (no broker). No
hosted calls, no live parse service. Simulates worker restart by rerunning
run_ingestion, and parse-service outage via ConnectionError.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_parse_postprocess import make_document  # reuse fake document builder

from apps.api.db.models import Block, Document, Page
from apps.api.privacy import PrivacyPolicyError
from apps.worker.celery_app import create_celery_app
from apps.worker.services.checkpoints import (
    MAX_PAGE_ATTEMPTS,
    job_key,
    page_key,
    should_retry,
)
from apps.worker.tasks.ingest import register_tasks, run_ingestion


def make_pdf(path: Path, pages: int = 2) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=595.28, height=841.89)
    doc.save(str(path))
    doc.close()
    return path


class ScriptedParser:
    """Fails on given page content errors; ConnectionError simulates outage."""

    def __init__(self, fail_pages: dict[int, BaseException] | None = None):
        self.fail_pages = fail_pages or {}
        self.calls: list[tuple[int, int]] = []

    def parse_double(self, image):
        # page number unknown here; fail by image size is awkward — use call order
        self.calls.append(image.size)
        n = len(self.calls)
        exc = self.fail_pages.get(n)
        if exc:
            raise exc
        return make_document(image.size)


class FakeRepo:
    def __init__(self):
        self.pages: dict[int, Page] = {}
        self.blocks: list[Block] = []
        self.doc = Document(id=7, collection_id=1, filename="d.pdf", sha256="ab" * 32)

    # P1-T02/T03/T04 surface
    def get_page(self, *, page_id):
        return self.pages.get(page_id)

    def add_block(self, *, page_id, order_idx, class_, bbox_norm, bbox_px, bbox_pdf, text, html):
        b = Block(id=len(self.blocks) + 1, page_id=page_id, order_idx=order_idx, class_=class_,
                  bbox_norm=bbox_norm, bbox_px=bbox_px, bbox_pdf=bbox_pdf, text=text, html=html)
        self.blocks.append(b)
        return b

    def set_page_parse_result(self, *, page_id, status, raw_output, parse_ms, error=None):
        p = self.pages[page_id]
        fields = {**p.__dict__, "parse_status": status, "raw_output": raw_output, "parse_ms": parse_ms, "error": error}
        self.pages[page_id] = Page(**fields)

    def set_page_error(self, *, page_id, error):
        p = self.pages[page_id]
        self.pages[page_id] = Page(**{**p.__dict__, "error": error})

    def get_document_by_id(self, *, document_id):
        return self.doc

    # P1-T05 surface
    def list_pages(self, *, document_id):
        return [p for p in self.pages.values() if p.document_id == document_id]

    def set_document_status(self, *, document_id, status, error=None):
        self.doc = Document(**{**self.doc.__dict__, "status": status, "error": error})

    def set_document_job(self, *, document_id, job_id, trace_id):
        self.doc = Document(**{**self.doc.__dict__, "job_id": job_id, "trace_id": trace_id})

    def set_pages_done(self, *, document_id, pages_done):
        self.doc = Document(**{**self.doc.__dict__, "pages_done": pages_done})

    def increment_page_retry(self, *, page_id):
        p = self.pages[page_id]
        rc = p.retry_count + 1
        self.pages[page_id] = Page(**{**p.__dict__, "retry_count": rc})
        return rc

    def set_page_count(self, *, document_id, page_count):
        self.doc = Document(**{**self.doc.__dict__, "page_count": page_count})

    # render support
    def add_page(self, *, document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, artifact_path):
        p = Page(id=len(self.pages) + 1, document_id=document_id, page_no=page_no, render_dpi=render_dpi,
                 render_w=render_w, render_h=render_h, scale_to_pdf=scale_to_pdf, artifact_path=artifact_path)
        self.pages[p.id] = p
        return p


def run(repo, tmp_path, parser, *, confidential=False, source=None):
    src = source or make_pdf(tmp_path / "doc.pdf")
    return run_ingestion(
        repo=repo, document_id=7, source_path=src, parser_factory=lambda: parser,
        renders_root=tmp_path / "renders", confidential=confidential, job_id="job-1", trace_id="trace-1",
    )


def test_happy_path_all_pages_done(tmp_path):
    repo = FakeRepo()
    summary = run(repo, tmp_path, ScriptedParser())
    assert summary["completed"] and summary["pages_done"] == 2 and summary["page_count"] == 2
    assert all(p["status"] == "done" for p in summary["pages"])
    assert repo.doc.status == "parsing" and repo.doc.pages_done == 2
    assert repo.doc.job_id == "job-1"  # explicit job id wins; default is job_key(document_id)
    assert len(repo.blocks) == 2  # one block per page from make_document
    assert all(p.parse_status == "done" and p.raw_output for p in repo.pages.values())


def test_rerun_is_idempotent_no_duplicates(tmp_path):
    repo = FakeRepo()
    src = make_pdf(tmp_path / "doc.pdf")
    run(repo, tmp_path, ScriptedParser(), source=src)
    blocks_before = len(repo.blocks)
    src.unlink()  # source gone: rerun must reconcile from checkpoints, not re-render
    summary = run(repo, tmp_path, ScriptedParser(), source=src)
    assert summary["completed"] and len(repo.blocks) == blocks_before
    assert len(repo.pages) == 2


def test_failed_page_retried_twice_then_failed_not_document(tmp_path):
    repo = FakeRepo()
    # fail every call on page 2 (2nd parse call), page 1 succeeds
    parser = ScriptedParser(fail_pages={2: ValueError("poison"), 3: ValueError("poison"), 4: ValueError("poison")})
    summary = run(repo, tmp_path, parser)
    pages = {p.page_no: p for p in repo.list_pages(document_id=7)}
    assert pages[1].parse_status == "done"
    # 3 attempts total; retry_count records the 2 retries actually performed
    assert pages[2].parse_status == "failed" and pages[2].retry_count == MAX_PAGE_ATTEMPTS - 1
    assert repo.doc.status == "parsing"  # document NOT failed (D-F04)
    assert summary["completed"] is True


def test_outage_pauses_job_and_recovers(tmp_path):
    repo = FakeRepo()
    outage = ScriptedParser(fail_pages={1: ConnectionError("parse service down")})
    summary = run(repo, tmp_path, outage)
    assert summary["paused"] is True
    pages = repo.list_pages(document_id=7)
    assert all(p.parse_status == "queued" and p.retry_count == 0 for p in pages)  # not failed, budget intact
    assert repo.doc.status == "parsing" and repo.doc.error and "down" in repo.doc.error
    # service "restarts": rerun with healthy parser completes
    summary2 = run(repo, tmp_path, ScriptedParser())
    assert summary2["completed"] and summary2["paused"] is False
    assert all(p.parse_status == "done" for p in repo.list_pages(document_id=7))


def test_resume_skips_done_pages(tmp_path):
    repo = FakeRepo()
    # page 1 ok, page 2 outage on first run
    parser1 = ScriptedParser(fail_pages={2: ConnectionError("down")})
    run(repo, tmp_path, parser1)
    parser2 = ScriptedParser()  # healthy; page1 must not be re-parsed
    summary = run(repo, tmp_path, parser2)
    assert summary["completed"]
    assert len(parser2.calls) == 1  # page 1 already done: only page 2 parsed
    assert len(repo.blocks) == 2


def test_confidential_denied_before_any_work(tmp_path):
    repo = FakeRepo()
    with pytest.raises(PrivacyPolicyError):
        run(repo, tmp_path, ScriptedParser(), confidential=True)
    assert repo.pages == {} and repo.blocks == []
    assert not (tmp_path / "renders").exists() or not any((tmp_path / "renders").rglob("*.png"))


def test_deterministic_keys():
    assert job_key(7) == "ingest:doc:7"
    assert page_key(7, 3) == "ingest:doc:7:page:3"


def test_retry_budget_rule():
    class P:
        retry_count = 0

    assert should_retry(P())
    P.retry_count = MAX_PAGE_ATTEMPTS - 1
    assert not should_retry(P)


def test_celery_app_eager_registers_task():
    app = create_celery_app(eager=True)
    assert app.conf.task_always_eager is True
    register_tasks(app)
    assert "apps.worker.tasks.ingest.ingest_document" in app.tasks
