"""P3-T02 retrieval orchestration: one standalone query, both scoped top-40s.

Scope is structural: only documents whose status is ``indexed`` in the
selected collection are eligible (failed, in-progress, and deleted
documents never surface — deletion removes the rows by cascade), and the
requested ``doc_ids`` subset is intersected with that eligible set before
either retriever runs. An empty eligible scope returns empty results and
spends **zero** hosted calls: the query is never even embedded.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.services.retrieval import (
    DENSE_TOP_K,
    LEXICAL_TOP_K,
    RetrievalError,
    RetrievalResult,
)
from apps.api.services.retrieval import (
    dense as dense_mod,
)
from apps.api.services.retrieval import (
    lexical as lexical_mod,
)

# Qdrant collection name convention (P2-T07; legacy name kept self-consistent).
DEFAULT_QDRANT_COLLECTION = "citterag_chunks"


class DocumentScopeRepository(Protocol):
    def list_indexed_document_ids(self, *, collection_id: int) -> list[int]: ...


class PsycopgDocumentScopeRepository:
    """Eligible-document scope: indexed documents of one collection only."""

    def __init__(self, dsn: str, connect=None) -> None:
        self._dsn = dsn
        self._connect = connect

    def _open(self):
        if self._connect is not None:
            return self._connect()
        import psycopg  # lazy: offline tests never import the driver

        return psycopg.connect(self._dsn)

    def list_indexed_document_ids(self, *, collection_id: int) -> list[int]:
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT id FROM documents WHERE collection_id = %s AND status = 'indexed' ORDER BY id",
                (collection_id,),
            ).fetchall()
        finally:
            conn.close()
        return [int(row[0]) for row in rows]


def retrieve(
    *,
    query: str,
    collection_id: int,
    doc_ids: Sequence[int] | None = None,
    gateway: Any,
    vector_store: Any,
    lexical_repo: lexical_mod.LexicalRepository,
    scope_repo: DocumentScopeRepository,
    collection_name: str = DEFAULT_QDRANT_COLLECTION,
    dense_top_k: int = DENSE_TOP_K,
    lexical_top_k: int = LEXICAL_TOP_K,
    models_path: Path | str = dense_mod.DEFAULT_MODELS_PATH,
) -> RetrievalResult:
    """Run dense + lexical top-k retrieval inside the selected scope."""
    if not query.strip():
        raise RetrievalError("cannot retrieve for an empty query")

    eligible = scope_repo.list_indexed_document_ids(collection_id=collection_id)
    if doc_ids is not None:
        effective = sorted(set(int(value) for value in doc_ids) & set(eligible))
    else:
        effective = sorted(eligible)

    trace: dict[str, Any] = {
        "collection_id": collection_id,
        "doc_ids": effective,
        "embed_model": EXPECTED_MODELS["embed"],
        "gateway_calls": 0,
        "dense_top_k": dense_top_k,
        "lexical_top_k": lexical_top_k,
    }
    if not effective:
        # No eligible documents: never spend an embed call on a doomed query.
        return RetrievalResult(
            query=query, collection_id=collection_id, doc_ids=[], dense=[], lexical=[], trace=trace
        )

    dense = dense_mod.dense_candidates(
        query,
        gateway=gateway,
        store=vector_store,
        collection=collection_name,
        collection_id=collection_id,
        doc_ids=effective,
        limit=dense_top_k,
        models_path=models_path,
    )
    lexical = lexical_mod.lexical_candidates(
        query, repo=lexical_repo, collection_id=collection_id, doc_ids=effective, limit=lexical_top_k
    )
    trace["gateway_calls"] = 1
    return RetrievalResult(
        query=query,
        collection_id=collection_id,
        doc_ids=effective,
        dense=dense,
        lexical=lexical,
        trace=trace,
    )


__all__ = [
    "DEFAULT_QDRANT_COLLECTION",
    "DocumentScopeRepository",
    "PsycopgDocumentScopeRepository",
    "retrieve",
]