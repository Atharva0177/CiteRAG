"""Lexical retrieval: PostgreSQL `simple` full-text top-40, identically scoped.

Same ownership discipline as the dense side: every query is restricted to
one collection and an optional doc_ids subset, over the migration-0005
tsvector column built with the `simple` configuration so Hindi/Marathi
(Devanagari) tokens survive verbatim (FR-IDX-3). Ranking is deterministic:
ts_rank descending, then document_id, then chunk_id.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from apps.api.services.retrieval import LEXICAL_TOP_K, RetrievalCandidate


@dataclass(frozen=True)
class LexicalHit:
    """One lexical search row with complete provenance."""

    chunk_id: str
    document_id: int
    collection_id: int
    rank: float
    page_start: int
    page_end: int
    section_path: str | None
    chunk_type: str


class LexicalRepository(Protocol):
    def search_scoped(
        self, *, collection_id: int, doc_ids: Sequence[int] | None, query: str, limit: int
    ) -> list[LexicalHit]: ...


_LEXICAL_SQL_BASE = (
    "SELECT c.chunk_id, c.document_id, d.collection_id, ts_rank(c.tsv, q.ts) AS rank, "
    "c.page_start, c.page_end, c.section_path, c.chunk_type "
    "FROM chunks c JOIN documents d ON d.id = c.document_id, "
    "plainto_tsquery('simple', %s) AS q(ts) "
    "WHERE d.collection_id = %s AND d.status = 'indexed' AND c.tsv @@ q.ts"
)
_LEXICAL_DOC_IDS_CLAUSE = " AND c.document_id = ANY(%s::bigint[])"
_LEXICAL_ORDER_LIMIT = " ORDER BY rank DESC, c.document_id, c.chunk_id LIMIT %s"


class PsycopgLexicalRepository:
    """Production lexical repository; psycopg imported lazily."""

    def __init__(self, dsn: str, connect=None) -> None:
        self._dsn = dsn
        self._connect = connect

    def _open(self):
        if self._connect is not None:
            return self._connect()
        import psycopg  # lazy: offline tests never import the driver

        return psycopg.connect(self._dsn)

    def search_scoped(
        self, *, collection_id: int, doc_ids: Sequence[int] | None, query: str, limit: int
    ) -> list[LexicalHit]:
        if not query.strip():
            return []
        sql = _LEXICAL_SQL_BASE
        params: list = [query, collection_id]
        if doc_ids is not None:
            sql += _LEXICAL_DOC_IDS_CLAUSE
            params.append([int(value) for value in doc_ids])
        sql += _LEXICAL_ORDER_LIMIT
        params.append(limit)
        conn = self._open()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return [
            LexicalHit(
                chunk_id=row[0],
                document_id=int(row[1]),
                collection_id=int(row[2]),
                rank=float(row[3]),
                page_start=int(row[4]),
                page_end=int(row[5]),
                section_path=row[6],
                chunk_type=row[7],
            )
            for row in rows
        ]


def lexical_candidates(
    query: str,
    *,
    repo: LexicalRepository,
    collection_id: int,
    doc_ids: Sequence[int] | None = None,
    limit: int = LEXICAL_TOP_K,
) -> list[RetrievalCandidate]:
    """Scoped lexical search normalized to the shared candidate contract.

    An empty query short-circuits to zero rows without touching the store;
    rank ties break by (document_id, chunk_id) for a stable order.
    """
    if not query.strip():
        return []
    hits = repo.search_scoped(collection_id=collection_id, doc_ids=doc_ids, query=query, limit=limit)
    ordered = sorted(hits, key=lambda hit: (-hit.rank, hit.document_id, hit.chunk_id))
    return [
        RetrievalCandidate(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            collection_id=hit.collection_id,
            lexical_rank=rank,
            lexical_score=hit.rank,
            page_start=hit.page_start,
            page_end=hit.page_end,
            section_path=hit.section_path,
            chunk_type=hit.chunk_type,
        )
        for rank, hit in enumerate(ordered[:limit], start=1)
    ]


__all__ = ["LexicalHit", "LexicalRepository", "PsycopgLexicalRepository", "lexical_candidates"]