"""POST /conversations + GET /conversations/{id}/messages (P3-T01, D-F09).

Dev-identity scoped like /collections: ownership is enforced by the
repository returning None for a conversation the user does not own, which
surfaces as 404 (never 403, so unowned ids stay indistinguishable from
missing ones). Messages carry the original question (``content``), the
standalone rewrite (``rewritten_query``, user rows only), and the answer /
verifier / trace JSON audit columns (PRD §8).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.identity import get_development_identity


class ConversationCreate(BaseModel):
    collection_id: int


class ConversationOut(BaseModel):
    id: int
    collection_id: int
    created_at: str | None = None


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    rewritten_query: str | None = None
    answer_json: object | None = None
    verifier_json: object | None = None
    trace_json: object | None = None
    created_at: str | None = None


def _iso(value: object) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()  # type: ignore[union-attr]
    return str(value)


def _dev_user(repo: Repository, settings: Settings) -> int:
    identity = get_development_identity(settings)  # raises outside development/test
    return repo.dev_user_id(email=f"{identity.user_id}@dev.local")


def create_router(settings: Settings, repo: Repository) -> APIRouter:
    router = APIRouter(prefix="/conversations", tags=["conversations"])

    @router.post("", status_code=201)
    def create_conversation(body: ConversationCreate) -> ConversationOut:
        user_id = _dev_user(repo, settings)
        conversation = repo.create_conversation(collection_id=body.collection_id, user_id=user_id)
        if conversation is None:
            raise HTTPException(
                status_code=404, detail=f"collection {body.collection_id} not found"
            )
        return ConversationOut(
            id=conversation.id,
            collection_id=conversation.collection_id,
            created_at=_iso(conversation.created_at),
        )

    @router.get("/{conversation_id}/messages")
    def list_messages(conversation_id: int) -> list[MessageOut]:
        user_id = _dev_user(repo, settings)
        conversation = repo.get_conversation(conversation_id=conversation_id, user_id=user_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail=f"conversation {conversation_id} not found")
        return [
            MessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                rewritten_query=m.rewritten_query,
                answer_json=m.answer_json,
                verifier_json=m.verifier_json,
                trace_json=m.trace_json,
                created_at=_iso(m.created_at),
            )
            for m in repo.list_messages(conversation_id=conversation_id)
        ]

    return router