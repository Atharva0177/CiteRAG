"""P3-T08 prerequisite: land the gold corpus vectors and mark documents indexed.

The gold set (``citerag_gold``) was fully embedded during P2/P3 indexing — all
56 chunks carry an ``embed_sha256`` and a cached 4096-dim vector — but the
overnight stack outage left the 13 documents stuck at ``status='embedding'`` and
the vectors never landed in a Qdrant collection the retrieval service can see
(the legacy ``citterag_chunks`` collection holds only stale P2-proof points).

This script is the zero-hosted-call bridge:

1. Copy every embedded chunk's **cached** vector from ``embed_cache`` into a
   fresh Qdrant collection (``citerag_gold_chunks``), with the full FR-IDX-2
   payload. No embedding is recomputed — the vectors already exist — so this
   spends **zero** gateway quota.

Point ids are ``uuid5(f"{collection_id}:{doc_id}:{chunk_id}")`` rather than the
``vector_ref`` used by the P2 proof pipeline: the gold corpus contains 8 pairs
of same-document chunks with byte-identical text (repeated table continuation
parts), and ``vector_ref_for(model, text_sha256)`` derives the ref from the
content hash — so those pairs share one ``vector_ref`` and collide in both
``QdrantStore.upsert`` and ``reconcile_document`` (a latent production bug in
the store-landing step, fixed 2026-12-18: ``vector_ref_for`` is now per-chunk
via ``(model, text_sha256, document_id, chunk_id)``; the gold-corpus rows were
backfilled to the new scheme). A per-chunk deterministic
uuid keeps every chunk independently retrievable (the gold set references 3 of
the shadow chunk ids) while staying idempotent across re-runs. Retrieval only
ever reads the payload, never the point id, so this divergence is inert for
the retrieval path.
2. Advance the 13 documents from ``embedding`` to ``indexed`` so both the
   lexical (PostgreSQL ``status='indexed'``) and dense (Qdrant) retrieval scopes
   admit them.
3. Reconcile each document against its stored points with a bounded retry window
   (real Qdrant on slow disks can lag point visibility after a successful upsert).

Idempotent: re-running re-upserts the same point ids and re-asserts the status.

Requires a reachable PostgreSQL (``CITERAG_PG_DSN``) and Qdrant
(``CITERAG_QDRANT_URL``). No hosted LLM/embed/rerank calls.
"""
from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PG_DSN = os.environ.get("CITERAG_PG_DSN", "postgresql://postgres@127.0.0.1:55440/citerag_gold")
QDRANT_URL = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
COLLECTION = "citerag_gold_chunks"
COLLECTION_ID = 1

import psycopg  # noqa: E402

from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.repositories.chunks import PsycopgChunkRepository  # noqa: E402
from apps.api.repositories.vector_store import (  # noqa: E402
    IndexAuditReport,
    QdrantStore,
    VectorPayload,
    VectorPoint,
)


def _has_devanagari(text: str | None) -> bool:
    # Devanagari block U+0900-U+097F (Hindi/Marathi).
    return any("ऀ" <= ch <= "ॿ" for ch in (text or ""))


def _document_ids(conn) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM documents WHERE collection_id = %s ORDER BY id", (COLLECTION_ID,)
    ).fetchall()
    return [int(row[0]) for row in rows]


def _point_id(doc_id: int, chunk_id: str) -> str:
    """Deterministic per-chunk point id (independent of the shared vector_ref).

    Two same-document chunks can carry byte-identical text and therefore share
    one ``vector_ref``; keying the point on the chunk identity keeps both
    retrievable and the upsert idempotent. Retrieval reads the payload, not the
    id, so this stays inert for the search path.
    """

    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"citerag:{COLLECTION_ID}:{doc_id}:{chunk_id}"))


def _reconcile(store: QdrantStore, doc_id: int, expected: dict[str, int]) -> IndexAuditReport:
    """Compare stored points against expected chunk rows, keyed by chunk_id."""

    stored = {
        point.payload.chunk_id: point
        for point in store.scroll_points(COLLECTION, collection_id=COLLECTION_ID, doc_id=doc_id)
    }
    missing = sorted(chunk_id for chunk_id in expected if chunk_id not in stored)
    orphaned = sorted(chunk_id for chunk_id in stored if chunk_id not in expected)
    mismatched = sorted(
        chunk_id
        for chunk_id, dim in expected.items()
        if chunk_id in stored and len(stored[chunk_id].vector) != dim
    )
    return IndexAuditReport(missing=missing, orphaned=orphaned, mismatched=mismatched)


def _land_document(repo: PsycopgChunkRepository, store: QdrantStore, doc_id: int) -> int:
    points: list[VectorPoint] = []
    expected: dict[str, int] = {}
    for row in repo.list_chunks(document_id=doc_id):
        if row.embed_status != "embedded":
            continue
        cached = repo.get_cached_vector(text_sha256=row.embed_sha256, model=row.embed_model)
        if cached is None:
            raise SystemExit(f"chunk {row.chunk_id} (doc {doc_id}) embedded without a cache row")
        points.append(
            VectorPoint(
                id=_point_id(doc_id, row.chunk_id),
                vector=cached.vector,
                payload=VectorPayload(
                    chunk_id=row.chunk_id,
                    doc_id=doc_id,
                    collection_id=COLLECTION_ID,
                    page_start=row.page_start,
                    page_end=row.page_end,
                    section_path=row.section_path,
                    chunk_type=row.chunk_type,
                    lang="hi" if _has_devanagari(row.embed_text) else "en",
                ),
            )
        )
        expected[row.chunk_id] = row.vector_dim
    store.upsert(COLLECTION, points)
    report = _reconcile(store, doc_id, expected)
    for _ in range(6):
        if not report.missing and not report.mismatched and not report.orphaned:
            break
        time.sleep(6.0)
        report = _reconcile(store, doc_id, expected)
    if report.missing or report.mismatched or report.orphaned:
        raise SystemExit(f"doc {doc_id} reconciliation failed: {report}")
    return len(points)


def main() -> int:
    repo = PsycopgChunkRepository(PG_DSN)
    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    store.ensure_collection(COLLECTION)

    with psycopg.connect(PG_DSN) as conn:
        doc_ids = _document_ids(conn)

    total_points = 0
    for doc_id in doc_ids:
        total_points += _land_document(repo, store, doc_id)
        print(f"landed doc {doc_id}", flush=True)

    with psycopg.connect(PG_DSN) as conn:
        result = conn.execute(
            "UPDATE documents SET status = 'indexed', error = NULL, updated_at = now() "
            "WHERE collection_id = %s AND status <> 'indexed'",
            (COLLECTION_ID,),
        )
        flipped = result.rowcount
        conn.commit()
        rows = conn.execute(
            "SELECT status, count(*) FROM documents WHERE collection_id = %s GROUP BY status",
            (COLLECTION_ID,),
        ).fetchall()

    print(f"collection={COLLECTION} points_landed={total_points} docs_flipped_to_indexed={flipped}")
    print("docs by status now:", [(r[0], r[1]) for r in rows])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())