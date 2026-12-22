"""Rerank of merged candidates through the measured route (P3-T03, FR-RET-4).

The request body follows the contract measured in P0-T05/P0-T08 and frozen in
``config/models.yaml`` (model, ``query.text``, ``passages[].text``,
``truncate: NONE``); the response ``rankings`` are validated strictly — an
observed model, when supplied, must match (the live rerank route has been
measured not to echo it), indices must be unique and cover every input, and
logits must be non-increasing. The rerank role has no named fallback (D-F10),
so any failure raises ``RetrievalError`` instead of silently degrading.

The frozen product semantics are 30 merged candidates in, 8 out; an empty
fused list spends zero hosted calls. ``build_query_trace`` persists every
ranking stage — dense/lexical ranks and scores, the RRF score/rank, rerank
input/output rank and score, model IDs, and latency — for the query trace.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from apps.api.services.retrieval import RetrievalError, RetrievalResult
from apps.api.services.retrieval.rrf import RRF_CANDIDATES_TOP_K, RRF_K, FusedCandidate

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# D-F06 frozen product semantics; config agreement is tested, not assumed.
RERANK_OUTPUT_TOP_K = 8


@dataclass(frozen=True)
class RerankedCandidate:
    """A fused candidate with its rerank output rank/score appended."""

    chunk_id: str
    document_id: int
    collection_id: int
    dense_rank: int | None
    dense_score: float | None
    lexical_rank: int | None
    lexical_score: float | None
    rrf_rank: int
    rrf_score: float
    rerank_rank: int
    rerank_score: float
    page_start: int | None
    page_end: int | None
    section_path: str | None
    chunk_type: str | None


@dataclass(frozen=True)
class RerankOutcome:
    """Rerank results plus the facts the query trace needs.

    ``served_model`` is the identity that actually served the call when the
    gateway reports one (the local NVFP4 adapter pins its served name); it is
    ``None`` for responses that do not carry the field (the hosted route has
    been measured not to echo a model at all). Additive since 2026-12-21.
    """

    candidates: list[RerankedCandidate]
    model: str
    latency_ms: float
    gateway_calls: int
    input_count: int
    served_model: str | None = None


def load_rerank_request(models_path: Path | str = DEFAULT_MODELS_PATH) -> dict[str, Any]:
    """Frozen rerank request fields: model plus the measured truncate flag."""
    try:
        raw = yaml.safe_load(Path(models_path).read_text(encoding="utf-8")) or {}
        rerank = raw["rerank"]
        return {
            "model": str(rerank["model"]),
            "truncate": str(rerank["request"]["truncate"]),
        }
    except (OSError, KeyError, TypeError, yaml.YAMLError) as exc:
        raise RetrievalError(f"cannot load frozen rerank request: {exc}") from exc


def build_rerank_body(
    query: str, texts: Sequence[str], *, models_path: Path | str = DEFAULT_MODELS_PATH
) -> dict[str, Any]:
    """Request body per the measured P0 contract (roles.build_rerank_request shape)."""
    frozen = load_rerank_request(models_path)
    return {
        "model": frozen["model"],
        "query": {"text": query},
        "passages": [{"text": text} for text in texts],
        "truncate": frozen["truncate"],
    }


def _validate_rankings(body: Any, expected_count: int, *, expected_model: str) -> list[dict[str, Any]]:
    if not isinstance(body, dict):
        raise RetrievalError("rerank response body must be an object")
    observed = body.get("model")
    if observed is not None and observed != expected_model:
        raise RetrievalError("rerank response model differs from the approved contract")
    rankings = body.get("rankings")
    if not isinstance(rankings, list):
        raise RetrievalError("rerank response is missing a rankings list")
    if len(rankings) != expected_count:
        raise RetrievalError(f"rankings must contain exactly {expected_count} results")
    seen: set[int] = set()
    previous: float | None = None
    ordered: list[dict[str, Any]] = []
    for position, entry in enumerate(rankings):
        if not isinstance(entry, dict):
            raise RetrievalError(f"rankings[{position}] must be an object")
        index = entry.get("index")
        logit = entry.get("logit")
        if type(index) is not int or not 0 <= index < expected_count:
            raise RetrievalError(f"rankings[{position}].index is not an original input index")
        if index in seen:
            raise RetrievalError(f"rankings[{position}].index duplicates an earlier index")
        if not isinstance(logit, (int, float)) or isinstance(logit, bool):
            raise RetrievalError(f"rankings[{position}].logit is not a number")
        logit = float(logit)
        if previous is not None and logit > previous:
            raise RetrievalError("rankings must use non-increasing logit order")
        seen.add(index)
        previous = logit
        ordered.append({"index": index, "logit": logit})
    if seen != set(range(expected_count)):
        raise RetrievalError("ranking indices must cover every original input index")
    return ordered


def rerank_candidates(
    query: str,
    *,
    gateway: Any,
    fused: Sequence[FusedCandidate],
    texts: Sequence[str],
    limit: int = RERANK_OUTPUT_TOP_K,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> RerankOutcome:
    """Rerank merged candidates and keep the top ``limit`` (frozen: 8).

    An empty fused list short-circuits to zero hosted calls. More than the
    frozen ``candidates_top_k`` (30) exceeds the product contract and is
    rejected before any call is spent.
    """
    if not fused:
        return RerankOutcome(candidates=[], model=load_rerank_request(models_path)["model"],
                             latency_ms=0.0, gateway_calls=0, input_count=0)
    if len(fused) > RRF_CANDIDATES_TOP_K:
        raise RetrievalError(
            f"rerank accepts at most {RRF_CANDIDATES_TOP_K} merged candidates "
            f"(got {len(fused)})"
        )
    if len(texts) != len(fused):
        raise ValueError("texts must align one-to-one with fused candidates")

    body = build_rerank_body(query, texts, models_path=models_path)
    result = gateway.call("rerank", body)
    if not getattr(result, "ok", False):
        error = getattr(result, "error", None) or {}
        raise RetrievalError(f"rerank gateway call failed: {error.get('kind', 'unknown')}: {error.get('message', '')}")
    try:
        rankings = _validate_rankings(result.body, len(fused), expected_model=body["model"])
    except RetrievalError:
        raise
    candidates = [
        RerankedCandidate(
            chunk_id=fused[entry["index"]].chunk_id,
            document_id=fused[entry["index"]].document_id,
            collection_id=fused[entry["index"]].collection_id,
            dense_rank=fused[entry["index"]].dense_rank,
            dense_score=fused[entry["index"]].dense_score,
            lexical_rank=fused[entry["index"]].lexical_rank,
            lexical_score=fused[entry["index"]].lexical_score,
            rrf_rank=fused[entry["index"]].rrf_rank,
            rrf_score=fused[entry["index"]].rrf_score,
            rerank_rank=position,
            rerank_score=entry["logit"],
            page_start=fused[entry["index"]].page_start,
            page_end=fused[entry["index"]].page_end,
            section_path=fused[entry["index"]].section_path,
            chunk_type=fused[entry["index"]].chunk_type,
        )
        for position, entry in enumerate(rankings[:limit], start=1)
    ]
    return RerankOutcome(
        candidates=candidates,
        model=body["model"],
        latency_ms=float(getattr(result, "latency_ms", 0.0) or 0.0),
        gateway_calls=1,
        input_count=len(fused),
        served_model=(
            result.body.get("served_model") if isinstance(result.body, dict) else None
        ),
    )


def build_query_trace(
    retrieval: RetrievalResult,
    fused: Sequence[FusedCandidate],
    outcome: RerankOutcome,
) -> dict[str, Any]:
    """Merge the P3-T02 retrieval trace with the fusion and rerank stages."""
    trace: dict[str, Any] = dict(retrieval.trace)
    trace.update(
        {
            "rrf_k": RRF_K,
            "fused_count": len(fused),
            "candidates_top_k": RRF_CANDIDATES_TOP_K,
            "rerank_model": outcome.model,
            "rerank_served_model": outcome.served_model,
            "rerank_input_count": outcome.input_count,
            "rerank_output_top_k": RERANK_OUTPUT_TOP_K,
            "rerank_latency_ms": outcome.latency_ms,
            "rerank_gateway_calls": outcome.gateway_calls,
            "total_gateway_calls": int(trace.get("gateway_calls", 0)) + outcome.gateway_calls,
        }
    )
    return trace


__all__ = [
    "DEFAULT_MODELS_PATH",
    "RERANK_OUTPUT_TOP_K",
    "RerankedCandidate",
    "RerankOutcome",
    "build_query_trace",
    "build_rerank_body",
    "load_rerank_request",
    "rerank_candidates",
]