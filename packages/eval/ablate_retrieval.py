"""P3-T08 retrieval ablation harness: run the frozen pipeline under stage toggles.

D-F06 freezes the production pipeline (dense top-40 + lexical top-40 -> RRF
k=60 cap 30 -> rerank 30->8). D-F11 requires baseline ablations — *no rerank*
and *no hybrid* (single-retriever) — "with otherwise identical data/config" so
a metric drop can be attributed to one stage. This harness runs the frozen
retrieval stack with per-config stage toggles and writes trace JSONL the P3-T07
metrics (:mod:`packages.eval.retrieval_metrics`) consume unchanged.

Design notes:

- **Ablations are evaluation configurations, not product changes.** The
  production service always runs dense + lexical + RRF + rerank. ``no_hybrid_*``
  configs disable one retriever and feed the surviving list through the same
  ``rrf_fuse`` (with an empty opposite side) so the fused list, and therefore
  the rerank input, stays well-formed.
- **Quota is planned before it is spent.** ``plan_gateway_calls`` counts the
  batched query-embed calls (shared across configs) plus one rerank call per
  item per reranking config; ``check_quota`` refuses to run over budget. The
  harness never contacts a gateway on its own — the caller injects one.
- **Rerank passages come from stored chunk texts.** Every fused candidate must
  resolve to a text *before* any hosted call is spent, so a missing text fails
  fast instead of burning a rerank request.

All computation here is pure given the injected dependencies; the offline test
suite drives it with fakes and spends nothing.
"""
from __future__ import annotations

import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.services.retrieval import DENSE_TOP_K, LEXICAL_TOP_K, RetrievalCandidate, RetrievalError
from apps.api.services.retrieval.dense import DEFAULT_MODELS_PATH, embed_query, load_embed_request
from apps.api.services.retrieval.lexical import lexical_candidates
from apps.api.services.retrieval.rerank import RERANK_OUTPUT_TOP_K, rerank_candidates
from apps.api.services.retrieval.rrf import RRF_CANDIDATES_TOP_K, rrf_fuse
from packages.eval.retrieval_metrics import DEFAULT_K, compute_metrics


class QuotaError(RuntimeError):
    """The planned hosted-call count exceeds the approved budget."""


# --------------------------------------------------------------------------
# Stage configurations (D-F11 ablations)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class StageConfig:
    """One evaluation configuration: which frozen stages run."""

    name: str
    dense: bool
    lexical: bool
    fuse: bool
    rerank: bool
    rerank_output_top_k: int = RERANK_OUTPUT_TOP_K


CONFIGS: dict[str, StageConfig] = {
    # Frozen production pipeline (D-F06): dense + lexical + RRF + rerank.
    "baseline": StageConfig("baseline", dense=True, lexical=True, fuse=True, rerank=True),
    # Drop the rerank stage; keep the fused order as the final ranking.
    "no_rerank": StageConfig("no_rerank", dense=True, lexical=True, fuse=True, rerank=False),
    # Dense-only single retriever (no hybrid fusion); rerank still runs.
    "no_hybrid_dense": StageConfig("no_hybrid_dense", dense=True, lexical=False, fuse=False, rerank=True),
    # Lexical-only single retriever (no hybrid fusion); rerank still runs.
    "no_hybrid_lexical": StageConfig("no_hybrid_lexical", dense=False, lexical=True, fuse=False, rerank=True),
}


# --------------------------------------------------------------------------
# Injected dependencies + per-query result
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class PipelineDeps:
    """The injected collaborators a :func:`run_query` needs (never global).

    ``gateway`` is the hosted-call gateway (``call(role, body)``); ``store`` is
    the scoped vector store; ``lexical_repo`` and ``scope_repo`` are the
    PostgreSQL repositories. ``chunk_texts`` maps ``(document_id, chunk_id)`` to
    the stored chunk text the rerank stage consumes.
    """

    gateway: Any
    store: Any
    lexical_repo: Any
    scope_repo: Any
    collection_id: int
    collection_name: str
    chunk_texts: Mapping[tuple[int, str], str]


