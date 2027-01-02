"""P6-T02 tests: DELETE /documents/{id} — scope-checked, retry-safe deletion.

Offline half: the route removes the document row (DB cascade covers pages,
blocks, and embedding-cache chunks), the stored original, and the Qdrant
points — vector points are deleted FIRST so any failure leaves a fully
retryable state (nothing half-deleted). A wired vector store that fails
yields 502 with the document untouched.

PG half (CITTERAG_PG_DSN, real empty PostgreSQL): PsycopgRepository
.delete_document is ownership-scoped, returns True/False, and cascades.

Zero hosted calls: sockets blocked by conftest; the fake vector store never
touches the network.
"""

from __future__ import annotations

import io
import os
import socket

import pytest
from fastapi.testclient import TestClient
from test_upload import _REAL, PDF, FakeRepo, make_collection

from apps.api.config import Settings
from apps.api.main import create_app
from apps.api.repositories.vector_store import VectorStoreError

PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    # ASGI in-process transport needs a working event-loop self-pipe on Windows
    # proactor loops; conftest blocks sockets, these routes make no outbound calls.
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


class FakeVectorStore:
    """Records scoped deletes; optionally fails like a down Qdrant."""

    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[tuple[str, int, int]] = []
        self.fail = fail

    def delete_document(self, collection: str, *, collection_id: int, doc_id: int) -> None:
        if self.fail:
            raise VectorStoreError("qdrant delete document failed: HTTP 503")
        self.calls.append((collection, collection_id, doc_id))


def make_delete_client(
    tmp_path, *, vector_store=None, max_bytes: int = 1024
) -> tuple[TestClient, FakeRepo]:
    settings = Settings(
        environment="test",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
        upload_max_bytes=max_bytes,
    )
    repo = FakeRepo()
    app = create_app(
        settings, repo, storage_root=tmp_path / "storage", vector_store=vector_store
    )
    return TestClient(app), repo


def _upload(client: TestClient, cid: int, filename: str = "a.pdf") -> dict:
    r = client.post(
        f"/collections/{cid}/documents",
        files={"file": (filename, io.BytesIO(PDF), "application/pdf")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _stored_original(tmp_path, sha256: str) -> list:
    directory = tmp_path / "storage" / "uploads" / sha256[:2]
    return sorted(directory.glob(f"{sha256}.*")) if directory.is_dir() else []


def test_delete_removes_row_and_stored_original(tmp_path):
    client, repo = make_delete_client(tmp_path)
    cid = make_collection(client)
    doc = _upload(client, cid)
    did = doc["document_id"]
    assert _stored_original(tmp_path, doc["sha256"]), "upload must store the original"

    r = client.delete(f"/documents/{did}")
    assert r.status_code == 204, r.text
    assert did not in repo.documents
    assert _stored_original(tmp_path, doc["sha256"]) == []
    assert client.get(f"/documents/{did}").status_code == 404


def test_delete_scopes_vector_call_and_runs_it_before_row_removal(tmp_path):
    vector = FakeVectorStore()
    client, repo = make_delete_client(tmp_path, vector_store=vector)
    cid = make_collection(client)
    doc = _upload(client, cid)
    did = doc["document_id"]

    assert client.delete(f"/documents/{did}").status_code == 204
    assert vector.calls == [("citterag_chunks", cid, did)]


def test_delete_unknown_document_404_no_side_effects(tmp_path):
    vector = FakeVectorStore()
    client, _ = make_delete_client(tmp_path, vector_store=vector)
    r = client.delete("/documents/9999")
    assert r.status_code == 404
    assert vector.calls == []


def test_delete_other_users_document_404_keeps_everything(tmp_path):
    vector = FakeVectorStore()
    client, repo = make_delete_client(tmp_path, vector_store=vector)
    cid = make_collection(client)
    doc = _upload(client, cid)
    did = doc["document_id"]
    repo.collections[cid] = type(repo.collections[cid])(
        id=cid, user_id=999, name="foreign", confidential=False
    )

    assert client.delete(f"/documents/{did}").status_code == 404
    assert did in repo.documents  # row untouched
    assert vector.calls == []  # no scoped delete for a document we do not own
    assert _stored_original(tmp_path, doc["sha256"])  # original untouched


def test_delete_twice_second_call_404(tmp_path):
    client, _ = make_delete_client(tmp_path)
    cid = make_collection(client)
    did = _upload(client, cid)["document_id"]
    assert client.delete(f"/documents/{did}").status_code == 204
    assert client.delete(f"/documents/{did}").status_code == 404


def test_vector_failure_502_document_untouched_and_retry_safe(tmp_path):
    vector = FakeVectorStore(fail=True)
    client, repo = make_delete_client(tmp_path, vector_store=vector)
    cid = make_collection(client)
    doc = _upload(client, cid)
    did = doc["document_id"]

    r = client.delete(f"/documents/{did}")
    assert r.status_code == 502
    assert did in repo.documents  # DB row still there: nothing was half-deleted
    assert _stored_original(tmp_path, doc["sha256"])  # original still there

    # retry after the store recovers succeeds and cleans everything
    vector.fail = False
    assert client.delete(f"/documents/{did}").status_code == 204
    assert vector.calls == [("citterag_chunks", cid, did)]
    assert did not in repo.documents


def test_delete_without_vector_store_wired_still_succeeds(tmp_path):
    """Queued documents have no points; deletion must not require Qdrant."""
    client, repo = make_delete_client(tmp_path, vector_store=None)
    cid = make_collection(client)
    did = _upload(client, cid)["document_id"]
    assert client.delete(f"/documents/{did}").status_code == 204
    assert did not in repo.documents


# -- PG-gated: PsycopgRepository.delete_document against a real empty PostgreSQL


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_pg_delete_document_scoped_and_cascading():
    from apps.api.db import migrate
    from apps.api.db.repository import PsycopgRepository

    migrate.down(PG_DSN, all=True)
    migrate.up(PG_DSN)
    try:
        repo = PsycopgRepository(PG_DSN)
        user_id = repo.dev_user_id(email="del@b.c")
        intruder_id = repo.dev_user_id(email="other@b.c")
        collection = repo.create_collection(user_id=user_id, name="del", confidential=False)
        doc = repo.create_document(collection_id=collection.id, filename="d.pdf", sha256="ab" * 32)
        page = repo.add_page(
            document_id=doc.id, page_no=1, render_dpi=150, render_w=10, render_h=10,
            scale_to_pdf=1.0, artifact_path="x.png",
        )
        repo.add_block(
            page_id=page.id, order_idx=0, class_="text", bbox_norm=[0, 0, 1, 1],
            bbox_px=[0, 0, 10, 10], bbox_pdf=[0, 0, 1, 1], text="t", html=None,
        )

        # foreign user cannot delete: scoped False, row survives
        assert repo.delete_document(document_id=doc.id, user_id=intruder_id) is False
        assert repo.get_document(document_id=doc.id, user_id=user_id) is not None

        assert repo.delete_document(document_id=doc.id, user_id=user_id) is True
        assert repo.get_document(document_id=doc.id, user_id=user_id) is None
        assert repo.delete_document(document_id=doc.id, user_id=user_id) is False

        # cascade: pages and blocks for the document are gone
        import psycopg

        with psycopg.connect(PG_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM pages WHERE document_id = %s", (doc.id,))
                assert cur.fetchone()[0] == 0
                cur.execute("SELECT count(*) FROM blocks WHERE page_id = %s", (page.id,))
                assert cur.fetchone()[0] == 0
    finally:
        migrate.down(PG_DSN, all=True)