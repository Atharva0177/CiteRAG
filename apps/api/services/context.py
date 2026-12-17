"""Labeled C1–C8 context assembly under a configurable token budget (P3-T04).

FR-RET-6: the final ranked chunks are labeled ``C1..C8`` and those labels stay
consistent across prompt, trace, citations, and the persisted answer. The
labels are model-facing only — database identities (``document_id``,
``chunk_id``, ``row_id``) travel alongside them and are never conflated.

FR-CHK-7: neighbor chunks join ONLY through explicit ``continues_from`` links
(chunks.continues_from → chunks.id). Adjacency is never inferred from page
numbers or chunk IDs. Chains are capped at one hop (the predecessor's own
predecessor is not followed), so continuation cycles cannot hang or duplicate.

Budget policy (D-F05/D-F06): whole-chunk inclusion only — text is never
truncated and table rows are never cut. A chunk is included when
``used + token_count <= budget``; otherwise it is excluded WITH a reason.
Every ranked chunk is therefore either included or listed in the trace as
excluded (``missing_source`` or ``budget_exceeded``) — nothing drops silently.
Budget arithmetic uses the stored per-chunk ``token_count``, so it is
language-agnostic (Hindi/Marathi token counts are not character counts).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from apps.api.services.retrieval.rerank import RerankedCandidate

__all__ = ["SourceChunk", "ContextChunk", "AssembledContext", "assemble_context"]


@dataclass(frozen=True)
class SourceChunk:
    """One source chunk as the assembly layer sees it (DB row + stored facts)."""

    row_id: int
    document_id: int
    collection_id: int
    chunk_id: str
    text: str
    token_count: int
    continues_from_row_id: int | None
    page_start: int | None
    page_end: int | None
    section_path: str | None
    chunk_type: str | None


@dataclass(frozen=True)
class ContextChunk:
    """A chunk in the assembled context, verbatim, with model-facing metadata."""

    label: str | None  # C1..C8 for ranked primaries; None for linked neighbors
    chunk_id: str
    document_id: int
    collection_id: int
    text: str
    token_count: int
    is_neighbor: bool
    continues_from_chunk_id: str | None
    page_start: int | None
    page_end: int | None
    section_path: str | None
    chunk_type: str | None


@dataclass(frozen=True)
class AssembledContext:
    """The assembled context plus the facts the query trace persists."""

    chunks: list[ContextChunk]
    budget_tokens: int
    used_tokens: int
    trace: dict = field(default_factory=dict)


def _to_context_chunk(src: SourceChunk, *, label: str | None, is_neighbor: bool,
                      continues_from_chunk_id: str | None) -> ContextChunk:
    return ContextChunk(
        label=label,
        chunk_id=src.chunk_id,
        document_id=src.document_id,
        collection_id=src.collection_id,
        text=src.text,
        token_count=src.token_count,
        is_neighbor=is_neighbor,
        continues_from_chunk_id=continues_from_chunk_id,
        page_start=src.page_start,
        page_end=src.page_end,
        section_path=src.section_path,
        chunk_type=src.chunk_type,
    )


def _predecessor_chunk_id(src: SourceChunk, by_row_id: Mapping[int, SourceChunk]) -> str | None:
    """Resolve the chunk this chunk continues from, or None if there is no link."""
    if src.continues_from_row_id is None:
        return None
    pred = by_row_id.get(src.continues_from_row_id)
    return pred.chunk_id if pred is not None else None


def assemble_context(
    ranked: Sequence[RerankedCandidate],
    *,
    sources: Mapping[tuple[int, str], SourceChunk],
    by_row_id: Mapping[int, SourceChunk],
    budget: int | None = None,
) -> AssembledContext:
    """Assemble the labeled context from the final ranked candidates.

    ``sources`` maps ``(document_id, chunk_id)`` to source chunks (chunk IDs
    are unique only within a document). ``by_row_id`` indexes every chunk row
    for ``continues_from`` resolution. ``budget`` is the token budget; ``None``
    reads the frozen ``context_token_budget`` from config.
    """
    if budget is None:
        from apps.api.model_config import load_retrieval

        budget = load_retrieval().context_token_budget

    chunks: list[ContextChunk] = []
    included_row_ids: set[int] = set()
    labels: dict[str, str] = {}
    excluded: list[dict] = []
    neighbors_added: list[dict] = []
    missing_neighbor_links: list[dict] = []
    duplicate_neighbors_skipped = 0
    used = 0
    next_label = 1
    seen_ranked: set[tuple[int, str]] = set()

    for cand in ranked:
        key = (cand.document_id, cand.chunk_id)
        if key in seen_ranked:
            continue  # repeated ranked entry: already decided, never decided twice
        seen_ranked.add(key)

        src = sources.get(key)
        if src is None:
            excluded.append({
                "chunk_id": cand.chunk_id,
                "document_id": cand.document_id,
                "reason": "missing_source",
                "kind": "primary",
            })
            continue
        if used + src.token_count > budget:
            excluded.append({
                "chunk_id": cand.chunk_id,
                "document_id": cand.document_id,
                "reason": "budget_exceeded",
                "kind": "primary",
            })
            continue

        label = f"C{next_label}"
        next_label += 1
        labels[label] = src.chunk_id
        included_row_ids.add(src.row_id)
        used += src.token_count
        chunks.append(_to_context_chunk(
            src, label=label, is_neighbor=False,
            continues_from_chunk_id=_predecessor_chunk_id(src, by_row_id),
        ))

        # One-hop predecessor neighbor — explicit link only, never inferred.
        pred_row = src.continues_from_row_id
        if pred_row is None:
            continue
        pred = by_row_id.get(pred_row)
        if pred is None:
            missing_neighbor_links.append({"row_id": pred_row, "for_chunk_id": src.chunk_id})
            continue
        if pred.row_id in included_row_ids:
            duplicate_neighbors_skipped += 1
            continue
        if used + pred.token_count > budget:
            excluded.append({
                "chunk_id": pred.chunk_id,
                "document_id": pred.document_id,
                "reason": "budget_exceeded",
                "kind": "neighbor",
            })
            continue
        included_row_ids.add(pred.row_id)
        used += pred.token_count
        neighbors_added.append({"chunk_id": pred.chunk_id, "for_chunk_id": src.chunk_id})
        chunks.append(_to_context_chunk(
            pred, label=None, is_neighbor=True,
            continues_from_chunk_id=_predecessor_chunk_id(pred, by_row_id),
        ))

    trace = {
        "labels": labels,
        "excluded": excluded,
        "neighbors_added": neighbors_added,
        "duplicate_neighbors_skipped": duplicate_neighbors_skipped,
        "missing_neighbor_links": missing_neighbor_links,
    }
    return AssembledContext(chunks=chunks, budget_tokens=budget, used_tokens=used, trace=trace)