@dataclass(frozen=True)
class QueryRun:
    """Everything one query produced under one config, for trace + diagnosis."""

    query: str
    config: str
    doc_ids: list[int]
    dense: list[RetrievalCandidate]
    lexical: list[RetrievalCandidate]
    fused: list[Any]  # list[FusedCandidate]
    final: list[dict[str, Any]]  # serialized final ranking (rerank or fused order)
    stage_ms: dict[str, float]
    gateway_calls: int
    empty_scope: bool
    trace: dict[str, Any]


@dataclass(frozen=True)
class ConfigRunResult:
    """Aggregate result of running one config over the whole gold set."""

    config: str
    traces_by_item: dict[str, list[dict[str, Any]]]
    report: Any  # MetricsReport
    gateway_calls: int
    # Per-item QueryRun objects (stage membership) for error diagnosis.
    runs_by_item: dict[str, QueryRun] = field(default_factory=dict)


# --------------------------------------------------------------------------
# Single-query execution
# --------------------------------------------------------------------------


def _dense_candidates_from_vector(
    vector: Sequence[float], *, store: Any, collection: str, collection_id: int, doc_ids: Sequence[int], limit: int
) -> list[RetrievalCandidate]:
    """Scoped dense search + deterministic ordering for an already-embedded query.

    Mirrors :func:`apps.api.services.retrieval.dense.dense_candidates` minus the
    embed step, so a shared query vector can be reused across configs.
    """
    hits = store.search_scoped(
        collection, vector=list(vector), collection_id=collection_id, doc_ids=doc_ids, limit=limit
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


def run_query(
    query: str,
    *,
    config: StageConfig,
    deps: PipelineDeps,
    query_vector: Sequence[float] | None = None,
    doc_ids: Sequence[int] | None = None,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> QueryRun:
    """Run one query through the frozen pipeline under ``config``.

    An empty effective scope (no indexed documents in range) short-circuits to
    zero hosted calls. A reranking config resolves every fused candidate's text
    *before* spending a rerank call, so a missing text raises first.
    """
    stage_ms = {"embed": 0.0, "dense_search": 0.0, "lexical": 0.0, "fuse": 0.0, "rerank": 0.0}
    gateway_calls = 0

    indexed = [int(value) for value in deps.scope_repo.list_indexed_document_ids(collection_id=deps.collection_id)]
    indexed_set = set(indexed)
    if doc_ids is not None:
        effective = [int(value) for value in doc_ids if int(value) in indexed_set]
    else:
        effective = sorted(indexed_set)

    trace: dict[str, Any] = {
        "collection_id": deps.collection_id,
        "collection_name": deps.collection_name,
        "doc_ids": effective,
        "embed_model": EXPECTED_MODELS["embed"],
        "config": config.name,
        "dense_top_k": DENSE_TOP_K,
        "lexical_top_k": LEXICAL_TOP_K,
        "gateway_calls": 0,
    }

    if not effective:
        trace["empty_scope"] = True
        return QueryRun(
            query=query,
            config=config.name,
            doc_ids=effective,
            dense=[],
            lexical=[],
            fused=[],
            final=[],
            stage_ms=stage_ms,
            gateway_calls=0,
            empty_scope=True,
            trace=trace,
        )

    dense: list[RetrievalCandidate] = []
    if config.dense:
        if query_vector is None:
            started = time.perf_counter()
            vector = embed_query(query, gateway=deps.gateway, models_path=models_path)
            stage_ms["embed"] = (time.perf_counter() - started) * 1000.0
            gateway_calls += 1
        else:
            vector = list(query_vector)
        started = time.perf_counter()
        dense = _dense_candidates_from_vector(
            vector,
            store=deps.store,
            collection=deps.collection_name,
            collection_id=deps.collection_id,
            doc_ids=effective,
            limit=DENSE_TOP_K,
        )
        stage_ms["dense_search"] = (time.perf_counter() - started) * 1000.0

    lexical: list[RetrievalCandidate] = []
    if config.lexical:
        started = time.perf_counter()
        lexical = lexical_candidates(
            query, repo=deps.lexical_repo, collection_id=deps.collection_id, doc_ids=effective, limit=LEXICAL_TOP_K
        )
        stage_ms["lexical"] = (time.perf_counter() - started) * 1000.0

    started = time.perf_counter()
    if config.fuse:
        fused = rrf_fuse(dense, lexical, limit=RRF_CANDIDATES_TOP_K)
    elif config.dense:
        # Dense-only ablation: the surviving list is the dense side of the fusion.
        fused = rrf_fuse(dense, [], limit=RRF_CANDIDATES_TOP_K)
    else:
        # Lexical-only ablation: it is the *lexical* side (its candidates carry
        # lexical_rank, not dense_rank, so the side must match or RRF skips them).
        fused = rrf_fuse([], lexical, limit=RRF_CANDIDATES_TOP_K)
    stage_ms["fuse"] = (time.perf_counter() - started) * 1000.0

    final: list[dict[str, Any]] = []
    if config.rerank:
        texts: list[str] = []
        for candidate in fused:
            key = (candidate.document_id, candidate.chunk_id)
            if key not in deps.chunk_texts:
                # Fail before any hosted call is spent (D-F11 quota discipline).
                raise RetrievalError(f"missing chunk text for rerank: document_id={key[0]} chunk_id={key[1]}")
            texts.append(deps.chunk_texts[key])
        started = time.perf_counter()
        outcome = rerank_candidates(
            query,
            gateway=deps.gateway,
            fused=fused,
            texts=texts,
            limit=config.rerank_output_top_k,
            models_path=models_path,
        )
        stage_ms["rerank"] = (time.perf_counter() - started) * 1000.0
        gateway_calls += outcome.gateway_calls
        final = [asdict(candidate) for candidate in outcome.candidates]
        trace["rerank_model"] = outcome.model
        trace["rerank_input_count"] = outcome.input_count
        trace["rerank_latency_ms"] = outcome.latency_ms
    else:
        final = [asdict(candidate) for candidate in fused[: config.rerank_output_top_k]]

    trace.update(
        {
            "fused_count": len(fused),
            "candidates_top_k": RRF_CANDIDATES_TOP_K,
            "final_count": len(final),
            "empty_scope": False,
            "gateway_calls": gateway_calls,
        }
    )
    return QueryRun(
        query=query,
        config=config.name,
        doc_ids=effective,
        dense=dense,
        lexical=lexical,
        fused=fused,
        final=final,
        stage_ms=stage_ms,
        gateway_calls=gateway_calls,
        empty_scope=False,
        trace=trace,
    )


# --------------------------------------------------------------------------
# Batched query embedding (shared across configs)
# --------------------------------------------------------------------------


def batch_embed_queries(
    queries: Sequence[str], gateway: Any, *, batch_limit: int = 32, models_path: Path | str = DEFAULT_MODELS_PATH
) -> list[list[float]]:
    """Embed queries in batches, returning vectors aligned to ``queries``.

    The frozen embed batch size (``config/retrieval.yaml`` embed_batch_size, 32)
    bounds each request. Embedding once and sharing the vectors across configs
    is what keeps the hybrid ablations from re-spending embed calls.
    """
    template = load_embed_request(models_path)
    vectors: list[list[float]] = []
    for start in range(0, len(queries), batch_limit):
        batch = list(queries[start : start + batch_limit])
        body = {**template, "input": batch}
        result = gateway.call("embed", body)
        if not getattr(result, "ok", False):
            error = getattr(result, "error", None) or {}
            raise RetrievalError(f"batch embed failed: {error.get('kind', 'unknown')}: {error.get('message', '')}")
        payload = result.body
        if not isinstance(payload, dict) or payload.get("model") != body["model"]:
            raise RetrievalError("batch embed response model differs from the requested embed model")
        data = payload.get("data")
        if not isinstance(data, list):
            raise RetrievalError("malformed batch embed response: no data entries")
        by_index: dict[int, list[float]] = {}
        for entry in data:
            if not isinstance(entry, dict) or "index" not in entry or "embedding" not in entry:
                raise RetrievalError("malformed batch embed response: data entry missing index/embedding")
            by_index[int(entry["index"])] = [float(value) for value in entry["embedding"]]
        for position in range(len(batch)):
            if position not in by_index:
                raise RetrievalError(f"malformed batch embed response: missing vector for input {position}")
            vectors.append(by_index[position])
    return vectors


# --------------------------------------------------------------------------
# Quota planning
# --------------------------------------------------------------------------


def plan_gateway_calls(config_names: Sequence[str], *, n_items: int, batch_limit: int = 32) -> dict[str, int]:
    """Count the hosted calls a full grid would spend, before any is spent.

    Query embeddings are batched once and shared across every config, so the
    embed cost is ``ceil(n_items / batch_limit)`` when at least one selected
    config embeds. Each reranking config spends one rerank call per item; the
    no-rerank config spends none.
    """
    needs_embed = any(CONFIGS[name].dense for name in config_names)
    embed_batch_calls = math.ceil(n_items / batch_limit) if needs_embed else 0
    rerank_calls = sum(1 for name in config_names if CONFIGS[name].rerank) * n_items
    return {
        "embed_batch_calls": embed_batch_calls,
        "rerank_calls": rerank_calls,
        "total_hosted_calls": embed_batch_calls + rerank_calls,
    }


def check_quota(plan: Mapping[str, int], *, max_hosted_calls: int) -> None:
    """Refuse a plan whose total exceeds the approved budget (exact budget passes)."""
    total = int(plan["total_hosted_calls"])
    if total > max_hosted_calls:
        raise QuotaError(f"planned {total} hosted calls exceeds approved budget {max_hosted_calls}")


# --------------------------------------------------------------------------
# Whole-config execution + trace output
# --------------------------------------------------------------------------


def run_config(
    config_name: str,
    gold_items: Sequence[Mapping],
    deps: PipelineDeps,
    *,
    query_vectors_by_item: Mapping[str, Sequence[float]] | None = None,
    traces_path: Path | str | None = None,
    k: int = DEFAULT_K,
) -> ConfigRunResult:
    """Run one config over every gold item, write trace JSONL, compute metrics.

    Unanswerable items are still retrieved and traced (so the trace is complete)
    but :func:`compute_metrics` excludes them from every denominator. When
    ``query_vectors_by_item`` supplies a vector for an item, the embed call is
    skipped for that item.
    """
    config = CONFIGS[config_name]
    traces_by_item: dict[str, list[dict[str, Any]]] = {}
    runs_by_item: dict[str, QueryRun] = {}
    gateway_calls = 0
    for item in gold_items:
        item_id = str(item["id"])
        query = str(item["question"])
        doc_ids = item.get("document_scope") or None
        vector = query_vectors_by_item.get(item_id) if query_vectors_by_item else None
        run = run_query(query, config=config, deps=deps, query_vector=vector, doc_ids=doc_ids)
        traces_by_item[item_id] = run.final
        runs_by_item[item_id] = run
        gateway_calls += run.gateway_calls

    if traces_path is not None:
        path = Path(traces_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for item_id, candidates in traces_by_item.items():
                handle.write(json.dumps({"item_id": item_id, "candidates": candidates}, sort_keys=True) + "\n")

    report = compute_metrics(gold_items, traces_by_item, k=k)
    return ConfigRunResult(
        config=config_name,
        traces_by_item=traces_by_item,
        report=report,
        gateway_calls=gateway_calls,
        runs_by_item=runs_by_item,
    )


__all__ = [
    "CONFIGS",
    "ConfigRunResult",
    "PipelineDeps",
    "QueryRun",
    "QuotaError",
    "StageConfig",
    "batch_embed_queries",
    "check_quota",
    "plan_gateway_calls",
    "run_config",
    "run_query",
]