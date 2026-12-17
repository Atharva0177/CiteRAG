"""P3-T01 offline API tests: conversation creation/loading with dev-identity boundaries.

Zero hosted calls and zero database: the router is exercised through
``create_app`` with an in-memory fake repository (same pattern as
tests/test_upload.py). Persistence itself is proven by the CITTERAG_PG_DSN
gated lifecycle test in tests/test_rewrite.py.
"""

from __future__ import annotations

import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.db.models import Conversation, Message
from apps.api.main import create_app

# Captured before conftest patches them: the ASGI in-process transport needs a
# working event-loop self-pipe on Windows. These routes make no outbound calls.
_REAL = (socket.create_connection, socket.socket.connect, socket.socket.connect_ex)


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


class FakeConversationRepo:
    """In-memory conversations/messages repository with ownership checks."""

    def __init__(self, *, owned_collection_ids: frozenset[int] = frozenset({1})) -> None:
        self.owned_collection_ids = owned_collection_ids
        self.conversations: dict[int, Conversation] = {}
        self.messages: dict[int, list[Message]] = {}
        self._next_conversation = 1
        self._next_message = 1

    def dev_user_id(self, *, email: str) -> int:
        return 1

    def create_conversation(self, *, collection_id: int, user_id: int) -> Conversation | None:
        if collection_id not in self.owned_collection_ids:
            return None
        conversation = Conversation(
            id=self._next_conversation,
            collection_id=collection_id,
            created_at=datetime(2026, 12, 16, 9, 0, 0, tzinfo=UTC),
        )
        self.conversations[conversation.id] = conversation
        self.messages[conversation.id] = []
        self._next_conversation += 1
        return conversation

    def get_conversation(self, *, conversation_id: int, user_id: int) -> Conversation | None:
        return self.conversations.get(conversation_id)

    def add_message(
        self,
        *,
        conversation_id: int,
        role: str,
        content: str,
        rewritten_query: str | None = None,
        answer_json: object = None,
        verifier_json: object = None,
        trace_json: object = None,
    ) -> Message:
        if role not in {"user", "assistant"}:
            raise ValueError(f"messages role CHECK violation: {role!r}")
        if conversation_id not in self.conversations:
            raise KeyError(f"no such conversation {conversation_id}")
        message = Message(
            id=self._next_message,
            conversation_id=conversation_id,
            role=role,
            content=content,
            rewritten_query=rewritten_query,
            answer_json=answer_json,
            verifier_json=verifier_json,
            trace_json=trace_json,
            created_at=datetime(2026, 12, 16, 9, 0, 1, tzinfo=UTC),
        )
        self.messages[conversation_id].append(message)
        self._next_message += 1
        return message

    def list_messages(self, *, conversation_id: int) -> list[Message]:
        return sorted(self.messages.get(conversation_id, []), key=lambda m: m.id)


@pytest.fixture()
def client() -> TestClient:
    settings = Settings(
        environment="test",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
    )
    repo = FakeConversationRepo()
    app = create_app(settings, repo, storage_root=Path("storage-test-unused"))
    return TestClient(app)


def seed_exchange(repo: FakeConversationRepo, conversation_id: int) -> None:
    repo.add_message(
        conversation_id=conversation_id,
        role="user",
        content="Why is it faster?",
        rewritten_query="Why does a GPU make matrix work faster?",
    )
    repo.add_message(
        conversation_id=conversation_id,
        role="assistant",
        content="Because a GPU parallelizes matrix work.",
        answer_json={"abstain": False, "summary": "GPUs parallelize."},
        verifier_json={"results": []},
        trace_json={"stages": []},
    )


def test_create_conversation_in_owned_collection(client):
    response = client.post("/conversations", json={"collection_id": 1})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["collection_id"] == 1
    assert body["id"] == 1
    assert "created_at" in body


def test_create_conversation_in_unowned_collection_404(client):
    response = client.post("/conversations", json={"collection_id": 999})
    assert response.status_code == 404


def test_list_messages_empty_conversation(client):
    conversation_id = client.post("/conversations", json={"collection_id": 1}).json()["id"]
    response = client.get(f"/conversations/{conversation_id}/messages")
    assert response.status_code == 200
    assert response.json() == []


def test_list_messages_returns_ordered_full_rows(client):
    conversation_id = client.post("/conversations", json={"collection_id": 1}).json()["id"]
    repo = client.app.state.repo
    seed_exchange(repo, conversation_id)
    response = client.get(f"/conversations/{conversation_id}/messages")
    assert response.status_code == 200
    rows = response.json()
    assert [r["role"] for r in rows] == ["user", "assistant"]
    assert rows[0]["content"] == "Why is it faster?"
    assert rows[0]["rewritten_query"] == "Why does a GPU make matrix work faster?"
    assert rows[1]["rewritten_query"] is None
    assert rows[1]["answer_json"] == {"abstain": False, "summary": "GPUs parallelize."}
    assert rows[1]["verifier_json"] == {"results": []}
    assert rows[1]["trace_json"] == {"stages": []}
    assert rows[0]["created_at"].startswith("2026-12-16T09:00:01")


def test_messages_of_unknown_conversation_404(client):
    assert client.get("/conversations/123/messages").status_code == 404


def test_production_environment_blocks_development_identity(client):
    # The router factory refuses dev identity outside development/test (D-F09).
    from apps.api.identity import AuthenticationRequiredError, get_development_identity

    production = Settings(
        environment="production",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
    )
    with pytest.raises(AuthenticationRequiredError):
        get_development_identity(production)