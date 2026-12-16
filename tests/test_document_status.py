"""P1-T06 offline tests: GET /documents/{id} status API + trace propagation/logs.

Covers all seven document states, zero-page documents, unknown/cross-user 404s,
in-flight parsing with page-level errors (no stack traces), terminal states, and
one trace ID flowing upload -> worker -> structured JSON logs with stage latency.
"""

from __future__ import annotations

import json
import logging
import socket

import pytest
from test_ingestion_recovery import FakeRepo, ScriptedParser, make_pdf
from test_upload import _REAL, PDF, make_client, make_collection

from apps.api.db.models import DOCUMENT_STATES, Collection, Document, Page
from apps.worker.observability import JobTrace, log_event, new_trace_id
from apps.worker.tasks.ingest import run_ingestion


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    # ASGI in-process transport needs a working event-loop self-pipe on Windows
    # proactor loops; conftest blocks sockets, these routes make no outbound calls.
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


def _set_doc(repo, doc_id, **fields):
    d = repo.documents[doc_id]
    repo.documents[doc_id] = Document(**{**d.__dict__, **fields})


def _add_pages(repo, doc_id, pages):
    repo.pages_list = {doc_id: pages}


def _page(no, status="queued", **kw):
    return Page(id=no, document_id=7, page_no=no, parse_status=status, **kw)


