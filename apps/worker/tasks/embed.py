"""P2-T06 embedding worker task: chunk provenance persistence + cached embeddings.

Embeds chunk ``embed_text`` through HostedCallGateway (P2-T05, the sole
production hosted path) in measured batches, reads the vector dimension from
the first real response (D-P0-03: never a configured/guessed dimension),
caches vectors keyed by normalized-text hash AND model, and keeps
chunk/provenance/cache writes idempotent so identical reingestion spends
zero embedding API calls and produces no duplicates.

Failure handling is auditable, never silent: empty inputs, gateway
failures, response-model mismatches, cache collisions, and vector-store
write failures each mark only the affected chunks ``failed`` with the
reason; successfully cached vectors survive for resumable retries.
"""

from __future__ import annotations

import hashlib
import unicodedata
import uuid
from collections.abc import Sequence
from typing import Any

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.repositories.chunks import (
    EmbedCacheCollisionError,
    EmbedChunkInput,
    EmbeddingError,
)


class DimensionMismatchError(EmbeddingError):
    """A later response's vector width disagrees with the first real response."""


def normalize_embed_text(text: str) -> str:
    """Canonical cache-identity form: NFKC composition + collapsed whitespace."""

    return " ".join(unicodedata.normalize("NFKC", text).split())


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan_batches(texts: Sequence[str], batch_limit: int) -> list[list[str]]:
    """Split texts into gateway batches of at most ``batch_limit`` inputs."""

    return [list(texts[start : start + batch_limit]) for start in range(0, len(texts), batch_limit)]


def _error_text(result) -> str:
    """Human-readable failure text from a CallResult (error may be a dict)."""

    err = result.error
    if isinstance(err, dict):
        kind = err.get("kind")
        message = err.get("message") or "gateway call failed"
        return f"{kind}: {message}" if kind else str(message)
    return str(err or "gateway call failed")


def vector_ref_for(model: str, text_sha256: str, document_id: int, chunk_id: str) -> str:
    """Deterministic per-chunk vector-store reference (Qdrant point id, D-P0-03).

    The ref is keyed on the chunk identity, not the content hash alone: two
    chunks may carry byte-identical text (table continuation parts at a split
    boundary, repeated boilerplate), and a text-level ref would make them
    share one Qdrant point — the second upsert would silently overwrite the
    first. Embedding itself is still deduplicated by content through
    ``embed_cache``, so identical text costs one embed call no matter how
    many chunks carry it.
    """

    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{model}:{text_sha256}:{document_id}:{chunk_id}"))


_vector_ref = vector_ref_for  # internal alias kept for the module history


def _default_batch_limit() -> int:
    from apps.api.nim_gateway.resilience import load_gateway_controls

    return load_gateway_controls().embed_batch_limit


