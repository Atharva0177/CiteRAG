"""Lexical retrieval: PostgreSQL `simple` full-text top-40, identically scoped.

Same ownership discipline as the dense side: every query is restricted to
one collection and an optional doc_ids subset, over the migration-0005
tsvector column built with the `simple` configuration so Hindi/Marathi
(Devanagari) tokens survive verbatim (FR-IDX-3). Ranking is deterministic:
ts_rank descending, then document_id, then chunk_id.

Query-side parser (D-F06 amendment, P3-T08 Finding 1): the question is
tokenized into `simple`-compatible lexemes, filtered against a small
curated en/hi/mr stopword list, and OR-joined into a quoted tsquery. The
frozen `plainto_tsquery` form ANDed every lexeme — including function
words — and the `simple` configuration strips no stopwords, so natural-
language questions matched zero chunks. OR semantics let ts_rank reward
chunks that carry more of the question's content words; the stored tsvector
side is unchanged.
"""

from __future__ import annotations

import re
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


# Curated function-word list for the query-side parser (P3-T08 Finding 1).
# Deliberately small and versioned with the code: the `simple` configuration
# ships no stopwords, and an over-broad list would strip content words from
# domain questions. Expand via a superseding decision record with eval
# evidence, not by ad-hoc edits.
_STOPWORDS = frozenset(
    """
    a an the and or but if then else when while of to in on at by for with
    without from into onto over under about above below between during
    before after is are was were be been being do does did done doing have
    has had having will would shall should can could may might must not no
    nor so than too very just s t what which who whom how why where does
    है हैं था थी थे कर का की के को में से पर यह वह हम आप और या तो भी ही
    नहीं हाँ काफ़ी रहा रहे कैसे करें
    आहे आहेत था ती थी थे चा ची चे मध्ये व हा ही हे आम्ही तुम्ही आणि किंवा
    तर सुद्धा नाही होय कसे करा का
    """.split()
)

# `simple`-compatible lexeme tokenization: Unicode word characters without
# underscore (letters, digits), PLUS the Devanagari block explicitly — Python's
# \w excludes combining marks (matras, U+0900-U+097F), but PostgreSQL's
# `simple` parser keeps them inside the word lexeme ('मैट्रिक्स' is one lexeme),
# so the query side must not split mid-word. Punctuation and whitespace split.
# Other scripts' marks are out of scope for the current en/hi/mr product.
_TOKEN_RE = re.compile(r"(?:[^\W_]|[ऀ-ॿ])+")


def build_lexical_tsquery(query: str) -> str | None:
    """Build an OR-joined quoted `simple` tsquery from a question's lexemes.

    Returns ``None`` when the query has no tokens at all (the caller treats
    that as an empty search). Function words are dropped against
    :data:`_STOPWORDS`; an all-stopword query keeps every token rather than
    matching nothing. Tokens are quoted, so tsquery operators inside a
    lexeme can never alter the query structure (tokens cannot contain quotes
    or operators by construction).
    """

    tokens = _TOKEN_RE.findall(query)
    if not tokens:
        return None
    content: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        lowered = token.lower()
        if lowered in _STOPWORDS or lowered in seen:
            continue
        seen.add(lowered)
        content.append(lowered)
    if not content:
        content = []
        seen = set()
        for token in tokens:
            lowered = token.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            content.append(lowered)
    return " | ".join(f"'{token}'" for token in content)


_LEXICAL_SQL_BASE = (
    "SELECT c.chunk_id, c.document_id, d.collection_id, ts_rank(c.tsv, q.ts) AS rank, "
    "c.page_start, c.page_end, c.section_path, c.chunk_type "
    "FROM chunks c JOIN documents d ON d.id = c.document_id, "
    "to_tsquery('simple', %s::text) AS q(ts) "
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
        tsquery = build_lexical_tsquery(query)
        if tsquery is None:
            return []
        sql = _LEXICAL_SQL_BASE
        params: list = [tsquery, collection_id]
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


__all__ = [
    "LexicalHit",
    "LexicalRepository",
    "PsycopgLexicalRepository",
    "build_lexical_tsquery",
    "lexical_candidates",
]