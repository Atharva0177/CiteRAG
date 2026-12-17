"""Data-model declarations for the P1-T01/P2-T06/P3-T01 tables.

Column specs here are the single source of truth that `tests/test_migrations.py`
cross-checks against the SQL DDL in `apps/api/migrations/`. PRD §8 lists key
columns; additive implementation fields required by TASKS.md P1-T01 (collection
confidential flag, document state/page counts, per-page parse state/timing,
job checkpoints, trace IDs) are marked `additive`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DOCUMENT_STATES = ("queued", "rendering", "parsing", "chunking", "embedding", "indexed", "failed")
PAGE_PARSE_STATES = ("queued", "rendering", "parsing", "done", "failed")

# table -> ordered (column, additive?) pairs; PRD §8 key columns plus P1-T01 additive fields.
REQUIRED_COLUMNS: dict[str, list[tuple[str, bool]]] = {
    "users": [("id", False), ("email", False), ("password_hash", False), ("created_at", False)],
    "collections": [
        ("id", False),
        ("user_id", False),
        ("name", False),
        ("confidential", True),
        ("created_at", True),
    ],
    "documents": [
        ("id", False),
        ("collection_id", False),
        ("filename", False),
        ("sha256", False),
        ("page_count", False),
        ("lang_hint", False),
        ("status", False),
        ("created_at", False),
        ("pages_done", True),
        ("job_id", True),
        ("trace_id", True),
        ("error", True),
        ("updated_at", True),
    ],
    "pages": [
        ("id", False),
        ("document_id", False),
        ("page_no", False),
        ("render_dpi", False),
        ("render_w", False),
        ("render_h", False),
        ("scale_to_pdf", False),
        ("parse_status", False),
        ("raw_output", False),
        ("parse_ms", False),
        ("retry_count", True),
        ("artifact_path", True),
        ("error", True),
    ],
    "blocks": [
        ("id", False),
        ("page_id", False),
        ("order_idx", False),
        ("class", False),
        ("bbox_norm", False),
        ("bbox_px", False),
        ("bbox_pdf", False),
        ("text", False),
        ("html", False),
    ],
    # P2-T06 (D-F09): chunk provenance + cached embeddings (migration 0004).
    "chunks": [
        ("id", False),
        ("document_id", False),
        ("chunk_type", False),
        ("text", False),
        ("embed_text", False),
        ("token_count", False),
        ("section_path", False),
        ("page_start", False),
        ("page_end", False),
        ("continues_from", False),
        ("tsv", False),
        ("chunk_id", True),
        ("html", True),
        ("embed_sha256", True),
        ("embed_model", True),
        ("vector_dim", True),
        ("vector_ref", True),
        ("embed_status", True),
        ("embed_error", True),
        ("created_at", True),
    ],
    "chunk_blocks": [
        ("chunk_id", False),
        ("block_id", False),
        ("order_idx", False),
    ],
    "embed_cache": [
        ("text_sha256", False),
        ("model", False),
        ("vector_dim", False),
        ("vector_ref", False),
        ("vector", True),
        ("created_at", True),
    ],
    # P3-T01 (D-F09): conversation persistence (migration 0006). Exactly the
    # PRD §8 key columns: collection ownership, original question (content),
    # rewritten query, answer/verifier/trace JSON, timestamps.
    "conversations": [
        ("id", False),
        ("collection_id", False),
        ("created_at", False),
    ],
    "messages": [
        ("id", False),
        ("conversation_id", False),
        ("role", False),
        ("content", False),
        ("rewritten_query", False),
        ("answer_json", False),
        ("verifier_json", False),
        ("trace_json", False),
        ("created_at", False),
    ],
}


@dataclass(frozen=True)
class User:
    id: int
    email: str
    password_hash: str
    created_at: Any


@dataclass(frozen=True)
class Collection:
    id: int
    user_id: int
    name: str
    confidential: bool = False
    created_at: Any = None


@dataclass(frozen=True)
class Document:
    id: int
    collection_id: int
    filename: str
    sha256: str
    status: str = "queued"
    page_count: int = 0
    pages_done: int = 0
    lang_hint: str | None = None
    job_id: str | None = None
    trace_id: str | None = None
    error: str | None = None
    created_at: Any = None
    updated_at: Any = None


@dataclass(frozen=True)
class Page:
    id: int
    document_id: int
    page_no: int
    parse_status: str = "queued"
    retry_count: int = 0
    render_dpi: int | None = None
    render_w: int | None = None
    render_h: int | None = None
    scale_to_pdf: float | None = None
    raw_output: str | None = None
    parse_ms: int | None = None
    artifact_path: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class Block:
    id: int
    page_id: int
    order_idx: int
    class_: str
    bbox_norm: Any
    bbox_px: Any
    bbox_pdf: Any
    text: str
    html: str | None = None


@dataclass(frozen=True)
class StoredChunk:
    """One persisted chunk row (P2-T06) with embed/cache audit fields."""

    id: int
    document_id: int
    chunk_id: str
    chunk_type: str
    text: str
    embed_text: str
    token_count: int
    section_path: str | None
    page_start: int
    page_end: int
    continues_from: int | None
    html: str | None
    embed_sha256: str | None
    embed_model: str | None
    vector_dim: int | None
    vector_ref: str | None
    embed_status: str
    embed_error: str | None


@dataclass(frozen=True)
class Conversation:
    """One chat conversation, owned through its collection (P3-T01)."""

    id: int
    collection_id: int
    created_at: Any = None


@dataclass(frozen=True)
class Message:
    """One persisted conversation message.

    For ``role == "user"`` the ``content`` is the original question and
    ``rewritten_query`` the standalone query used for retrieval (D-F06).
    Assistant rows carry ``answer_json``/``verifier_json``/``trace_json``.
    """

    id: int
    conversation_id: int
    role: str
    content: str
    rewritten_query: str | None = None
    answer_json: Any = None
    verifier_json: Any = None
    trace_json: Any = None
    created_at: Any = None


@dataclass(frozen=True)
class EmbedCacheEntry:
    """One cached embedding: normalized-text hash AND model identity (D-F09)."""

    text_sha256: str
    model: str
    vector_dim: int
    vector_ref: str
    vector: list[float]


__all__ = [
    "REQUIRED_COLUMNS",
    "DOCUMENT_STATES",
    "PAGE_PARSE_STATES",
    "User",
    "Collection",
    "Document",
    "Page",
    "Block",
    "StoredChunk",
    "EmbedCacheEntry",
    "Conversation",
    "Message",
]
