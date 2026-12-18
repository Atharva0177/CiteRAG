"""P2-T01: class-aware block text chunker.

Consumes ordered parsed blocks (not raw text) and applies the observed P1
class mapping deterministically (config/parser_classes.yaml, D-P1-01):

- ``excluded_from_index`` classes (Section-header, Page-header, Page-footer)
  are kept out of chunks but returned with provenance (retained in blocks).
- ``indexable`` text classes (Text, Title) are packed into chunks of at most
  ``max_tokens`` (default 800; D-F05 target 400–800), splitting only on block
  boundaries — never inside a block.
- A block that alone exceeds ``max_tokens`` is emitted whole with
  ``oversized=True`` and routed to P2-T04 safe splitting; the chunker never
  cuts it.
- Consecutive chunks carry forward trailing blocks for about 12% overlap
  (block-granular; measured in tests).
- Table/Chart blocks are deferred to P2-T02 (returned in ``structured``).

Token counting uses an injected counter (``ChunkingConfig.counter``): the
pinned embedding tokenizer when its assets validate, else the documented
versioned whitespace proxy ``whitespace-proxy-v1`` (P2-T04). Chunking is
deterministic: same input and config produce identical output. Zero hosted calls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from packages.chunking.models import Chunk, ChunkingConfig, ChunkingResult, ParsedBlock
from packages.chunking.tokenizer import WhitespaceProxyCounter

# Observed P1-T07 + P3-T08 mapping fallback (mirrors config/parser_classes.yaml;
# tests/test_chunker.py::test_default_class_sets_mirror_parser_classes_yaml is
# the drift guard). List-item/Caption added 2026-12-18 (D-P1-01 addendum):
# primary-content classes observed in the gold-corpus parse.
DEFAULT_EXCLUDED_CLASSES = frozenset({"Section-header", "Page-header", "Page-footer"})
DEFAULT_STRUCTURED_CLASSES = frozenset({"Table", "Chart"})
DEFAULT_INDEXABLE_CLASSES = frozenset({"Text", "Title", "List-item", "Caption"})


def _resolve_counter(config: ChunkingConfig) -> Any:
    """Injected counter when present; otherwise the versioned whitespace proxy."""
    if config.counter is not None:
        return config.counter
    return WhitespaceProxyCounter()


def _token_count(text: str, counter: Any) -> int:
    """Token count via the injected counter (P2-T04: real tokenizer or proxy)."""
    return counter.raw_count(text)


def _load_class_mapping(config_path: Path | None) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Load (excluded, structured, indexable) class sets from parser_classes.yaml."""
    if config_path is None:
        return DEFAULT_EXCLUDED_CLASSES, DEFAULT_STRUCTURED_CLASSES, DEFAULT_INDEXABLE_CLASSES

    data: dict[str, Any] = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    observed = data.get("observed_classes", {})
    excluded: set[str] = set()
    indexable: set[str] = set()
    for class_name, spec in observed.items():
        behavior = (spec or {}).get("chunk_behavior")
        if behavior == "excluded_from_index":
            excluded.add(class_name)
        elif behavior == "indexable":
            indexable.add(class_name)
    # Table/Chart are indexable overall but their chunk handling is P2-T02 scope.
    structured = {c for c in indexable if c in DEFAULT_STRUCTURED_CLASSES}
    indexable -= structured
    if not excluded:
        excluded = set(DEFAULT_EXCLUDED_CLASSES)
    return frozenset(excluded), frozenset(structured), frozenset(indexable)


def _carry_blocks(
    chunk_block_ids: list[int],
    blocks_by_id: dict[int, ParsedBlock],
    ratio: float,
    counter: Any,
) -> list[int]:
    """Trailing block ids of a closed chunk worth carrying into the next chunk.

    Carries trailing blocks while their cumulative tokens stay within
    ``ratio`` of the chunk total; if none qualify (small ratio, large blocks),
    carries the single last block when the chunk has at least two blocks.
    """
    if len(chunk_block_ids) < 2:
        return []
    total = sum(_token_count(blocks_by_id[bid].text, counter) for bid in chunk_block_ids)
    budget = ratio * total
    carry: list[int] = []
    cumulative = 0
    for bid in reversed(chunk_block_ids):
        tokens = _token_count(blocks_by_id[bid].text, counter)
        if cumulative + tokens > budget:
            break
        carry.append(bid)
        cumulative += tokens
    if not carry:
        carry = [chunk_block_ids[-1]]
    carry.reverse()
    return carry


def chunk_blocks(blocks: list[ParsedBlock], config: ChunkingConfig) -> ChunkingResult:
    """Chunk ordered parsed blocks deterministically (D-F05 text-chunk rules)."""
    excluded_classes, structured_classes, indexable_classes = _load_class_mapping(config.config_path)
    counter = _resolve_counter(config)

    excluded: list[ParsedBlock] = []
    structured: list[ParsedBlock] = []
    stream: list[ParsedBlock] = []
    for block in blocks:
        if block.class_ in excluded_classes:
            excluded.append(block)
        elif block.class_ in structured_classes:
            structured.append(block)
        elif block.class_ in indexable_classes:
            stream.append(block)
        else:
            # Unknown class: conservative retained-only handling (D-P1-01 fallback).
            # Not indexable as text; kept out of chunks, recorded as excluded-style
            # provenance so nothing is silently discarded.
            excluded.append(block)

    blocks_by_id = {b.block_id: b for b in blocks}
    chunks: list[Chunk] = []
    pending_carry: list[int] = []
    current: list[ParsedBlock] = []
    current_tokens = 0

    def close_chunk() -> None:
        nonlocal current, current_tokens, pending_carry
        if not current:
            return
        chunk_id = f"chunk-{len(chunks):04d}"
        text = "\n\n".join(b.text for b in current)
        chunks.append(
            Chunk(
                chunk_id=chunk_id,
                text=text,
                block_ids=[b.block_id for b in current],
                page_nos=[b.page_no for b in current],
                token_count=current_tokens,
                oversized=False,
                source_blocks=list(current),
            )
        )
        pending_carry = _carry_blocks(
            [b.block_id for b in current], blocks_by_id, config.overlap_ratio, counter
        )
        current = []
        current_tokens = 0

    for block in stream:
        tokens = _token_count(block.text, counter)
        if tokens > config.max_tokens:
            # Oversized: never cut inside a block. Close any open chunk, emit
            # whole, flag for P2-T04 safe splitting.
            close_chunk()
            chunks.append(
                Chunk(
                    chunk_id=f"chunk-{len(chunks):04d}",
                    text=block.text,
                    block_ids=[block.block_id],
                    page_nos=[block.page_no],
                    token_count=tokens,
                    oversized=True,
                    source_blocks=[block],
                )
            )
            pending_carry = []
            continue

        # Prepend carried overlap blocks when starting a fresh chunk.
        if not current and pending_carry:
            for carry_id in pending_carry:
                carry_block = blocks_by_id[carry_id]
                current.append(carry_block)
                current_tokens += _token_count(carry_block.text, counter)
            pending_carry = []

        if current and current_tokens + tokens > config.max_tokens:
            close_chunk()
            if not current and pending_carry:
                for carry_id in pending_carry:
                    carry_block = blocks_by_id[carry_id]
                    current.append(carry_block)
                    current_tokens += _token_count(carry_block.text, counter)
                pending_carry = []

        current.append(block)
        current_tokens += tokens

    close_chunk()

    return ChunkingResult(chunks=chunks, excluded=excluded, structured=structured)