def run_embedding(
    *,
    repo,
    gateway,
    document_id: int,
    items: list[EmbedChunkInput],
    model: str = EXPECTED_MODELS["embed"],
    batch_limit: int | None = None,
    continuation_links: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """Persist chunks + provenance, embed misses in gateway batches, cache hits.

    ``repo`` implements the ChunkRepository protocol (apps/api/repositories/
    chunks.py); ``gateway`` is a HostedCallGateway (or an offline double with
    the same ``call(role, body)`` shape). ``continuation_links`` are
    ``(chunk_id, from_chunk_id)`` pairs applied after the upsert so table-part
    chains reference persisted chunk primary keys (P2-T08). Returns an
    auditable summary.
    """

    ids = [item.chunk_id for item in items]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate chunk_id in embedding input")
    if batch_limit is None:
        batch_limit = _default_batch_limit()

    repo.set_document_status(document_id=document_id, status="embedding")
    stored = repo.upsert_chunks(document_id=document_id, items=list(items))
    if continuation_links:
        repo.link_continuations(document_id=document_id, links=list(continuation_links))
    by_chunk_id = {item.chunk_id: item for item in items}

    errors: list[dict[str, Any]] = []
    embedded = 0
    cache_hits = 0

    # Pass 1: persistent cache lookups keyed by normalized hash AND model.
    pending: list[tuple[Any, EmbedChunkInput, str]] = []
    for row in stored:
        item = by_chunk_id[row.chunk_id]
        normalized = normalize_embed_text(item.embed_text)
        if not normalized:
            repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error="empty embed_text")
            errors.append({"chunk_id": item.chunk_id, "error": "empty embed_text"})
            continue
        digest = sha256_text(normalized)
        cached = repo.get_cached_vector(text_sha256=digest, model=model)
        if cached is not None:
            # The cache row's own vector_ref is the first writer's; every chunk
            # gets its own deterministic per-chunk ref so identical texts never
            # share a Qdrant point.
            repo.set_chunk_embed_result(
                chunk_pk=row.id, status="embedded", embed_sha256=digest, embed_model=model,
                vector_dim=cached.vector_dim,
                vector_ref=vector_ref_for(model, digest, document_id, row.chunk_id),
            )
            embedded += 1
            cache_hits += 1
            continue
        pending.append((row, item, digest))

    # Pass 2: gateway batches for cache misses (measured batch limit).
    expected_dim: int | None = None
    for start in range(0, len(pending), batch_limit):
        group = pending[start : start + batch_limit]
        texts = [item.embed_text for _, item, _ in group]
        result = gateway.call(
            "embed",
            {
                "model": model,
                "input": texts,
                "input_type": "passage",
                "modality": "text",
                "encoding_format": "float",
                "truncate": "NONE",
            },
        )
        if not result.ok:
            error = _error_text(result)
            for row, item, _digest in group:
                repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=error)
                errors.append({"chunk_id": item.chunk_id, "error": error})
            continue
        body = result.body or {}
        resp_model = body.get("model")
        if resp_model != model:
            error = (
                f"response model {resp_model!r} differs from requested {model!r}; "
                "vector never cached or returned"
            )
            for row, item, _digest in group:
                repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=error)
                errors.append({"chunk_id": item.chunk_id, "error": error})
            continue
        data = body.get("data") or []
        vectors_by_index = {int(entry["index"]): entry["embedding"] for entry in data}
        if sorted(vectors_by_index) != list(range(len(texts))):
            error = "malformed embed response: data indices do not cover the batch"
            for row, item, _digest in group:
                repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=error)
                errors.append({"chunk_id": item.chunk_id, "error": error})
            continue
        for position, (row, item, digest) in enumerate(group):
            vector = [float(value) for value in vectors_by_index[position]]
            dim = len(vector)
            if expected_dim is None:
                expected_dim = dim  # first real response defines the dimension (D-P0-03)
            elif dim != expected_dim:
                raise DimensionMismatchError(
                    f"vector width {dim} disagrees with the first response width {expected_dim}"
                )
            ref = _vector_ref(model, digest, document_id, item.chunk_id)
            try:
                repo.put_cached_vector(
                    text_sha256=digest, model=model, vector_dim=dim, vector_ref=ref, vector=vector,
                )
            except EmbedCacheCollisionError as exc:
                repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=str(exc))
                errors.append({"chunk_id": item.chunk_id, "error": str(exc)})
                continue
            except Exception as exc:  # vector-store transaction failure: auditable, resumable
                repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error=str(exc))
                errors.append({"chunk_id": item.chunk_id, "error": str(exc)})
                continue
            repo.set_chunk_embed_result(
                chunk_pk=row.id, status="embedded", embed_sha256=digest, embed_model=model,
                vector_dim=dim, vector_ref=ref,
            )
            embedded += 1

    failed = len(errors)
    summary: dict[str, Any] = {
        "document_id": document_id,
        "chunks_total": len(stored),
        "embedded": embedded,
        "cache_hits": cache_hits,
        "failed": failed,
        "errors": errors,
    }
    if failed:
        repo.set_document_status(
            document_id=document_id,
            status="failed",
            error=f"{failed} chunk(s) failed embedding: " + "; ".join(e["error"] for e in errors[:3]),
        )
    # On full success the document stays 'embedding': P2-T07 advances it to
    # 'indexed' once vectors land in the selected store (D-P0-03).
    return summary


