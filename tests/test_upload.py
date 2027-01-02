"""P1-T02 offline tests: collections, validated upload, duplicates, privacy gate.

Zero hosted calls: sockets blocked by conftest; app uses a fake repository and
tmp storage root. Dev identity is used only because environment == "test".
"""

from __future__ import annotations

import io
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.db.models import Collection, Document
from apps.api.main import create_app
from apps.api.privacy import PrivacyPolicyError
from apps.api.services.storage import UploadRejected, sanitize_filename, validate_upload
from apps.worker.tasks.ingest import plan_ingestion

# Captured before conftest patches them: the ASGI in-process transport needs a
# working event-loop self-pipe on Windows. These routes make no outbound calls;
# the hosted-call block is asserted separately via plan_ingestion raising.
_REAL = (socket.create_connection, socket.socket.connect, socket.socket.connect_ex)


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])

PDF = b"%PDF-1.4 fake but valid magic\n" + b"x" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"y" * 32
JPG = b"\xff\xd8\xff\xe0" + b"z" * 32


class FakeRepo:
    def __init__(self) -> None:
        self._cid = 1
        self._did = 1
        self.collections: dict[int, Collection] = {}
        self.documents: dict[int, Document] = {}

    def dev_user_id(self, *, email: str) -> int:
        return 1

    def create_collection(self, *, user_id: int, name: str, confidential: bool) -> Collection:
        if any(c.user_id == user_id and c.name == name for c in self.collections.values()):
            raise Exception("collections_user_name_unique violation")
        c = Collection(id=self._cid, user_id=user_id, name=name, confidential=confidential)
        self.collections[c.id] = c
        self._cid += 1
        return c

    def list_collections(self, *, user_id: int) -> list[Collection]:
        return [c for c in self.collections.values() if c.user_id == user_id]

    def get_collection(self, *, collection_id: int, user_id: int) -> Collection | None:
        c = self.collections.get(collection_id)
        return c if c is not None and c.user_id == user_id else None

    def find_document_by_sha(self, *, collection_id: int, sha256: str) -> Document | None:
        for d in self.documents.values():
            if d.collection_id == collection_id and d.sha256 == sha256:
                return d
        return None

    def create_document(self, *, collection_id: int, filename: str, sha256: str) -> Document:
        d = Document(id=self._did, collection_id=collection_id, filename=filename, sha256=sha256)
        self.documents[d.id] = d
        self._did += 1
        return d

    def set_document_job(self, *, document_id: int, job_id, trace_id) -> None:
        d = self.documents[document_id]
        self.documents[document_id] = Document(**{**d.__dict__, "job_id": job_id, "trace_id": trace_id})

    def get_document(self, *, document_id: int, user_id: int) -> Document | None:
        d = self.documents.get(document_id)
        if d is None:
            return None
        c = self.collections.get(d.collection_id)
        return d if c is not None and c.user_id == user_id else None

    def get_document_by_id(self, *, document_id: int) -> Document | None:
        return self.documents.get(document_id)

    def list_documents(self, *, collection_id: int, user_id: int) -> list:
        c = self.collections.get(collection_id)
        if c is None or c.user_id != user_id:
            return []
        return [d for d in sorted(self.documents.values(), key=lambda d: d.id) if d.collection_id == collection_id]

    def delete_document(self, *, document_id: int, user_id: int) -> bool:
        d = self.documents.get(document_id)
        if d is None:
            return False
        c = self.collections.get(d.collection_id)
        if c is None or c.user_id != user_id:
            return False
        del self.documents[document_id]
        return True

    def list_pages(self, *, document_id: int) -> list:
        return getattr(self, "pages_list", {}).get(document_id, [])


def make_client(tmp_path: Path, *, max_bytes: int = 1024) -> tuple[TestClient, FakeRepo]:
    settings = Settings(
        environment="test",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
        upload_max_bytes=max_bytes,
    )
    repo = FakeRepo()
    app = create_app(settings, repo, storage_root=tmp_path / "storage")
    return TestClient(app), repo


def make_collection(client: TestClient, name: str = "c1", confidential: bool = False) -> int:
    r = client.post("/collections", json={"name": name, "confidential": confidential})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_create_and_list_collections(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client, "papers")
    r = client.get("/collections")
    assert r.status_code == 200
    assert r.json() == [{"id": cid, "name": "papers", "confidential": False}]


