"""FastAPI application factory (P1-T02 collections + upload; P3-T01 conversations;
P4-T07 SSE chat).

Production wiring uses PsycopgRepository(DATABASE_URL); tests inject a fake
repository and a tmp storage root. No hosted calls exist on these routes.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.config import Settings, load_settings
from apps.api.db.repository import PsycopgRepository, Repository
from apps.api.repositories.vector_store import VectorStore
from apps.api.routers import chat, collections, conversations, documents
from apps.api.services.chat_orchestrator import ChatServices

DEFAULT_STORAGE_ROOT = Path("storage")


def create_app(
    settings: Settings,
    repo: Repository,
    *,
    storage_root: Path = DEFAULT_STORAGE_ROOT,
    chat_services: ChatServices | None = None,
    vector_store: VectorStore | None = None,
) -> FastAPI:
    app = FastAPI(title="citerag", version="0.1.0")
    app.state.repo = repo
    # P6-T07: the local web app calls this API cross-origin from the browser
    # (web on :3100 → API on :8000). Explicit allowlist only — Origins outside
    # settings.cors_allowed_origins get no CORS headers and are blocked by the
    # browser. No credentials are sent by the web client (dev identity).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(collections.create_router(settings, repo))
    app.include_router(conversations.create_router(settings, repo))
    app.include_router(
        documents.create_router(settings, repo, storage_root=storage_root, vector_store=vector_store)
    )
    app.include_router(chat.create_router(settings, repo, services=chat_services))
    return app


def create_app_from_env() -> FastAPI:
    settings = load_settings()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is required outside tests (dev identity is not auth)")
    from apps.api.repositories.vector_store import QdrantStore

    qdrant_url = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
    return create_app(settings, PsycopgRepository(dsn), vector_store=QdrantStore(qdrant_url))