def plan_chunk_inputs(
    *, repo, document_id: int, config: Any = None
) -> tuple[list[EmbedChunkInput], list[tuple[str, str]]]:
    """Chunk a document's persisted blocks into embed inputs (P2-T08).

    Text blocks go through the deterministic P2 chunker with section paths;
    Table blocks through ``chunk_table`` (one chunk per part, rendered HTML,
    header repeated in every split part) and Chart blocks through
    ``chunk_chart``. Returns ``(items, continuation_links)`` where each link
    is ``(chunk_id, from_chunk_id)`` for a table-part continuation that can
    only be resolved to persisted primary keys after the upsert.
    """

    from packages.chunking.block_chunker import chunk_blocks
    from packages.chunking.charts import chunk_chart
    from packages.chunking.models import ChunkingConfig, ParsedBlock
    from packages.chunking.sections import apply_section_paths, section_paths
    from packages.chunking.tables import chunk_table
    from packages.chunking.tokenizer import get_counter

    rows = repo.list_document_blocks(document_id=document_id)
    blocks = [
        ParsedBlock(
            block_id=row[0], page_id=row[1], page_no=row[2], order_idx=row[3],
            class_=row[4], text=row[5], html=row[6],
            bbox_norm=row[7], bbox_px=row[8], bbox_pdf=row[9],
        )
        for row in rows
    ]
    if config is None:
        config = ChunkingConfig(counter=get_counter(_chunking_assets_dir()))
    result = chunk_blocks(blocks, config)
    with_paths = apply_section_paths(result.chunks, blocks)
    paths = section_paths(blocks)
    items: list[EmbedChunkInput] = []
    for chunk in with_paths:
        items.append(
            EmbedChunkInput(
                chunk_id=chunk.chunk_id,
                text=chunk.text,
                embed_text=chunk.embed_text or chunk.text,
                token_count=chunk.token_count,
                block_ids=list(chunk.block_ids),
                page_start=min(chunk.page_nos),
                page_end=max(chunk.page_nos),
                section_path=paths.get(chunk.block_ids[0], "") or None,
            )
        )

    def _prefixed(path: str, body: str) -> str:
        # Same rule as sections.apply_section_paths: prefix embed_text only,
        # never duplicate a path the body already starts with.
        if path and not body.startswith(path):
            return f"{path}\n\n{body}"
        return body

    links: list[tuple[str, str]] = []
    for block in result.structured:
        path = paths.get(block.block_id, "")
        if block.class_ == "Table":
            table = chunk_table(block)
            previous_id: str | None = None
            for part in table.parts:
                items.append(
                    EmbedChunkInput(
                        chunk_id=part.part_id,
                        text=part.flat_text,
                        embed_text=_prefixed(path, part.flat_text),
                        token_count=part.token_count,
                        block_ids=[block.block_id],
                        page_start=block.page_no,
                        page_end=block.page_no,
                        chunk_type="table",
                        section_path=path or None,
                        html=part.html,
                    )
                )
                if previous_id is not None:
                    links.append((part.part_id, previous_id))
                previous_id = part.part_id
        elif block.class_ == "Chart":
            chart = chunk_chart(block)
            items.append(
                EmbedChunkInput(
                    chunk_id=f"chart-{block.block_id}",
                    text=chart.text,
                    embed_text=_prefixed(path, chart.text),
                    token_count=chart.token_count,
                    block_ids=[block.block_id],
                    page_start=block.page_no,
                    page_end=block.page_no,
                    chunk_type="chart",
                    section_path=path or None,
                )
            )
    return items, links


def chunk_inputs_for_document(*, repo, document_id: int, config: Any = None) -> list[EmbedChunkInput]:
    """Embed inputs for a document's blocks (text + table + chart chunks)."""

    items, _links = plan_chunk_inputs(repo=repo, document_id=document_id, config=config)
    return items


def _chunking_assets_dir() -> str | None:
    """Tokenizer assets directory from the frozen chunking config, if present."""

    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[3] / "config" / "chunking.yaml"
    if not path.is_file():
        return None
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    assets = (raw.get("counting") or {}).get("tokenizer_assets_dir")
    return str(assets) if assets else None


def register_tasks(celery_app) -> None:
    """Register the embedding task on a Celery app (eager in tests)."""

    @celery_app.task(name="apps.worker.tasks.embed.embed_document")
    def embed_document(document_id: int) -> dict[str, Any]:
        import os

        from apps.api.config import load_settings
        from apps.api.nim_gateway.local_embed import (
            LOCAL_EMBED_MODEL,
            EmbedRoutingGateway,
            LocalEmbedGateway,
        )
        from apps.api.nim_gateway.resilience import HostedCallGateway
        from apps.api.nim_gateway.transport import HttpxSender
        from apps.api.repositories.chunks import PsycopgChunkRepository

        settings = load_settings()
        repo = PsycopgChunkRepository(os.environ["DATABASE_URL"])
        secrets = (settings.nim_api_key,) if settings.nim_api_key else ()
        with HttpxSender(settings) as sender, LocalEmbedGateway() as local_embed:
            # Embed routes to the local NVFP4 vLLM endpoint (hosted embed
            # withdrawn, DECISION.md embed-local record); other roles stay
            # hosted through the sender.
            gateway = EmbedRoutingGateway(
                hosted=HostedCallGateway(sender, secrets=secrets),
                local_embed=local_embed,
            )
            items = chunk_inputs_for_document(repo=repo, document_id=document_id)
            # Cache identity + embed_model provenance say "local": vectors
            # produced by the NVFP4 endpoint must never masquerade as the
            # withdrawn hosted model's (D-F09 cache keying).
            return run_embedding(
                repo=repo, gateway=gateway, document_id=document_id, items=items,
                model=LOCAL_EMBED_MODEL,
            )


__all__ = [
    "DimensionMismatchError",
    "EmbedChunkInput",
    "chunk_inputs_for_document",
    "normalize_embed_text",
    "plan_batches",
    "plan_chunk_inputs",
    "register_tasks",
    "run_embedding",
    "sha256_text",
    "vector_ref_for",
]