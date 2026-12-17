"""Reciprocal Rank Fusion of the dense and lexical top-40 lists (P3-T03, FR-RET-3).

D-F06 fixes the fusion constant at k=60: a chunk's fused score is the sum of
1/(k + rank) over every list it appears in, so shared chunks earn both terms
and incomparable raw dense/lexical scores are never mixed. The merged list is
capped at the frozen ``candidates_top_k`` (30) that feeds the rerank stage,
and ties break deterministically by (document_id, chunk_id).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from apps.api.services.retrieval import RetrievalCandidate

# D-F06: Reciprocal Rank Fusion constant.
RRF_K = 60
# Frozen product semantics (config/retrieval.yaml, P0-T08): 30 merged candidates
# feed the rerank stage, which keeps 8. Verified against the frozen config in
# tests/test_rrf.py::test_rrf_constant_and_frozen_config_agreement.
RRF_CANDIDATES_TOP_K = 30


@dataclass(frozen=True)
class FusedCandidate:
    """One chunk after fusion, carrying every stage's rank/score and provenance."""

    chunk_id: str
    document_id: int
    collection_id: int
    dense_rank: int | None
    dense_score: float | None
    lexical_rank: int | None
    lexical_score: float | None
    rrf_rank: int
    rrf_score: float
    page_start: int | None
    page_end: int | None
    section_path: str | None
    chunk_type: str | None


def rrf_fuse(
    dense: Sequence[RetrievalCandidate],
    lexical: Sequence[RetrievalCandidate],
    *,
    k: int = RRF_K,
    limit: int = RRF_CANDIDATES_TOP_K,
) -> list[FusedCandidate]:
    """Merge dense/lexical ranked lists with RRF; deterministic and capped.

    The merge key is ``(document_id, chunk_id)`` because chunk IDs are unique
    only within a document (migration 0004). Provenance comes from the first
    candidate seen for a chunk (dense lists are processed first).
    """
    provenance: dict[tuple[int, str], RetrievalCandidate] = {}
    stage: dict[tuple[int, str], tuple[int | None, float | None, int | None, float | None]] = {}
    scores: dict[tuple[int, str], float] = {}

    def add(cand: RetrievalCandidate, dense_side: bool) -> None:
        key = (cand.document_id, cand.chunk_id)
        rank = cand.dense_rank if dense_side else cand.lexical_rank
        if rank is None:
            return
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
        provenance.setdefault(key, cand)
        dense_rank, dense_score, lexical_rank, lexical_score = stage.get(key, (None, None, None, None))
        if dense_side:
            stage[key] = (rank, cand.dense_score, lexical_rank, lexical_score)
        else:
            stage[key] = (dense_rank, dense_score, rank, cand.lexical_score)

    for cand in dense:
        add(cand, True)
    for cand in lexical:
        add(cand, False)

    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    result: list[FusedCandidate] = []
    for rank, (key, score) in enumerate(ordered[:limit], start=1):
        source = provenance[key]
        dense_rank, dense_score, lexical_rank, lexical_score = stage[key]
        result.append(
            FusedCandidate(
                chunk_id=source.chunk_id,
                document_id=source.document_id,
                collection_id=source.collection_id,
                dense_rank=dense_rank,
                dense_score=dense_score,
                lexical_rank=lexical_rank,
                lexical_score=lexical_score,
                rrf_rank=rank,
                rrf_score=score,
                page_start=source.page_start,
                page_end=source.page_end,
                section_path=source.section_path,
                chunk_type=source.chunk_type,
            )
        )
    return result


__all__ = ["RRF_CANDIDATES_TOP_K", "RRF_K", "FusedCandidate", "rrf_fuse"]