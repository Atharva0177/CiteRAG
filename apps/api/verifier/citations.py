"""P4-T06: citation resolution — surviving claims to page + block bboxes.

FR-VER-5: for each surviving claim, search **only the blocks inside its cited
chunk** for the block that best matches the normalized quote and return its
page and bbox. If no single block matches uniquely, return **all blocks of
the chunk** rather than guessing a region. Multi-page table/continuation
mappings are preserved: every resolved block carries its own page, and the
resolution carries the chunk's page range and `continues_from` link.

Pure and offline: blocks reach this module injected (chunk provenance comes
from `chunk_blocks` rows joined with `blocks`/`pages`); quote scoring reuses
the frozen P4-T03 machinery (`normalize_text` + `partial_ratio`, threshold
from `config/verification.yaml`, 92 calibrated under D-P5-02 / P5-T04).

Deterministic: blocks are visited in (page_no, order_idx) order, results
follow claim order then citation order, and identical inputs produce
identical outputs. Blocks outside the cited chunk are structurally
invisible here — only chunk members are ever scored (FR-CHK-8 provenance).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from apps.api.verifier.quotes import load_verification_config, normalize_text, partial_ratio

__all__ = [
    "CITATION_MATCHES",
    "MATCH_SINGLE_BLOCK",
    "MATCH_ALL_CHUNK_BLOCKS",
    "MATCH_CHUNK_UNAVAILABLE",
    "ChunkBlock",
    "ChunkSource",
    "CitationClaim",
    "ResolvedBlock",
    "CitationResolution",
    "resolve_citations",
]

MATCH_SINGLE_BLOCK = "single_block"
MATCH_ALL_CHUNK_BLOCKS = "all_chunk_blocks"
MATCH_CHUNK_UNAVAILABLE = "chunk_unavailable"
CITATION_MATCHES = (MATCH_SINGLE_BLOCK, MATCH_ALL_CHUNK_BLOCKS, MATCH_CHUNK_UNAVAILABLE)


@dataclass(frozen=True)
class ChunkBlock:
    """One parse block as stored (one `chunk_blocks` member of a chunk)."""

    block_id: int
    page_no: int
    order_idx: int
    class_: str
    bbox_norm: Any = None
    bbox_px: Any = None
    bbox_pdf: Any = None
    text: str = ""
    html: str | None = None


@dataclass(frozen=True)
class ChunkSource:
    """One cited chunk with its ordered block provenance (FR-CHK-8)."""

    chunk_id: str
    document_id: int
    page_start: int | None = None
    page_end: int | None = None
    continues_from: str | None = None
    html: str | None = None
    blocks: tuple[ChunkBlock, ...] = ()


@dataclass(frozen=True)
class CitationClaim:
    """A surviving claim entering resolution (P4-T05 display sentence)."""

    claim_index: int
    quote: str
    chunk_ids: tuple[str, ...] = ()
    verdict: str = "supported"


@dataclass(frozen=True)
class ResolvedBlock:
    """A block with everything the PDF viewer needs to highlight it."""

    block_id: int
    page_no: int
    order_idx: int
    class_: str
    bbox_pdf: Any = None
    bbox_px: Any = None
    html: str | None = None
    # P6-T07/UC2: table blocks in the gold corpus carry html=NULL; the side
    # panel's honest text fallback needs the stored block text on the wire.
    text: str = ""


@dataclass(frozen=True)
class CitationResolution:
    """Outcome for one (claim, cited chunk) pair — independent per chunk.

    ``match`` is ``single_block`` (best block reached the threshold and is
    unique — ``page_number``/``blocks`` point at it), ``all_chunk_blocks``
    (no unique match — every block of the chunk, each with its own page), or
    ``chunk_unavailable`` (the cited chunk is absent from the provenance
    injected for this answer — reported honestly, never guessed).
    """

    claim_index: int
    verdict: str
    chunk_id: str
    document_id: int | None
    match: str
    page_number: int | None
    blocks: tuple[ResolvedBlock, ...]
    quote: str
    best_score: float | None
    reason: str | None
    page_start: int | None = None
    page_end: int | None = None
    continues_from: str | None = None


def _resolved(block: ChunkBlock) -> ResolvedBlock:
    return ResolvedBlock(
        block_id=block.block_id,
        page_no=block.page_no,
        order_idx=block.order_idx,
        class_=block.class_,
        bbox_pdf=block.bbox_pdf,
        bbox_px=block.bbox_px,
        html=block.html,
        text=block.text,
    )




def resolve_citations(
    claims: Sequence[CitationClaim],
    chunk_sources: Sequence[ChunkSource],
    *,
    threshold: float | None = None,
) -> tuple[CitationResolution, ...]:
    """Resolve every claim's citations; one resolution per cited chunk."""
    if threshold is None:
        threshold = load_verification_config()["partial_ratio_threshold"]
    sources: dict[str, ChunkSource] = {}
    for chunk in chunk_sources:
        sources[chunk.chunk_id] = chunk  # last wins; chunk ids are unique per document
    results: list[CitationResolution] = []
    for claim in claims:
        for chunk_id in claim.chunk_ids:
            results.append(_resolve_one(claim, chunk_id, sources.get(chunk_id), threshold=threshold))
    return tuple(results)


