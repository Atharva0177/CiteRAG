"""Chunk provenance + embedding cache repository (P2-T06).

Protocol plus a psycopg implementation over the migration 0004 tables
(`chunks`, `chunk_blocks`, `embed_cache`). Psycopg is imported lazily so
offline tests never need a driver or a server; tests inject the in-memory
fake from `tests/test_embedding_cache.py` implementing the same protocol.

Cache identity is the normalized-text hash AND the model (D-F09/D-P0-03):
a cached vector is only ever returned for the exact (text_sha256, model)
pair, a colliding write (same key, different vector) is refused instead of
overwritten, and identical re-puts are idempotent no-ops.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from apps.api.db.models import EmbedCacheEntry, StoredChunk


class EmbeddingError(RuntimeError):
    """Base class for embedding-pipeline failures (P2-T06)."""


class EmbedCacheCollisionError(EmbeddingError):
    """A (text_sha256, model) cache key already holds a different vector."""


@dataclass(frozen=True)
class EmbedChunkInput:
    """One chunk to persist and embed, with full provenance."""

    chunk_id: str
    text: str
    embed_text: str
    token_count: int
    block_ids: list[int]
    page_start: int
    page_end: int
    chunk_type: str = "text"
    section_path: str | None = None
    continues_from: int | None = None
    html: str | None = None


class ChunkRepository(Protocol):
    def set_document_status(self, *, document_id: int, status: str, error: str | None = None) -> None: ...

    def upsert_chunks(self, *, document_id: int, items: list[EmbedChunkInput]) -> list[StoredChunk]: ...

    def list_chunks(self, *, document_id: int) -> list[StoredChunk]: ...

    def set_chunk_embed_result(
        self,
        *,
        chunk_pk: int,
        status: str,
        error: str | None = None,
        embed_sha256: str | None = None,
        embed_model: str | None = None,
        vector_dim: int | None = None,
        vector_ref: str | None = None,
    ) -> None: ...

    def get_cached_vector(self, *, text_sha256: str, model: str) -> EmbedCacheEntry | None: ...

    def put_cached_vector(
        self,
        *,
        text_sha256: str,
        model: str,
        vector_dim: int,
        vector_ref: str,
        vector: list[float],
    ) -> None: ...

    def list_document_blocks(self, *, document_id: int) -> list[tuple]: ...

    def list_chunk_blocks(
        self, *, document_id: int, chunk_ids: Sequence[str]
    ) -> list[tuple]: ...

    def link_continuations(self, *, document_id: int, links: list[tuple[str, str]]) -> None: ...


_CHUNK_COLUMNS = (
    "id, document_id, chunk_id, chunk_type, text, embed_text, token_count, "
    "section_path, page_start, page_end, continues_from, html, embed_sha256, "
    "embed_model, vector_dim, vector_ref, embed_status, embed_error"
)


def _row_to_chunk(row) -> StoredChunk:
    return StoredChunk(
        id=row[0], document_id=row[1], chunk_id=row[2], chunk_type=row[3],
        text=row[4], embed_text=row[5], token_count=row[6], section_path=row[7],
        page_start=row[8], page_end=row[9], continues_from=row[10], html=row[11],
        embed_sha256=row[12], embed_model=row[13], vector_dim=row[14],
        vector_ref=row[15], embed_status=row[16], embed_error=row[17],
    )


def _row_to_cache_entry(row) -> EmbedCacheEntry:
    vector = row[4]
    if isinstance(vector, str):  # defensive: driver returned raw JSON text
        vector = json.loads(vector)
    return EmbedCacheEntry(
        text_sha256=row[0], model=row[1], vector_dim=int(row[2]),
        vector_ref=row[3], vector=[float(value) for value in vector],
    )


class PsycopgChunkRepository:
    """Production repository over the P2-T06 schema; psycopg imported lazily."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self):
        import psycopg  # lazy: offline tests never import the driver

        return psycopg.connect(self._dsn)

    def set_document_status(self, *, document_id: int, status: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET status = %s, error = %s, updated_at = now() WHERE id = %s",
                (status, error, document_id),
            )
            conn.commit()

    def upsert_chunks(self, *, document_id: int, items: list[EmbedChunkInput]) -> list[StoredChunk]:
        """Idempotent chunk + provenance writes keyed by (document_id, chunk_id).

        Reingesting identical chunks updates rows in place (never duplicates)
        and replaces provenance rows for each chunk in one transaction.
        """

        seen: set[str] = set()
        for item in items:
            if item.chunk_id in seen:
                raise ValueError(f"duplicate chunk_id in embedding input: {item.chunk_id!r}")
            seen.add(item.chunk_id)
        out: list[StoredChunk] = []
        with self._connect() as conn:
            with conn.transaction():
                for item in items:
                    row = conn.execute(
                        "INSERT INTO chunks (document_id, chunk_id, chunk_type, text, embed_text, "
                        "token_count, section_path, page_start, page_end, continues_from, html, "
                        "embed_status) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending') "
                        "ON CONFLICT (document_id, chunk_id) DO UPDATE SET "
                        "chunk_type = EXCLUDED.chunk_type, text = EXCLUDED.text, "
                        "embed_text = EXCLUDED.embed_text, token_count = EXCLUDED.token_count, "
                        "section_path = EXCLUDED.section_path, page_start = EXCLUDED.page_start, "
                        "page_end = EXCLUDED.page_end, continues_from = EXCLUDED.continues_from, "
                        "html = EXCLUDED.html, embed_status = 'pending', embed_error = NULL, "
                        "embed_sha256 = NULL, embed_model = NULL, vector_dim = NULL, vector_ref = NULL "
                        f"RETURNING {_CHUNK_COLUMNS}",
                        (
                            document_id, item.chunk_id, item.chunk_type, item.text, item.embed_text,
                            item.token_count, item.section_path, item.page_start, item.page_end,
                            item.continues_from, item.html,
                        ),
                    ).fetchone()
                    chunk = _row_to_chunk(row)
                    out.append(chunk)
                    conn.execute("DELETE FROM chunk_blocks WHERE chunk_id = %s", (chunk.id,))
                    for order, block_id in enumerate(item.block_ids):
                        conn.execute(
                            "INSERT INTO chunk_blocks (chunk_id, block_id, order_idx) "
                            "VALUES (%s, %s, %s) "
                            "ON CONFLICT (chunk_id, block_id) DO UPDATE SET order_idx = EXCLUDED.order_idx",
                            (chunk.id, block_id, order),
                        )
        return out

    def list_chunks(self, *, document_id: int) -> list[StoredChunk]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_CHUNK_COLUMNS} FROM chunks WHERE document_id = %s ORDER BY id",
                (document_id,),
            ).fetchall()
            return [_row_to_chunk(row) for row in rows]

    def set_chunk_embed_result(
        self,
        *,
        chunk_pk: int,
        status: str,
        error: str | None = None,
        embed_sha256: str | None = None,
        embed_model: str | None = None,
        vector_dim: int | None = None,
        vector_ref: str | None = None,
    ) -> None:
        """Record one chunk's embed outcome; vector fields are COALESCEd so a
        failed retry never wipes a previously recorded identity."""

        with self._connect() as conn:
            conn.execute(
                "UPDATE chunks SET embed_status = %s, embed_error = %s, "
                "embed_sha256 = COALESCE(%s, embed_sha256), "
                "embed_model = COALESCE(%s, embed_model), "
                "vector_dim = COALESCE(%s, vector_dim), "
                "vector_ref = COALESCE(%s, vector_ref) "
                "WHERE id = %s",
                (status, error, embed_sha256, embed_model, vector_dim, vector_ref, chunk_pk),
            )
            conn.commit()

    def get_cached_vector(self, *, text_sha256: str, model: str) -> EmbedCacheEntry | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT text_sha256, model, vector_dim, vector_ref, vector FROM embed_cache "
                "WHERE text_sha256 = %s AND model = %s",
                (text_sha256, model),
            ).fetchone()
            return _row_to_cache_entry(row) if row else None

    def put_cached_vector(
        self,
        *,
        text_sha256: str,
        model: str,
        vector_dim: int,
        vector_ref: str,
        vector: list[float],
    ) -> None:
        """Cache one vector under (text_sha256, model).

        Identical re-puts are no-ops; a colliding write (same key, different
        vector or dimension) raises EmbedCacheCollisionError and never
        overwrites the stored vector. The stored ``vector_ref`` is the first
        writer's per-chunk ref — informational only; each chunk carries its
        own deterministic per-chunk ref on its own row.
        """

        with self._connect() as conn:
            with conn.transaction():
                inserted = conn.execute(
                    "INSERT INTO embed_cache (text_sha256, model, vector_dim, vector_ref, vector) "
                    "VALUES (%s, %s, %s, %s, %s::jsonb) "
                    "ON CONFLICT (text_sha256, model) DO NOTHING RETURNING text_sha256",
                    (text_sha256, model, vector_dim, vector_ref, json.dumps(list(vector))),
                ).fetchone()
                if inserted is not None:
                    return
                row = conn.execute(
                    "SELECT vector_dim, vector FROM embed_cache "
                    "WHERE text_sha256 = %s AND model = %s",
                    (text_sha256, model),
                ).fetchone()
                existing = row[1]
                if isinstance(existing, str):
                    existing = json.loads(existing)
                if int(row[0]) == vector_dim and [float(v) for v in existing] == [float(v) for v in vector]:
                    return  # idempotent: the identical vector is already cached
                raise EmbedCacheCollisionError(
                    f"embed cache collision for {text_sha256[:12]}… under model {model}: "
                    "stored vector differs from the new one; refusing to overwrite"
                )

    def list_document_blocks(self, *, document_id: int) -> list[tuple]:
        """Ordered parse blocks for chunking: (block_id, page_id, page_no,
        order_idx, class, text, html, bbox_norm, bbox_px, bbox_pdf)."""

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT b.id, b.page_id, p.page_no, b.order_idx, b.class, b.text, b.html, "
                "b.bbox_norm, b.bbox_px, b.bbox_pdf "
                "FROM blocks b JOIN pages p ON p.id = b.page_id "
                "WHERE p.document_id = %s ORDER BY p.page_no, b.order_idx",
                (document_id,),
            ).fetchall()
            return [tuple(row) for row in rows]

    def list_chunk_blocks(
        self, *, document_id: int, chunk_ids: Sequence[str]
    ) -> list[tuple]:
        """Ordered block provenance for the given chunks (P4-T06/T07):
        (chunk_id, block_id, page_no, order_idx, class, text, html,
        bbox_norm, bbox_px, bbox_pdf), joined through chunk_blocks/blocks/
        pages. Empty when a chunk has no stored provenance (resolution then
        degrades honestly instead of guessing a highlight).
        """

        if not chunk_ids:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.chunk_id, cb.block_id, p.page_no, b.order_idx, b.class, b.text, "
                "b.html, b.bbox_norm, b.bbox_px, b.bbox_pdf "
                "FROM chunk_blocks cb "
                "JOIN chunks c ON c.id = cb.chunk_id "
                "JOIN blocks b ON b.id = cb.block_id "
                "JOIN pages p ON p.id = b.page_id "
                "WHERE c.document_id = %s AND c.chunk_id = ANY(%s) "
                "ORDER BY c.chunk_id, p.page_no, b.order_idx",
                (document_id, list(chunk_ids)),
            ).fetchall()
            return [tuple(row) for row in rows]

    def link_continuations(self, *, document_id: int, links: list[tuple[str, str]]) -> None:
        """Resolve (chunk_id, from_chunk_id) pairs to chunk primary keys.

        Table-part continuation chains (P2-T08) can only be persisted after
        every chunk row exists, so ``continues_from`` is a separate link pass
        applied right after the upsert. Unknown chunk_ids are ignored; only
        chunks of the given document are ever linked.
        """

        with self._connect() as conn:
            with conn.transaction():
                for chunk_id, from_chunk_id in links:
                    conn.execute(
                        "UPDATE chunks c SET continues_from = src.id "
                        "FROM chunks src "
                        "WHERE c.document_id = %s AND src.document_id = %s "
                        "AND c.chunk_id = %s AND src.chunk_id = %s",
                        (document_id, document_id, chunk_id, from_chunk_id),
                    )


__all__ = [
    "ChunkRepository",
    "EmbedChunkInput",
    "EmbedCacheCollisionError",
    "EmbeddingError",
    "PsycopgChunkRepository",
]