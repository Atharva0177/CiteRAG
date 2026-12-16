"""P1-T06 response schemas for document status (PRD §7.1 FR-ING-7).

Page-level entries expose state, retry count, timing, and a sanitized error
message — never stack traces or secrets.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from apps.api.db.models import DOCUMENT_STATES


class PageStatusOut(BaseModel):
    page_no: int
    parse_status: str
    retry_count: int = 0
    parse_ms: int | None = None
    render_dpi: int | None = None
    render_w: int | None = None
    render_h: int | None = None
    error: str | None = None


class DocumentStatusOut(BaseModel):
    document_id: int
    filename: str
    sha256: str
    status: str = Field(description=f"one of {DOCUMENT_STATES}")
    page_count: int = 0
    pages_done: int = 0
    pages_failed: int = 0
    job_id: str | None = None
    trace_id: str | None = None
    error: str | None = None
    created_at: Any = None
    updated_at: Any = None
    pages: list[PageStatusOut] = Field(default_factory=list)
