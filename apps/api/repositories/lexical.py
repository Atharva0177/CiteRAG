"""PostgreSQL lexical search over `chunks.tsv` (P2-T07, FR-IDX-3).

The tsvector column is maintained by the migration 0005 trigger using the
`simple` configuration: no stemming and no stopword removal, so Hindi and
Marathi (Devanagari) tokens survive verbatim instead of being dropped by an
English text-search pipeline. Every query is scoped to one document, matching
the vector store's ownership discipline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class LexicalHit:
    chunk_id: str
    document_id: int
    rank: float


class LexicalSearchRepository(Protocol):
    def search(self, *, document_id: int, query: str, limit: int = 20) -> list[LexicalHit]: ...


_LEXICAL_SQL = (
    "SELECT c.chunk_id, c.document_id, ts_rank(c.tsv, q.ts) AS rank "
    "FROM chunks c, plainto_tsquery('simple', %s) AS q(ts) "
    "WHERE c.document_id = %s AND c.tsv @@ q.ts "
    "ORDER BY rank DESC, c.id LIMIT %s"
)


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

    def search(self, *, document_id: int, query: str, limit: int = 20) -> list[LexicalHit]:
        if not query.strip():
            return []
        conn = self._open()
        rows = conn.execute(_LEXICAL_SQL, (query, document_id, limit)).fetchall()
        return [
            LexicalHit(chunk_id=row[0], document_id=int(row[1]), rank=float(row[2]))
            for row in rows
        ]


__all__ = ["LexicalHit", "LexicalSearchRepository", "PsycopgLexicalRepository"]