def test_upload_stamps_trace_id(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("a.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["trace_id"] and len(body["trace_id"]) == 32
    assert repo.documents[body["document_id"]].trace_id == body["trace_id"]


def test_zero_page_document_queued(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("a.pdf", PDF, "application/pdf")})
    did = r.json()["document_id"]
    s = client.get(f"/documents/{did}")
    assert s.status_code == 200
    j = s.json()
    assert j["status"] == "queued" and j["page_count"] == 0 and j["pages_done"] == 0
    assert j["pages_failed"] == 0 and j["pages"] == []
    assert j["trace_id"] == r.json()["trace_id"]


@pytest.mark.parametrize("state", DOCUMENT_STATES)
def test_every_document_state_exposed(tmp_path, state):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    did = client.post(
        f"/collections/{cid}/documents", files={"file": ("a.pdf", PDF, "application/pdf")}
    ).json()["document_id"]
    _set_doc(repo, did, status=state, page_count=3, pages_done=2)
    j = client.get(f"/documents/{did}").json()
    assert j["status"] == state
    assert j["page_count"] == 3 and j["pages_done"] == 2 and j["pages_failed"] == 0


def test_unknown_document_404(tmp_path):
    client, _ = make_client(tmp_path)
    assert client.get("/documents/9999").status_code == 404


def test_other_users_document_404(tmp_path):
    client, repo = make_client(tmp_path)
    # document whose collection belongs to another user
    repo.collections[99] = Collection(id=99, user_id=42, name="foreign")
    repo.documents[123] = Document(id=123, collection_id=99, filename="x.pdf", sha256="cc" * 32)
    assert client.get("/documents/123").status_code == 404


def test_in_flight_parsing_with_page_level_errors_no_stack_trace(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    did = client.post(
        f"/collections/{cid}/documents", files={"file": ("a.pdf", PDF, "application/pdf")}
    ).json()["document_id"]
    _set_doc(repo, did, status="parsing", page_count=2, pages_done=1, error=None)
    _add_pages(repo, did, [
        _page(1, "done", parse_ms=812, render_dpi=150, render_w=1240, render_h=1754),
        _page(2, "failed", retry_count=2, error="page 2: poison"),
    ])
    j = client.get(f"/documents/{did}").json()
    assert j["status"] == "parsing" and j["pages_done"] == 1 and j["pages_failed"] == 1
    assert [p["page_no"] for p in j["pages"]] == [1, 2]
    assert j["pages"][0]["parse_ms"] == 812 and j["pages"][0]["render_w"] == 1240
    assert j["pages"][1]["parse_status"] == "failed" and j["pages"][1]["retry_count"] == 2
    assert j["pages"][1]["error"] == "page 2: poison"
    assert "Traceback" not in json.dumps(j)  # sanitized: no stack traces leak


def test_terminal_indexed_state(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    did = client.post(
        f"/collections/{cid}/documents", files={"file": ("a.pdf", PDF, "application/pdf")}
    ).json()["document_id"]
    _set_doc(repo, did, status="indexed", page_count=2, pages_done=2, job_id="ingest:doc:1")
    _add_pages(repo, did, [_page(1, "done", parse_ms=100), _page(2, "done", parse_ms=120)])
    j = client.get(f"/documents/{did}").json()
    assert j["status"] == "indexed" and j["pages_done"] == 2 and j["job_id"] == "ingest:doc:1"
    assert all(p["parse_status"] == "done" for p in j["pages"])


def test_run_ingestion_keeps_api_trace_id_and_logs_stages(tmp_path, caplog):
    repo = FakeRepo()
    repo.doc = Document(id=7, collection_id=1, filename="d.pdf", sha256="ab" * 32, trace_id="api-trace-123")
    src = make_pdf(tmp_path / "doc.pdf")
    with caplog.at_level(logging.INFO, logger="citerag.worker"):
        summary = run_ingestion(
            repo=repo, document_id=7, source_path=src, parser_factory=lambda: ScriptedParser(),
            renders_root=tmp_path / "renders",  # no trace_id passed: must reuse the API-stamped one
        )
    assert summary["trace_id"] == "api-trace-123"
    assert repo.doc.trace_id == "api-trace-123"
    stages = {e["stage"] for e in summary["trace"]["events"]}
    assert {"job", "render", "parse"} <= stages
    # structured JSON logs carry the same trace ID
    lines = [r.getMessage() for r in caplog.records if r.name == "citerag.worker"]
    assert lines and all(json.loads(m)["trace_id"] == "api-trace-123" for m in lines)
    assert any(json.loads(m)["stage"] == "parse" for m in lines)


def test_run_ingestion_mints_trace_id_when_absent(tmp_path):
    repo = FakeRepo()
    src = make_pdf(tmp_path / "doc.pdf")
    summary = run_ingestion(
        repo=repo, document_id=7, source_path=src, parser_factory=lambda: ScriptedParser(),
        renders_root=tmp_path / "renders",
    )
    assert summary["trace_id"] and len(summary["trace_id"]) == 32
    assert repo.doc.trace_id == summary["trace_id"]


def test_failed_page_error_recorded_and_trace_has_retry_events(tmp_path):
    repo = FakeRepo()
    src = make_pdf(tmp_path / "doc.pdf")
    parser = ScriptedParser(fail_pages={2: ValueError("poison"), 3: ValueError("poison"), 4: ValueError("poison")})
    summary = run_ingestion(
        repo=repo, document_id=7, source_path=src, parser_factory=lambda: parser,
        renders_root=tmp_path / "renders",
    )
    pages = {p.page_no: p for p in repo.list_pages(document_id=7)}
    assert pages[2].parse_status == "failed" and pages[2].error and "poison" in pages[2].error
    events = summary["trace"]["events"]
    assert sum(1 for e in events if e["event"] == "retry") == 2
    assert any(e["event"] == "failed" and "poison" in (e.get("error") or "") for e in events)


def test_observability_units(caplog):
    assert len(new_trace_id()) == 32 and new_trace_id() != new_trace_id()
    logger = logging.getLogger("citerag.worker")
    with caplog.at_level(logging.INFO, logger="citerag.worker"):
        log_event(logger, trace_id="t1", stage="parse", event="page", page_no=1, parse_ms=5)
    rec = json.loads(caplog.records[-1].getMessage())
    assert rec["trace_id"] == "t1" and rec["stage"] == "parse" and rec["parse_ms"] == 5

    trace = JobTrace(trace_id="t2")
    with trace.stage("render"):
        pass
    s = trace.summary()
    assert s["trace_id"] == "t2"
    assert any(e["event"] == "done" and "latency_ms" in e for e in s["events"])
