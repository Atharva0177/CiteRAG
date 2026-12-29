"""Dense retrieval: query embedding through the gateway + scoped top-40 search.

The standalone query is embedded ONLY through the injected gateway
(P2-T05 HostedCallGateway shape: ``call(role, body)``), with the measured
query-input flags frozen in ``config/models.yaml`` embed.request
(``input_type: query``, ``truncate: NONE``, D-P0-04). The vector search is
scoped by collection_id and an optional doc_ids subset via
``store.search_scoped`` — a search can never leave the selected scope.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
from apps.api.services.retrieval import DENSE_TOP_K, RetrievalCandidate, RetrievalError

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# The query-input flags are read from the frozen config, never guessed here.
_EMBED_FLAG_KEYS = ("input_type", "modality", "encoding_format", "truncate")


def load_embed_request(models_path: Path | str = DEFAULT_MODELS_PATH) -> dict[str, Any]:
    """Frozen embed request template: model + measured input flags."""
    try:
        raw = yaml.safe_load(Path(models_path).read_text(encoding="utf-8"))
        request = raw["embed"]["request"]
        # Model identity is the locally served NVFP4 embed model (the hosted
        # endpoint was withdrawn; DECISION.md embed-local record). The request
        # flags stay frozen in config/models.yaml and are ignored by the
        # local adapter except input_type.
        return {"model": LOCAL_EMBED_MODEL, **{key: request[key] for key in _EMBED_FLAG_KEYS}}
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise RetrievalError(f"cannot load embed request flags from {models_path}: {exc}") from exc


def embed_query(query: str, *, gateway: Any, models_path: Path | str = DEFAULT_MODELS_PATH) -> list[float]:
    """Embed one standalone query through the gateway; validate the response."""
    if not query.strip():
        raise ValueError("cannot embed an empty query")
    body = load_embed_request(models_path)
    body["input"] = [query]
    result = gateway.call("embed", body)
    if not result.ok:
        kind = "gateway_failure"
        if isinstance(result.error, dict):
            kind = str(result.error.get("kind") or kind)
        raise RetrievalError(f"query embed failed: {kind}")
    payload = result.body
    if not isinstance(payload, dict) or payload.get("model") != body["model"]:
        raise RetrievalError("embed response model differs from the requested embed model")
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise RetrievalError("malformed embed response: no data entries")
    entry = data[0]
    if not isinstance(entry, dict) or entry.get("index") != 0:
        raise RetrievalError("malformed embed response: data[0] does not carry index 0")
    embedding = entry.get("embedding")
    if not isinstance(embedding, list) or not embedding:
        raise RetrievalError("malformed embed response: empty embedding")
    return [float(value) for value in embedding]


def dense_candidates(
    query: str,
    *,
    gateway: Any,
    store: Any,
    collection: str,
    collection_id: int,
    doc_ids: Sequence[int] | None = None,
    limit: int = DENSE_TOP_K,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> list[RetrievalCandidate]:
    """Embed the query, search the scoped vector store, rank deterministically.

    Ties break by chunk_id so the ranking is stable across runs; every
    candidate carries the full FR-IDX-2 provenance from its payload.
    """
    vector = embed_query(query, gateway=gateway, models_path=models_path)
    hits = store.search_scoped(
        collection, vector=vector, collection_id=collection_id, doc_ids=doc_ids, limit=limit
    )
    ordered = sorted(hits, key=lambda hit: (-hit.score, hit.payload.chunk_id))
    return [
        RetrievalCandidate(
            chunk_id=hit.payload.chunk_id,
            document_id=hit.payload.doc_id,
            collection_id=hit.payload.collection_id,
            dense_rank=rank,
            dense_score=hit.score,
            page_start=hit.payload.page_start,
            page_end=hit.payload.page_end,
            section_path=hit.payload.section_path,
            chunk_type=hit.payload.chunk_type,
        )
        for rank, hit in enumerate(ordered[:limit], start=1)
    ]


__all__ = ["DEFAULT_MODELS_PATH", "dense_candidates", "embed_query", "load_embed_request"]