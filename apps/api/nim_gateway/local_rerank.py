"""Loopback-local rerank adapter for the production rerank role.

The hosted ``nvidia/nemotron-3.5-rerank-8b`` endpoint was withdrawn by NVIDIA
(Atharva, 2026-12-20; HTTP 400 "DEGRADED function cannot be invoked", which
blocked both the P4-T08 answer-corpus re-run and the rerank-inclusive
retrieval grid). The same weights are served locally instead:
``nvidia/Nemotron-3.5-Rerank-8B-NVFP4`` (OpenMDW-1.1) under vLLM 0.34.0 on
``http://127.0.0.1:8002`` (``scripts/start_rerank.sh``, WSL2).

This adapter IS the production rerank path. It presents the same
``call(role, body) -> CallResult`` shape and NVIDIA rerank wire contract as
``HostedCallGateway`` — so ``rerank_candidates`` and the chat orchestrator
work unchanged — and translates to the local vLLM ``/rerank`` surface (JinaAI
rerank API) internally:

- ``query.text`` -> ``query`` (string); ``passages[].text`` -> ``documents``
  (list of strings). ``truncate`` is frozen ``"NONE"`` and the local server's
  default (no truncation) matches it.
- Responses are normalized from ``results[{index, relevance_score}]`` to the
  NVIDIA ``rankings[{index, logit}]`` shape, sorted non-increasing by logit,
  and echo the caller-requested model (the local server's response carries
  the local served name, which the contract validator would reject); the
  identity that actually served the call is additionally pinned as
  ``served_model`` for the query trace (2026-12-21).

Boundary invariants: loopback URL only; no Bearer key is ever sent; no
hosted quota guard or ledger (local calls spend zero quota); no retry — a
local failure surfaces as an auditable failed ``CallResult``.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any

import httpx

from apps.api.nim_gateway.resilience import CallResult

LOCAL_RERANK_URL = "http://127.0.0.1:8002/rerank"
LOCAL_RERANK_MODEL = "nemotron-3.5-rerank-8b-local"


def _reject_constant(value: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {value}")


class _SchemaMismatch(ValueError):
    pass


class LocalRerankGateway:
    """Rerank-only gateway serving the local NVFP4 vLLM endpoint."""

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        url: str = LOCAL_RERANK_URL,
        model: str = LOCAL_RERANK_MODEL,
        batch_limit: int = 32,
        timeout: float = 180.0,
    ) -> None:
        if batch_limit < 1:
            raise ValueError("batch_limit must be >= 1")
        self._url = url
        self._model = model
        self._batch_limit = batch_limit
        self._client = client or httpx.Client(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=10.0),
        )
        self._owns_client = client is None

    # -- gateway shape ------------------------------------------------------

    def call(self, role: str, body: Any) -> CallResult:
        if role != "rerank":
            raise ValueError(f"local rerank adapter only serves the rerank role, got {role!r}")
        if not isinstance(body, dict):
            return self._rejected("contract_mismatch", "rerank request body must be a mapping")
        query = body.get("query")
        if not isinstance(query, dict) or not isinstance(query.get("text"), str) or not query["text"].strip():
            return self._rejected(
                "contract_mismatch", "rerank query must be an object with a non-empty text"
            )
        passages = body.get("passages")
        if (
            not isinstance(passages, list)
            or not passages
            or not all(
                isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip()
                for item in passages
            )
        ):
            return self._rejected(
                "contract_mismatch", "rerank passages must be a non-empty list of {text} objects"
            )
        texts = [item["text"] for item in passages]
        if len(texts) > self._batch_limit:
            return self._rejected(
                "batch_limit",
                f"rerank batch of {len(texts)} exceeds the local limit {self._batch_limit}",
            )

        wire_body = {
            "model": self._model,
            "query": query["text"],
            "documents": texts,
        }
        started = time.perf_counter()
        try:
            response = self._client.post(self._url, json=wire_body)
        except httpx.TimeoutException:
            return self._failed("timeout", "local rerank request timed out", started)
        except httpx.HTTPError:
            return self._failed("transport_error", "local rerank HTTP transport failed", started)
        latency_ms = round(max(0.0, time.perf_counter() - started) * 1000.0, 3)

        if not 200 <= response.status_code < 300:
            return CallResult(
                ok=False,
                status_code=response.status_code,
                body=None,
                attempts=1,
                cache_hit=False,
                latency_ms=latency_ms,
                error={
                    "kind": "http_error",
                    "message": f"Local rerank endpoint returned HTTP {response.status_code}",
                },
                fallback=None,
            )
        try:
            payload = response.json(parse_constant=_reject_constant)
            rankings = _parse_rankings(payload, len(texts))
        except (json.JSONDecodeError, ValueError, _SchemaMismatch) as exc:
            return CallResult(
                ok=False,
                status_code=response.status_code,
                body=None,
                attempts=1,
                cache_hit=False,
                latency_ms=latency_ms,
                error={"kind": "schema_mismatch", "message": f"malformed local rerank response: {exc}"},
                fallback=None,
            )

        echoed_model = body.get("model") or self._model
        synthetic = {
            "model": echoed_model,
            # Audit identity: the model that actually served the call. The
            # echoed ``model`` above keeps the strict response validator
            # happy; without this field a fully local run still audited as
            # the hosted contract name (2026-12-21 fix, D-P4-05).
            "served_model": self._model,
            "rankings": rankings,
        }
        usage = payload.get("usage") if isinstance(payload, dict) else None
        if isinstance(usage, dict):
            synthetic["usage"] = usage
        return CallResult(
            ok=True,
            status_code=200,
            body=synthetic,
            attempts=1,
            cache_hit=False,
            latency_ms=latency_ms,
            error=None,
            fallback=None,
        )

    # -- lifecycle ----------------------------------------------------------

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> LocalRerankGateway:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _rejected(kind: str, message: str) -> CallResult:
        return CallResult(
            ok=False,
            status_code=None,
            body=None,
            attempts=0,
            cache_hit=False,
            latency_ms=0.0,
            error={"kind": kind, "message": message},
            fallback=None,
        )

    @staticmethod
    def _failed(kind: str, message: str, started: float) -> CallResult:
        return CallResult(
            ok=False,
            status_code=None,
            body=None,
            attempts=1,
            cache_hit=False,
            latency_ms=round(max(0.0, time.perf_counter() - started) * 1000.0, 3),
            error={"kind": kind, "message": message},
            fallback=None,
        )


def _parse_rankings(payload: Any, expected: int) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        raise _SchemaMismatch("response must be a JSON object")
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        raise _SchemaMismatch("results must be a non-empty list")
    seen: set[int] = set()
    parsed: list[dict[str, Any]] = []
    for position, item in enumerate(results):
        if not isinstance(item, dict):
            raise _SchemaMismatch(f"results[{position}] must be an object")
        index = item.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < expected:
            raise _SchemaMismatch(f"results[{position}].index must be an int in [0, {expected})")
        if index in seen:
            raise _SchemaMismatch(f"results[{position}].index {index} is duplicated")
        seen.add(index)
        score = item.get("relevance_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise _SchemaMismatch(f"results[{position}].relevance_score must be a finite number")
        parsed.append({"index": index, "logit": float(score)})
    if len(seen) != expected:
        raise _SchemaMismatch(f"results must cover all {expected} documents, got {len(seen)}")
    parsed.sort(key=lambda ranking: ranking["logit"], reverse=True)
    return parsed


__all__ = ["LOCAL_RERANK_MODEL", "LOCAL_RERANK_URL", "LocalRerankGateway"]