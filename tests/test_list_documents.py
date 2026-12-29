"""P6-T02 tests: GET /collections/{collection_id}/documents — library listing.

The library page needs a collection-scoped document summary list (filename,
status, page counts, timestamps). Ownership is enforced by the same join the
other document routes use; unknown and foreign collections are both 404 (never
403 — scope existence is not disclosed, matching the chat routes).
"""

from __future__ import annotations

import io
import os
import socket

import pytest
from test_upload import _REAL, PDF, make_client, make_collection

PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


def test_lists_documents_newest_last_with_summary_fields(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    first = client.post(
        f"/collections/{cid}/documents", files={"file": ("a.pdf", io.BytesIO(PDF), "application/pdf")}
    ).json()
    second = client.post(
        f"/collections/{cid}/documents",
        files={"file": ("b.png", b"\x89PNG\r\n\x1a\n" + b"y" * 32, "image/png")},
    ).json()
    # simulate ingestion progress on the first document, one failed page on the second
    from apps.api.db.models import Page

    d = repo.documents[first["document_id"]]
    repo.documents[d.id] = type(d)(**{**d.__dict__, "status": "indexed", "page_count": 4, "pages_done": 4})
    second_id = second["document_id"]
    repo.pages_list = {
        second_id: [
            Page(id=1, document_id=second_id, page_no=1, parse_status="done"),
            Page(id=2, document_id=second_id, page_no=2, parse_status="failed"),
        ]
    }

    r = client.get(f"/collections/{cid}/documents")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [row["document_id"] for row in body] == [first["document_id"], second["document_id"]]
    assert body[0]["filename"] == "a.pdf"
    assert body[0]["status"] == "indexed"
    assert body[0]["page_count"] == 4 and body[0]["pages_done"] == 4 and body[0]["pages_failed"] == 0
    assert body[1]["status"] == "queued" and body[1]["page_count"] == 0
    assert body[1]["pages_failed"] == 1  # partial page failure visible in the library
    assert body[0]["sha256"] == first["sha256"]


def test_empty_collection_lists_nothing(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client)
    assert client.get(f"/collections/{cid}/documents").json() == []


def test_unknown_collection_404(tmp_path):
    client, _ = make_client(tmp_path)
    assert client.get("/collections/9999/documents").status_code == 404


def test_foreign_collection_404(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    repo.collections[cid] = type(repo.collections[cid])(id=cid, user_id=999, name="foreign", confidential=False)
    assert client.get(f"/collections/{cid}/documents").status_code == 404


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_pg_list_documents_scoped_and_ordered():
    from apps.api.db import migrate
    from apps.api.db.repository import PsycopgRepository

    migrate.down(PG_DSN, all=True)
    migrate.up(PG_DSN)
    try:
        repo = PsycopgRepository(PG_DSN)
        user_id = repo.dev_user_id(email="list@b.c")
        intruder_id = repo.dev_user_id(email="other@b.c")
        collection = repo.create_collection(user_id=user_id, name="list", confidential=False)
        a = repo.create_document(collection_id=collection.id, filename="a.pdf", sha256="aa" * 32)
        repo.create_document(collection_id=collection.id, filename="b.pdf", sha256="bb" * 32)
        repo.set_document_status(document_id=a.id, status="indexed")
        repo.set_page_count(document_id=a.id, page_count=3)

        rows = repo.list_documents(collection_id=collection.id, user_id=user_id)
        assert [d.id for d in rows] == [a.id, rows[1].id]
        assert rows[0].status == "indexed" and rows[0].page_count == 3

        # foreign user sees nothing, not even a 403-style leak
        assert repo.list_documents(collection_id=collection.id, user_id=intruder_id) == []
    finally:
        migrate.down(PG_DSN, all=True)