def _resolve_one(
    claim: CitationClaim,
    chunk_id: str,
    chunk: ChunkSource | None,
    *,
    threshold: float,
) -> CitationResolution:
    base = {
        "claim_index": claim.claim_index,
        "verdict": claim.verdict,
        "chunk_id": chunk_id,
        "quote": claim.quote,
    }
    if chunk is None:
        return CitationResolution(
            **base,
            document_id=None,
            match=MATCH_CHUNK_UNAVAILABLE,
            page_number=None,
            blocks=(),
            best_score=None,
            reason=f"chunk {chunk_id!r} not found in the document provenance for this answer",
        )
    provenance = {
        "document_id": chunk.document_id,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "continues_from": chunk.continues_from,
    }
    ordered = sorted(chunk.blocks, key=lambda b: (b.page_no, b.order_idx))
    if not ordered:
        return CitationResolution(
            **base,
            match=MATCH_ALL_CHUNK_BLOCKS,
            page_number=None,
            blocks=(),
            best_score=None,
            reason="cited chunk carries no block provenance; nothing to highlight",
            **provenance,
        )
    if not claim.quote or not claim.quote.strip():
        return CitationResolution(
            **base,
            match=MATCH_ALL_CHUNK_BLOCKS,
            page_number=None,
            blocks=tuple(_resolved(b) for b in ordered),
            best_score=None,
            reason="empty quote; falling back to all chunk blocks rather than guessing",
            **provenance,
        )
    norm_quote = normalize_text(claim.quote)
    scores = [
        (b, partial_ratio(norm_quote, normalize_text(b.text)) * 100.0 if b.text.strip() else 0.0)
        for b in ordered
    ]
    best = max(score for _, score in scores)
    top = [b for b, score in scores if score == best]
    if best >= threshold and len(top) == 1:
        return CitationResolution(
            **base,
            match=MATCH_SINGLE_BLOCK,
            page_number=top[0].page_no,
            blocks=(_resolved(top[0]),),
            best_score=best,
            reason=None,
            **provenance,
        )
    if len(top) > 1:
        reason = (
            f"{len(top)} blocks tie at the top score {best:.1f}; "
            "no unique region, returning all chunk blocks"
        )
    else:
        reason = f"best block score {best:.1f} below threshold {threshold:g}"
    return CitationResolution(
        **base,
        match=MATCH_ALL_CHUNK_BLOCKS,
        page_number=None,
        blocks=tuple(_resolved(b) for b in ordered),
        best_score=best,
        reason=reason,
        **provenance,
    )