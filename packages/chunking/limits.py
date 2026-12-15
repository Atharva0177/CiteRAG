"""P2-T04: measured embed-limit enforcement and oversized-block splitting.

Enforcement values come only from the versioned config (``config/chunking.yaml``,
frozen from the D-P0-04 resolution): the binding observed limit is 65,536
characters per input (HTTP 400 above it), the frozen safe maximum is 60,000,
and the batch ladder passed through 32. The exact token ceiling (>=10,241
observed) and ``truncate=END`` behavior are recorded unknowns and are never
used as enforcement values.

``split_oversized_block`` cuts one oversized block at safe boundaries
(paragraph → sentence → word) with inherited block/bbox provenance and
ordered pieces. Units that cannot be split safely (a single word above the
token maximum or the character cap) are reported as unavoidable failures —
never silently cut mid-word or emitted over the cap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from packages.chunking.models import ParsedBlock

_SENTENCE_BREAK = re.compile(r"(?<=[.!?।…])\s+")


@dataclass(frozen=True)
class ChunkLimits:
    """Versioned, explicit limits — every value traced to measured evidence."""

    schema_version: int
    safe_max_chars_per_input: int
    hard_char_cap_per_input: int
    batch_max_inputs: int
    chunk_max_tokens: int
    table_max_tokens: int
    tokenizer_repository: str
    tokenizer_revision: str


@dataclass(frozen=True)
class LimitCheck:
    chars: int
    tokens: int
    ok: bool
    violations: tuple[str, ...]


@dataclass(frozen=True)
class SplitPiece:
    """One safe-boundary piece of an oversized block, provenance inherited."""

    text: str
    order_idx: int
    block_id: int
    page_id: int
    page_no: int
    bbox_norm: Any
    bbox_px: Any
    bbox_pdf: Any


@dataclass(frozen=True)
class SplitFailure:
    block_id: int
    reason: str
    detail: str


@dataclass(frozen=True)
class SplitResult:
    pieces: list[SplitPiece]
    failures: list[SplitFailure]


def load_limits(config_path: Path | str) -> ChunkLimits:
    """Load and validate the versioned limits config; missing keys raise."""
    path = Path(config_path)
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    counting = data.get("counting") or {}
    limits = data.get("limits") or {}
    required_limits = (
        "safe_max_chars_per_input",
        "hard_char_cap_per_input",
        "batch_max_inputs",
        "chunk_max_tokens",
        "table_max_tokens",
    )
    required_counting = ("tokenizer_repository", "tokenizer_revision")
    missing = [key for key in required_limits if key not in limits]
    missing += [f"counting.{key}" for key in required_counting if key not in counting]
    if "schema_version" not in data:
        missing.append("schema_version")
    if missing:
        raise ValueError(f"chunking config missing required keys: {', '.join(missing)}")
    if limits["safe_max_chars_per_input"] > limits["hard_char_cap_per_input"]:
        raise ValueError("safe maximum must not exceed the observed hard cap")
    return ChunkLimits(
        schema_version=int(data["schema_version"]),
        safe_max_chars_per_input=int(limits["safe_max_chars_per_input"]),
        hard_char_cap_per_input=int(limits["hard_char_cap_per_input"]),
        batch_max_inputs=int(limits["batch_max_inputs"]),
        chunk_max_tokens=int(limits["chunk_max_tokens"]),
        table_max_tokens=int(limits["table_max_tokens"]),
        tokenizer_repository=str(counting["tokenizer_repository"]),
        tokenizer_revision=str(counting["tokenizer_revision"]),
    )


def check_embed_input(text: str, limits: ChunkLimits, counter: Any) -> LimitCheck:
    """Enforce the measured per-input character cap on an embedding input.

    ``text`` must be the actual embedding input (section path + markers
    included, as sent to the endpoint). Token counts are reported with the
    counter's method; no token ceiling is assumed because none was measured.
    """
    chars = len(text)
    tokens = counter.templated_count(text, input_type="passage")
    violations: list[str] = []
    if chars > limits.safe_max_chars_per_input:
        violations.append(
            f"input length {chars} chars exceeds safe max "
            f"{limits.safe_max_chars_per_input} (hard cap {limits.hard_char_cap_per_input})"
        )
    return LimitCheck(chars=chars, tokens=tokens, ok=not violations, violations=tuple(violations))


def check_batch(batch_size: int, limits: ChunkLimits) -> LimitCheck:
    """Enforce the endpoint batch constraint separately from per-input limits."""
    violations: list[str] = []
    if batch_size > limits.batch_max_inputs:
        violations.append(
            f"batch size {batch_size} exceeds observed batch max {limits.batch_max_inputs}"
        )
    return LimitCheck(
        chars=0, tokens=batch_size, ok=not violations, violations=tuple(violations)
    )


def _fits(text: str, max_tokens: int, safe_max_chars: int, counter: Any) -> bool:
    return counter.raw_count(text) <= max_tokens and len(text) <= safe_max_chars


def _segments(text: str) -> list[str]:
    """Split into paragraph, then sentence, segments (order preserved)."""
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    segments: list[str] = []
    for paragraph in paragraphs:
        if _SENTENCE_BREAK.search(paragraph):
            segments.extend(s for s in _SENTENCE_BREAK.split(paragraph) if s.strip())
        else:
            segments.append(paragraph.strip())
    return segments


def split_oversized_block(
    block: ParsedBlock,
    *,
    max_tokens: int,
    safe_max_chars: int,
    counter: Any,
) -> SplitResult:
    """Split one oversized block at safe boundaries, provenance inherited.

    All-or-nothing per block: if any unit cannot be placed within both the
    token maximum and the character cap at a safe boundary, the block yields
    no pieces and one actionable :class:`SplitFailure` (never a mid-word cut
    or an over-cap emission).
    """
    text = block.text
    if _fits(text, max_tokens, safe_max_chars, counter):
        return SplitResult(
            pieces=[_piece(block, text, 0)],
            failures=[],
        )

    # Collect unsplittable units first: any single word over either cap makes
    # safe emission impossible for this block.
    unbreakable: list[str] = []
    for word in text.split():
        if len(word) > safe_max_chars:
            unbreakable.append(word)
            break
        if counter.raw_count(word) > max_tokens:
            unbreakable.append(word)
            break

    if unbreakable:
        word = unbreakable[0]
        if len(word) > safe_max_chars:
            reason = "char cap"
            detail = (
                f"single {len(word)}-char word exceeds safe max "
                f"{safe_max_chars} chars; cannot split mid-word safely"
            )
        else:
            reason = "max_tokens"
            detail = (
                f"single word of {counter.raw_count(word)} tokens exceeds "
                f"max_tokens {max_tokens}; cannot split mid-word safely"
            )
        return SplitResult(pieces=[], failures=[SplitFailure(block.block_id, reason, detail)])

    pieces: list[SplitPiece] = []
    current_words: list[str] = []
    current_tokens = 0
    current_chars = 0

    def flush() -> None:
        nonlocal current_words, current_tokens, current_chars
        if current_words:
            pieces.append(_piece(block, " ".join(current_words), len(pieces)))
            current_words = []
            current_tokens = 0
            current_chars = 0

    for segment in _segments(text):
        for word in segment.split():
            word_tokens = counter.raw_count(word)
            separator = 1 if current_words else 0
            if current_words and (
                current_tokens + word_tokens > max_tokens
                or current_chars + separator + len(word) > safe_max_chars
            ):
                flush()
            current_words.append(word)
            current_tokens += word_tokens
            current_chars += (1 if current_words[:-1] else 0) + len(word)
    flush()
    return SplitResult(pieces=pieces, failures=[])


def _piece(block: ParsedBlock, text: str, order_idx: int) -> SplitPiece:
    return SplitPiece(
        text=text,
        order_idx=order_idx,
        block_id=block.block_id,
        page_id=block.page_id,
        page_no=block.page_no,
        bbox_norm=block.bbox_norm,
        bbox_px=block.bbox_px,
        bbox_pdf=block.bbox_pdf,
    )