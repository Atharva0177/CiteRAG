"""P4-T07: ``POST /chat`` — the SSE chat route (PRD §7.7 FR-UI-2, line 191).

Body: ``collection_id``, ``conversation_id``, ``question``, optional
``doc_ids``. Ownership and scope are validated BEFORE any streaming (404,
never 403 — the same convention as every other route); the response is a
``text/event-stream`` of status events and exactly one terminal event.

Confidential-collection refusal, abstention, and pipeline honesty all live
in ``services.chat_orchestrator.stream_chat``; this route only guards scope
and renders frames. With no ``chat_services`` injected the stream emits one
honest ``failure`` event — it never pretends to answer.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.identity import get_development_identity
from apps.api.schemas.events import SSE_MEDIA_TYPE, ChatRequest, sse_format
from apps.api.services.chat_orchestrator import ChatServices, stream_chat

_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _dev_user(repo: Repository, settings: Settings) -> int:
    identity = get_development_identity(settings)  # raises outside development/test
    return repo.dev_user_id(email=f"{identity.user_id}@dev.local")


def create_router(
    settings: Settings, repo: Repository, services: ChatServices | None = None
) -> APIRouter:
    router = APIRouter(tags=["chat"])

    @router.post("/chat")
    def chat(body: ChatRequest) -> StreamingResponse:
        user_id = _dev_user(repo, settings)
        collection = repo.get_collection(collection_id=body.collection_id, user_id=user_id)
        if collection is None:
            raise HTTPException(
                status_code=404, detail=f"collection {body.collection_id} not found"
            )
        conversation = repo.get_conversation(
            conversation_id=body.conversation_id, user_id=user_id
        )
        if conversation is None or conversation.collection_id != body.collection_id:
            raise HTTPException(
                status_code=404,
                detail=f"conversation {body.conversation_id} not found",
            )
        for doc_id in body.doc_ids or []:
            document = repo.get_document(document_id=doc_id, user_id=user_id)
            if document is None or document.collection_id != body.collection_id:
                raise HTTPException(
                    status_code=404, detail=f"document {doc_id} not found"
                )

        trace_id = uuid.uuid4().hex

        def frames() -> Iterator[str]:
            if services is None:
                yield sse_format("failure", {
                    "trace_id": trace_id,
                    "error": "chat_services_not_configured",
                    "message_id": None,
                })
                return
            for event in stream_chat(
                settings=settings,
                repo=repo,
                services=services,
                body=body,
                collection=collection,
                trace_id=trace_id,
            ):
                yield sse_format(event["event"], event["data"])

        return StreamingResponse(
            frames(), media_type=SSE_MEDIA_TYPE, headers=dict(_SSE_HEADERS)
        )

    return router


__all__ = ["create_router"]