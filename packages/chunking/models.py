"""Chunking data models (P2-T01).

ParsedBlock mirrors the persisted blocks rows (apps/api/db/models.Block) plus
page_no for provenance. Chunk carries ordered source-block provenance so every
chunk can be drawn on the PDF (D-F05).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ParsedBlock:
    """One persisted parse block with provenance."""

    block_id: int
    page_id: int
    page_no: int
    order_idx: int
    class_: str
    text: str
    html: str | None
    bbox_norm: Any
    bbox_px: Any
    bbox_pdf: Any


@dataclass(frozen=True)
class Chunk:
    """One indexable text chunk with full source provenance."""

    chunk_id: str
    text: str
    block_ids: list[int]
    page_nos: list[int]
    token_count: int
    oversized: bool = False
    source_blocks: list[ParsedBlock] = field(default_factory=list)
    # P2-T03 (D-F05): section path is prepended to embed_text only;
    # displayed text/raw blocks/quotes are never modified. None until
    # sections.apply_section_paths runs.
    embed_text: str | None = None


@dataclass(frozen=True)
class ChunkingResult:
    """Deterministic chunking output: text chunks, exclusions, deferred structures."""

    chunks: list[Chunk]
    excluded: list[ParsedBlock]
    structured: list[ParsedBlock]


@dataclass(frozen=True)
class ChunkingConfig:
    """Chunking parameters (D-F05: 400–800 tokens, ~12% overlap)."""

    min_tokens: int = 400
    max_tokens: int = 800
    overlap_ratio: float = 0.12
    config_path: Path | None = None
    # P2-T04 (D-F05): injected token counter (real tokenizer or documented
    # proxy). None keeps the versioned whitespace proxy default unchanged.
    counter: Any | None = None