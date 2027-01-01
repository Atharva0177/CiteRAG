"""P4-T06 response schemas: page blocks + citation chips (PRD §8–9).

``GET /documents/{id}/pages/{n}/blocks`` returns the parse blocks of one
page with their bboxes (FR-CHK-8: every chunk maps back to blocks and bboxes,
so any region can be drawn on the PDF). ``CitationResolutionOut`` documents
the chip payload P4-T07 emits from ``verifier.citations.resolve_citations`` —
the UI reads resolution fields only, never audit records.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "CitationBlockOut",
    "PageBlocksOut",
    "ResolvedBlockOut",
    "CitationResolutionOut",
]


class CitationBlockOut(BaseModel):
    """One parse block as the viewer needs it (the JSON key is ``class``)."""

    model_config = ConfigDict(populate_by_name=True)

    block_id: int
    page_no: int
    order_idx: int
    class_: str = Field(alias="class")
    text: str | None = None
    html: str | None = None
    bbox_norm: Any = None
    bbox_px: Any = None
    bbox_pdf: Any = None


class PageBlocksOut(BaseModel):
    document_id: int
    page_no: int
    blocks: list[CitationBlockOut]


class ResolvedBlockOut(BaseModel):
    """A highlighted block inside a citation resolution."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    block_id: int
    page_no: int
    order_idx: int
    class_: str = Field(alias="class")
    bbox_pdf: Any = None
    bbox_px: Any = None
    html: str | None = None
    # P6-T07/UC2: honest text fallback source when html is NULL.
    text: str | None = None


class CitationResolutionOut(BaseModel):
    """One (claim, cited chunk) resolution — chip payload for FR-UI-4/6."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    claim_index: int
    verdict: str
    chunk_id: str
    document_id: int | None = None
    match: str
    page_number: int | None = None
    page_start: int | None = None
    page_end: int | None = None
    continues_from: str | None = None
    quote: str
    best_score: float | None = None
    reason: str | None = None
    blocks: list[ResolvedBlockOut] = []