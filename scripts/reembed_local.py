"""Re-embed a collection's chunks with the local NVFP4 endpoint, then re-land both indexes.

The free hosted ``nvidia/nemotron-3.5-embed-8b`` endpoint was withdrawn (D-P4-04).
The same weights are now served locally under vLLM, so every chunk in the gold
corpus has to be re-embedded and re-landed before retrieval quality can be
re-measured.

Three phases, each idempotent:

1. **Re-embed.** For every chunk row, look up ``embed_cache`` under the local
   model identity; embed the misses through :class:`LocalEmbedGateway` in
   batches of at most the frozen ``embed_batch_limit``, then record the result
   with ``set_chunk_embed_result`` and cache the vector with
   ``put_cached_vector``.

   This deliberately does **not** call ``run_embedding``. That path starts with
   ``repo.upsert_chunks``, which resets ``embed_*`` to NULL, overwrites
   ``continues_from`` from the caller's item list, and deletes/re-inserts
   ``chunk_blocks``. Re-running it here would destroy the table-part
   continuation chains and block provenance that P2-T08 established, purely to
   change a model string. The repository API is the narrow write surface that
   touches only the vector identity columns.

2. **Re-land.** Upsert the new vectors into both Qdrant collections
   (``citterag_chunks`` — what retrieval actually searches — and
   ``citerag_gold_chunks``) under the *existing* point ids
   ``uuid5(NAMESPACE_URL, "citerag:{collection_id}:{doc_id}:{chunk_id}")``.
   Both collections already hold the same 56 points with identical id sets, so
   this overwrites in place: no orphans, no duplicates, no count change.
   Reconciliation is bounded-retry, as in ``land_gold_index.py``.

3. **Status.** Advance documents to ``indexed`` so lexical and dense retrieval
   scopes admit them, then print the audit summary.

Zero hosted calls: the embed role never reaches the gateway, so no quota, no
ledger, no ``NVIDIA_API_KEY``.

Old hosted vectors stay in ``embed_cache`` under their own model key (D-F09),
which is both the rollback path and the reason this re-embed needs no cache
clearing.

Usage::

    python scripts/reembed_local.py --dry-run     # plan only, no writes
    python scripts/reembed_local.py --apply       # re-embed + re-land + status

Requires a reachable PostgreSQL (``CITERAG_PG_DSN``), Qdrant
(``CITERAG_QDRANT_URL``), and the local vLLM embed server on 127.0.0.1:8001.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PG_DSN = os.environ.get("CITERAG_PG_DSN", "postgresql://postgres@127.0.0.1:55440/citerag_gold")
QDRANT_URL = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
COLLECTION_ID = 1
# Both collections hold the same corpus; retrieval reads the first, the gold
# index is the second. Re-landing only one would leave a stale index behind.
COLLECTIONS = ("citterag_chunks", "citerag_gold_chunks")

import psycopg  # noqa: E402

from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL, LocalEmbedGateway  # noqa: E402
from apps.api.repositories.chunks import (  # noqa: E402
    EmbedCacheCollisionError,
    PsycopgChunkRepository,
)
from apps.api.repositories.vector_store import (  # noqa: E402
    IndexAuditReport,
    QdrantStore,
    VectorPayload,
    VectorPoint,
)
from apps.worker.tasks.embed import (  # noqa: E402
    normalize_embed_text,
    sha256_text,
    vector_ref_for,
)


def _has_devanagari(text: str | None) -> bool:
    # Devanagari block U+0900-U+097F (Hindi/Marathi).
    return any("ऀ" <= ch <= "ॿ" for ch in (text or ""))


def _document_ids(conn, collection_id: int) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM documents WHERE collection_id = %s ORDER BY id", (collection_id,)
    ).fetchall()
    return [int(row[0]) for row in rows]


def _point_id(collection_id: int, doc_id: int, chunk_id: str) -> str:
    """The already-live Qdrant point id, so re-landing overwrites in place."""

    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"citerag:{collection_id}:{doc_id}:{chunk_id}"))


def _reconcile(
    store: QdrantStore, collection: str, doc_id: int, expected: dict[str, int]
) -> IndexAuditReport:
    """Compare stored points against expected chunk rows, keyed by chunk_id."""

    stored = {
        point.payload.chunk_id: point
        for point in store.scroll_points(
            collection, collection_id=COLLECTION_ID, doc_id=doc_id
        )
    }
    missing = sorted(chunk_id for chunk_id in expected if chunk_id not in stored)
    orphaned = sorted(chunk_id for chunk_id in stored if chunk_id not in expected)
    mismatched = sorted(
        chunk_id
        for chunk_id, dim in expected.items()
        if chunk_id in stored and len(stored[chunk_id].vector) != dim
    )
    return IndexAuditReport(missing=missing, orphaned=orphaned, mismatched=mismatched)


def _collect_chunks(repo: PsycopgChunkRepository, doc_ids: list[int]) -> list[tuple[int, object]]:
    """``(document_id, StoredChunk)`` for every chunk row, in stable order."""

    out: list[tuple[int, object]] = []
    for doc_id in doc_ids:
        for row in repo.list_chunks(document_id=doc_id):
            out.append((doc_id, row))
    return out


def _plan(repo: PsycopgChunkRepository, chunks: list[tuple[int, object]]) -> dict[str, object]:
    """Split chunks into cache hits and gateway misses under the local model."""

    hits: list[tuple[int, object, str]] = []
    pending: list[tuple[int, object, str]] = []
    skipped: list[tuple[int, object, str]] = []
    for doc_id, row in chunks:
        normalized = normalize_embed_text(row.embed_text or "")
        if not normalized:
            skipped.append((doc_id, row, "empty embed_text"))
            continue
        digest = sha256_text(normalized)
        cached = repo.get_cached_vector(text_sha256=digest, model=LOCAL_EMBED_MODEL)
        if cached is not None:
            hits.append((doc_id, row, digest))
        else:
            pending.append((doc_id, row, digest))
    return {"hits": hits, "pending": pending, "skipped": skipped}


def _embed_pending(
    repo: PsycopgChunkRepository,
    pending: list[tuple[int, object, str]],
    *,
    batch_limit: int,
    gateway: LocalEmbedGateway,
) -> dict[str, int]:
    """Embed the misses and record each result. Returns an audit summary.

    Chunks are deduplicated by normalized-text digest before batching. The
    gold corpus contains byte-identical table-continuation parts, and a local
    vLLM batch is not bit-identical across batch contexts (padding changes
    float reduction order), so embedding the same text twice in different
    batches would produce two slightly different vectors for one cache key —
    ``put_cached_vector`` would then reject the second as a collision. One
    embed per unique digest, fanned out to every row carrying it, keeps the
    cache single-valued by construction. (The worker path never hit this
    because identical texts always travelled in the same batch.)
    """

    errors: list[dict[str, str]] = []
    embedded = 0
    expected_dim: int | None = None

    # digest -> rows carrying it (stable order); first row is the embed
    # representative whose raw text is sent to the gateway.
    by_digest: dict[str, list[tuple[int, object, str]]] = {}
    for entry in pending:
        by_digest.setdefault(entry[2], []).append(entry)
    unique = list(by_digest.values())

    for start in range(0, len(unique), batch_limit):
        group = unique[start : start + batch_limit]
        # The worker embeds the chunk's own text; the cache key is the
        # normalized hash. Mirror that split exactly so vectors and identities
        # stay comparable with the P2/P3 pipeline.
        texts = [rows[0][1].embed_text for rows in group]
        result = gateway.call(
            "embed",
            {
                "model": LOCAL_EMBED_MODEL,
                "input": texts,
                "input_type": "passage",
                "modality": "text",
                "encoding_format": "float",
                "truncate": "NONE",
            },
        )
        if not result.ok:
            err = result.error
            message = err.get("message", "unknown") if isinstance(err, dict) else str(err)
            for rows in group:
                for _doc_id, row, _digest in rows:
                    repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=message)
                    errors.append({"chunk_id": row.chunk_id, "error": message})
            continue
        body = result.body or {}
        resp_model = body.get("model")
        if resp_model != LOCAL_EMBED_MODEL:
            message = (
                f"response model {resp_model!r} differs from requested "
                f"{LOCAL_EMBED_MODEL!r}; vector never cached or returned"
            )
            for rows in group:
                for _doc_id, row, _digest in rows:
                    repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=message)
                    errors.append({"chunk_id": row.chunk_id, "error": message})
            continue
        data = body.get("data") or []
        vectors_by_index = {int(entry["index"]): entry["embedding"] for entry in data}
        if sorted(vectors_by_index) != list(range(len(texts))):
            message = "malformed embed response: data indices do not cover the batch"
            for rows in group:
                for _doc_id, row, _digest in rows:
                    repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=message)
                    errors.append({"chunk_id": row.chunk_id, "error": message})
            continue
        for position, rows in enumerate(group):
            digest = rows[0][2]
            vector = [float(value) for value in vectors_by_index[position]]
            dim = len(vector)
            if expected_dim is None:
                expected_dim = dim  # first real response defines the dimension (D-P0-03)
            elif dim != expected_dim:
                raise SystemExit(
                    f"vector width {dim} disagrees with the first response width {expected_dim}"
                )
            rep_doc_id, rep_row, _ = rows[0]
            ref = vector_ref_for(LOCAL_EMBED_MODEL, digest, rep_doc_id, rep_row.chunk_id)
            try:
                repo.put_cached_vector(
                    text_sha256=digest,
                    model=LOCAL_EMBED_MODEL,
                    vector_dim=dim,
                    vector_ref=ref,
                    vector=vector,
                )
            except EmbedCacheCollisionError as exc:
                # A concurrent writer cached a different vector for this text;
                # keep the stored one and record identity from the cache.
                cached = repo.get_cached_vector(text_sha256=digest, model=LOCAL_EMBED_MODEL)
                if cached is None or cached.vector_dim != dim:
                    for _d, row, _x in rows:
                        repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=str(exc))
                        errors.append({"chunk_id": row.chunk_id, "error": str(exc)})
                    continue
                for doc_id, row, _digest in rows:
                    repo.set_chunk_embed_result(
                        chunk_pk=row.id,
                        status="embedded",
                        embed_sha256=digest,
                        embed_model=LOCAL_EMBED_MODEL,
                        vector_dim=cached.vector_dim,
                        vector_ref=vector_ref_for(LOCAL_EMBED_MODEL, digest, doc_id, row.chunk_id),
                    )
                    embedded += 1
                continue
            except Exception as exc:  # auditable and resumable, like the worker path
                for _d, row, _x in rows:
                    repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=str(exc))
                    errors.append({"chunk_id": row.chunk_id, "error": str(exc)})
                continue
            for doc_id, row, _digest in rows:
                repo.set_chunk_embed_result(
                    chunk_pk=row.id,
                    status="embedded",
                    embed_sha256=digest,
                    embed_model=LOCAL_EMBED_MODEL,
                    vector_dim=dim,
                    vector_ref=vector_ref_for(LOCAL_EMBED_MODEL, digest, doc_id, row.chunk_id),
                )
                embedded += 1

    return {"embedded": embedded, "errors": errors}


def _land_document(
    repo: PsycopgChunkRepository,
    store: QdrantStore,
    collection: str,
    doc_id: int,
) -> int:
    points: list[VectorPoint] = []
    expected: dict[str, int] = {}
    for row in repo.list_chunks(document_id=doc_id):
        if row.embed_status != "embedded":
            continue
        cached = repo.get_cached_vector(text_sha256=row.embed_sha256, model=row.embed_model)
        if cached is None:
            raise SystemExit(
                f"chunk {row.chunk_id} (doc {doc_id}) embedded without a cache row"
            )
        points.append(
            VectorPoint(
                id=_point_id(COLLECTION_ID, doc_id, row.chunk_id),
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
    if not points:
        return 0
    store.upsert(collection, points)
    report = _reconcile(store, collection, doc_id, expected)
    for _ in range(6):
        if not report.missing and not report.mismatched and not report.orphaned:
            break
        time.sleep(6.0)
        report = _reconcile(store, collection, doc_id, expected)
    if report.missing or report.mismatched or report.orphaned:
        raise SystemExit(f"doc {doc_id} reconciliation failed for {collection}: {report}")
    return len(points)


def _dry_run(repo: PsycopgChunkRepository, doc_ids: list[int], batch_limit: int) -> int:
    chunks = _collect_chunks(repo, doc_ids)
    plan = _plan(repo, chunks)
    hits, pending, skipped = plan["hits"], plan["pending"], plan["skipped"]
    batches = [pending[i : i + batch_limit] for i in range(0, len(pending), batch_limit)]
    print(f"model={LOCAL_EMBED_MODEL} collection_id={COLLECTION_ID} docs={len(doc_ids)}")
    print(f"chunks={len(chunks)} cache_hits={len(hits)} to_embed={len(pending)} skipped={len(skipped)}")
    print(f"batches={len(batches)} sizes={[len(b) for b in batches]}")
    for doc_id, row, why in skipped:
        print(f"  skip doc={doc_id} chunk={row.chunk_id}: {why}")
    models: dict[str, int] = {}
    for _doc_id, row in chunks:
        models[row.embed_model or "NULL"] = models.get(row.embed_model or "NULL", 0) + 1
    print("current embed_model distribution:", models)
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    group.add_argument("--apply", action="store_true", help="re-embed, re-land, and advance status")
    parser.add_argument(
        "--batch-limit",
        type=int,
        default=None,
        help="embed batch size (default: the frozen gateway embed_batch_limit)",
    )
    parser.add_argument(
        "--collections",
        nargs="+",
        default=None,
        help="restrict landing to these collections (default: all of COLLECTIONS)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    batch_limit = args.batch_limit
    if batch_limit is None:
        from apps.api.nim_gateway.resilience import load_gateway_controls

        batch_limit = load_gateway_controls().embed_batch_limit
    if batch_limit < 1:
        raise SystemExit("--batch-limit must be >= 1")

    repo = PsycopgChunkRepository(PG_DSN)
    with psycopg.connect(PG_DSN) as conn:
        doc_ids = _document_ids(conn, COLLECTION_ID)

    if args.dry_run:
        return _dry_run(repo, doc_ids, batch_limit)

    chunks = _collect_chunks(repo, doc_ids)
    plan = _plan(repo, chunks)
    hits, pending, skipped = plan["hits"], plan["pending"], plan["skipped"]
    if skipped:
        raise SystemExit(
            "refusing to apply with chunks that have no embed_text: "
            + ", ".join(f"doc {d} chunk {r.chunk_id}" for d, r, _ in skipped)
        )

    # Phase 1: re-embed the misses through the local endpoint only.
    with LocalEmbedGateway(batch_limit=batch_limit) as gateway:
        summary = _embed_pending(repo, pending, batch_limit=batch_limit, gateway=gateway)
    if summary["errors"]:
        raise SystemExit(f"embedding failed for {len(summary['errors'])} chunk(s): {summary['errors'][:3]}")

    # Record the per-chunk identity for chunks that were already cached locally.
    for doc_id, row, digest in hits:
        cached = repo.get_cached_vector(text_sha256=digest, model=LOCAL_EMBED_MODEL)
        repo.set_chunk_embed_result(
            chunk_pk=row.id,
            status="embedded",
            embed_sha256=digest,
            embed_model=LOCAL_EMBED_MODEL,
            vector_dim=cached.vector_dim,
            vector_ref=vector_ref_for(LOCAL_EMBED_MODEL, digest, doc_id, row.chunk_id),
        )

    # Phase 2: re-land every collection under the existing point ids.
    collections = tuple(args.collections) if args.collections else COLLECTIONS
    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    for collection in collections:
        store.ensure_collection(collection)
        landed = 0
        for doc_id in doc_ids:
            landed += _land_document(repo, store, collection, doc_id)
        print(f"landed collection={collection} points={landed}", flush=True)

    # Phase 3: advance document status so both retrieval scopes admit them.
    with psycopg.connect(PG_DSN) as conn:
        result = conn.execute(
            "UPDATE documents SET status = 'indexed', error = NULL, updated_at = now() "
            "WHERE collection_id = %s AND status <> 'indexed'",
            (COLLECTION_ID,),
        )
        flipped = result.rowcount
        conn.commit()
        by_status = conn.execute(
            "SELECT status, count(*) FROM documents WHERE collection_id = %s GROUP BY status",
            (COLLECTION_ID,),
        ).fetchall()
        chunk_models = conn.execute(
            "SELECT embed_model, embed_status, count(*) FROM chunks c "
            "JOIN documents d ON d.id = c.document_id "
            "WHERE d.collection_id = %s GROUP BY embed_model, embed_status",
            (COLLECTION_ID,),
        ).fetchall()
        cache_models = conn.execute(
            "SELECT model, count(*) FROM embed_cache GROUP BY model",
        ).fetchall()

    print(
        f"reembedded={summary['embedded']} cache_hits={len(hits)} "
        f"docs_flipped_to_indexed={flipped} batch_limit={batch_limit}"
    )
    print("docs by status now:", [(r[0], r[1]) for r in by_status])
    print("chunks by (embed_model, embed_status):", [(r[0], r[1], r[2]) for r in chunk_models])
    print("embed_cache rows by model:", [(r[0], r[1]) for r in cache_models])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())