def test_duplicate_collection_name_rejected_409(tmp_path):
    client, _ = make_client(tmp_path)
    make_collection(client, "dup")
    r = client.post("/collections", json={"name": "dup"})
    assert r.status_code == 409


@pytest.mark.parametrize("payload,filename", [(PDF, "a.pdf"), (PNG, "b.png"), (JPG, "c.jpg"), (JPG, "c.jpeg")])
def test_upload_supported_types_accepted(tmp_path, payload, filename):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(
        f"/collections/{cid}/documents", files={"file": (filename, io.BytesIO(payload), "application/octet-stream")}
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["duplicate"] is False
    assert body["status"] == "queued"
    assert len(body["sha256"]) == 64
    doc = repo.documents[body["document_id"]]
    stored = tmp_path / "storage" / "uploads" / doc.sha256[:2] / f"{doc.sha256}{Path(filename).suffix}"
    assert stored.read_bytes() == payload


def test_upload_unsupported_extension_415(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")})
    assert r.status_code == 415


def test_upload_bad_magic_415(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(
        f"/collections/{cid}/documents", files={"file": ("fake.pdf", io.BytesIO(b"not a pdf"), "application/pdf")}
    )
    assert r.status_code == 415
    assert "magic" in r.json()["detail"]


def test_upload_oversized_413(tmp_path):
    client, _ = make_client(tmp_path, max_bytes=16)
    cid = make_collection(client)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("big.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 413


def test_upload_empty_415(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")})
    assert r.status_code == 415


def test_duplicate_sha_in_collection_rejected_409(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    files = {"file": ("one.pdf", io.BytesIO(PDF), "application/pdf")}
    r1 = client.post(f"/collections/{cid}/documents", files=files)
    assert r1.status_code == 201
    first_id = r1.json()["document_id"]
    r2 = client.post(f"/collections/{cid}/documents", files={"file": ("two.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r2.status_code == 409
    assert r2.json()["detail"]["existing_document_id"] == first_id
    assert len(repo.documents) == 1


def test_same_bytes_different_collection_allowed(tmp_path):
    client, _ = make_client(tmp_path)
    c1 = make_collection(client, "a")
    c2 = make_collection(client, "b")
    f = {"file": ("x.pdf", io.BytesIO(PDF), "application/pdf")}
    assert client.post(f"/collections/{c1}/documents", files=f).status_code == 201
    assert client.post(f"/collections/{c2}/documents", files=f).status_code == 201


def test_upload_other_users_collection_404(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    repo.collections[cid] = Collection(id=cid, user_id=999, name="not-mine")
    r = client.post(f"/collections/{cid}/documents", files={"file": ("x.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 404


def test_filename_sanitized_no_traversal(tmp_path):
    client, repo = make_client(tmp_path)
    cid = make_collection(client)
    evil = "../../etc/passwd.pdf"
    r = client.post(f"/collections/{cid}/documents", files={"file": (evil, io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 201
    stored_name = repo.documents[r.json()["document_id"]].filename
    assert ".." not in stored_name and "/" not in stored_name and "\\" not in stored_name
    assert stored_name.endswith(".pdf")


def test_sanitize_filename_unit():
    assert sanitize_filename("../../x.pdf") == "x.pdf"
    assert sanitize_filename("a b#c.png") == "a_b_c.png"
    assert sanitize_filename("...pdf") != ""
    assert len(sanitize_filename("q" * 500 + ".pdf")) <= 128


def test_validate_upload_cap_unit():
    with pytest.raises(UploadRejected) as exc:
        validate_upload("a.pdf", io.BytesIO(PDF), max_bytes=4)
    assert exc.value.status == 413


def test_confidential_collection_blocked_from_hosted_ingest(tmp_path):
    client, _ = make_client(tmp_path)
    cid = make_collection(client, "secret", confidential=True)
    r = client.post(f"/collections/{cid}/documents", files={"file": ("s.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 201  # upload allowed; indexing is what is blocked
    with pytest.raises(PrivacyPolicyError):
        plan_ingestion(confidential=True)
    plan_ingestion(confidential=False)  # non-confidential passes the gate
