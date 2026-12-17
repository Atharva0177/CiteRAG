"""P3-T02 scoped retrieval contracts (PRD §7.4 FR-RET-2, D-F06).

Shared vocabulary for the dense and lexical retrievers: the frozen top-40
caps, the normalized candidate/result contract, and the retrieval error.
Raw dense (cosine) and lexical (ts_rank) scores are kept in separate
fields — they are never mixed into one comparable value; ranking across
sources happens later via RRF (P3-T03).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# D-F06: dense search top 40 and lexical search top 40.
DENSE_TOP_K = 40
LEXICAL_TOP_K = 40


class RetrievalError(RuntimeError):
    """Retrieval could not complete safely (empty query, embed failure, ...)."""


@dataclass(frozen=True)
class RetrievalCandidate:
    """One normalized retrieval hit with complete provenance.

    ``dense_*`` and ``lexical_*`` stay disjoint per source: a candidate seen
    by only one retriever carries ``None`` for the other's rank and score.
    """

    chunk_id: str
    document_id: int
    collection_id: int
    dense_rank: int | None = None
    dense_score: float | None = None
    lexical_rank: int | None = None
    lexical_score: float | None = None
    page_start: int | None = None
    page_end: int | None = None
    section_path: str | None = None
    chunk_type: str | None = None


@dataclass(frozen=True)
class RetrievalResult:
    """Both scoped result lists for one standalone query, plus the trace."""

    query: str
    collection_id: int
    doc_ids: list[int]
    dense: list[RetrievalCandidate] = field(default_factory=list)
    lexical: list[RetrievalCandidate] = field(default_factory=list)
    trace: dict[str, Any] = field(default_factory=dict)


__all__ = [
    "DENSE_TOP_K",
    "LEXICAL_TOP_K",
    "RetrievalCandidate",
    "RetrievalError",
    "RetrievalResult",
]