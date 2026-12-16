"""Data-model declarations for the P1-T01 tables.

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


__all__ = [
    "REQUIRED_COLUMNS",
    "DOCUMENT_STATES",
    "PAGE_PARSE_STATES",
    "User",
    "Collection",
    "Document",
    "Page",
    "Block",
]
