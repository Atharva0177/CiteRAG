"""Strict loaders for the frozen P0 config files (config/models.yaml, config/retrieval.yaml)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_CHAR_LIMIT,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
)

DEFAULT_MODELS_PATH = Path("config/models.yaml")
DEFAULT_RETRIEVAL_PATH = Path("config/retrieval.yaml")
ROLE_NAMES = ("rewrite", "answer", "verify")


class ModelConfigError(ValueError):
    """Raised when a frozen config file is missing, malformed, or inconsistent with measured constants."""


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ModelConfigError(f"{label} must be a mapping")
    return value


def _load(path: Path, allowed_keys: set[str]) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ModelConfigError(f"Cannot load {path}: {exc}") from exc
    raw = _mapping(raw, str(path))
    if raw.get("schema_version") != 1:
        raise ModelConfigError(f"{path} requires schema_version: 1")
    unknown = set(raw) - allowed_keys - {"schema_version"}
    if unknown:
        raise ModelConfigError(f"{path} has unknown keys: {sorted(unknown)}")
    return raw


@dataclass(frozen=True)
class FrozenModels:
    vector_store: str
    vector_dimension: int
    safe_max_chars: int
    raw: dict[str, Any]


@dataclass(frozen=True)
class FrozenRetrieval:
    candidates_top_k: int
    rerank_output_top_k: int
    embed_batch_size: int
    safe_max_chars_per_input: int
    context_token_budget: int
    abstention_threshold: float | None  # None = explicitly unset (D-P5-01 pre-P5 state)
    abstention_threshold_version: str | None  # pin travels with the threshold (P5-T03)
    raw: dict[str, Any]


def load_models(path: str | Path = DEFAULT_MODELS_PATH) -> FrozenModels:
    raw = _load(
        Path(path),
        {"frozen_at", "frozen_by", "vector_store", "embed", "rerank", "roles", "gateway", "privacy"},
    )
    store = _mapping(raw["vector_store"], "vector_store")
    if store.get("selected") != "qdrant":
        raise ModelConfigError("vector_store.selected must be qdrant (4096 dims exceed pgvector caps)")
    dimension = store.get("vector_dimension")
    if dimension != NATIVE_EMBED_DIMENSION:
        raise ModelConfigError(
            f"vector_dimension {dimension!r} contradicts measured {NATIVE_EMBED_DIMENSION} (P0-T05)"
        )
    embed = _mapping(raw["embed"], "embed")
    measured = _mapping(embed.get("measured"), "embed.measured")
    cap = measured.get("per_input_char_cap")
    if cap != HOSTED_INPUT_CHAR_LIMIT:
        raise ModelConfigError(f"embed per_input_char_cap {cap!r} contradicts measured {HOSTED_INPUT_CHAR_LIMIT}")
    safe_max = int(measured.get("safe_max_chars", 0))
    if not 0 < safe_max < HOSTED_INPUT_CHAR_LIMIT:
        raise ModelConfigError("embed safe_max_chars must sit strictly below the observed char cap")
    gateway = _mapping(raw["gateway"], "gateway")
    interval = gateway.get("min_start_interval_seconds")
    if interval is None or float(interval) < MIN_LIVE_START_INTERVAL_SECONDS:
        raise ModelConfigError("gateway min_start_interval_seconds must be >= measured pacing floor")
    bucket = _mapping(gateway.get("token_bucket"), "gateway.token_bucket")
    if int(bucket.get("capacity", 0)) < 1:
        raise ModelConfigError("gateway token bucket capacity must be positive")
    privacy = _mapping(raw["privacy"], "privacy")
    if privacy.get("confidential_hosted_indexing") != "blocked":
        raise ModelConfigError("privacy.confidential_hosted_indexing must remain blocked")
    roles = _mapping(raw["roles"], "roles")
    if set(roles) != set(ROLE_NAMES):
        raise ModelConfigError(f"roles must be exactly {sorted(ROLE_NAMES)}")
    for role, spec in roles.items():
        spec = _mapping(spec, f"roles.{role}")
        if spec.get("status") != "active":
            raise ModelConfigError(f"roles.{role}.status must be active")
        if not spec.get("model") or not spec.get("url", "").startswith("https://"):
            raise ModelConfigError(f"roles.{role} needs model and https url")
    return FrozenModels(
        vector_store=str(store["selected"]),
        vector_dimension=int(dimension),
        safe_max_chars=safe_max,
        raw=raw,
    )


def load_retrieval(path: str | Path = DEFAULT_RETRIEVAL_PATH) -> FrozenRetrieval:
    raw = _load(
        Path(path),
        {"frozen_at", "frozen_by", "retrieval", "chunking", "quality_probe"},
    )
    retrieval = _mapping(raw["retrieval"], "retrieval")
    top_k = int(retrieval.get("candidates_top_k", 0))
    out_k = int(retrieval.get("rerank_output_top_k", 0))
    if not 0 < out_k < top_k:
        raise ModelConfigError("retrieval top-k must satisfy 0 < rerank_output < candidates")
    rerank_capacity = str(retrieval.get("rerank_candidate_capacity_observed", ""))
    if top_k > 31 or not rerank_capacity:
        raise ModelConfigError("candidates_top_k must fit observed rerank capacity (>=31)")
    chunking = _mapping(raw["chunking"], "chunking")
    safe_chars = int(chunking.get("safe_max_chars_per_input", 0))
    hard_cap = int(chunking.get("hard_cap_chars_observed", 0))
    if hard_cap != HOSTED_INPUT_CHAR_LIMIT or not 0 < safe_chars < hard_cap:
        raise ModelConfigError("chunking char limits must match measured cap with a safe margin below it")
    if int(retrieval.get("embed_batch_size", 0)) < 1:
        raise ModelConfigError("embed_batch_size must be positive")
    context_budget = int(retrieval.get("context_token_budget", 0))
    if context_budget < 1:
        raise ModelConfigError("context_token_budget must be positive")
    raw_threshold = retrieval.get("abstention_threshold")
    if raw_threshold is None:
        abstention_threshold: float | None = None
    elif (isinstance(raw_threshold, bool)
          or not isinstance(raw_threshold, (int, float))
          or not math.isfinite(raw_threshold)):
        raise ModelConfigError("abstention_threshold must be null or a finite number (D-P5-01)")
    else:
        abstention_threshold = float(raw_threshold)
    raw_version = retrieval.get("abstention_threshold_version")
    if abstention_threshold is None:
        if raw_version is not None:
            raise ModelConfigError(
                "abstention_threshold_version requires an abstention_threshold (P5-T03)"
            )
        abstention_threshold_version: str | None = None
    else:
        if not isinstance(raw_version, str) or not raw_version.strip():
            raise ModelConfigError(
                "abstention_threshold_version must be a non-empty string when "
                "abstention_threshold is set (P5-T03, D-P5-01)"
            )
        abstention_threshold_version = raw_version.strip()
    return FrozenRetrieval(
        candidates_top_k=top_k,
        rerank_output_top_k=out_k,
        embed_batch_size=int(retrieval.get("embed_batch_size", 0)),
        safe_max_chars_per_input=safe_chars,
        context_token_budget=context_budget,
        abstention_threshold=abstention_threshold,
        abstention_threshold_version=abstention_threshold_version,
        raw=raw,
    )


def hosted_call_budget() -> int:
    return MAX_HOSTED_CALLS
