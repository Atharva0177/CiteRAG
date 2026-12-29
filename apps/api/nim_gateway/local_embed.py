"""Loopback-local embed adapter for the production embed role.

The free hosted ``nvidia/nemotron-3.5-embed-8b`` endpoint was withdrawn by
NVIDIA (Atharva, 2026-12-20; both P4-T08 re-run attempts failed 36/36 at
query embed). The same weights are served locally instead:
``nvidia/Nemotron-3.5-Embed-8B-NVFP4`` (OpenMDW-1.1) under vLLM 0.32.0 on
``http://127.0.0.1:8001`` (``storage/embed-service/start_embed.sh``, WSL2).

This adapter IS the production embed path. It presents the same
``call(role, body) -> CallResult`` shape and OpenAI-shaped wire contract as
``HostedCallGateway`` — so ``dense.embed_query`` and the embed worker's
``run_embedding`` work unchanged — and translates to the vLLM ``/v2/embed``
surface internally:

- ``input`` -> ``texts``; ``input_type`` ``passage`` -> ``document`` (the
  local server accepts only ``document``/``query`` and rejects ``passage``
  with HTTP 400).
- Responses are normalized from ``embeddings.float`` to OpenAI-shaped
  ``data[{index, embedding}]`` and echo the caller-requested model (the
  local server's response carries no ``model`` field).

Boundary invariants: loopback URL only; no Bearer key is ever sent; no
hosted quota guard or ledger (local calls spend zero quota); no retry — a
local failure surfaces as an auditable failed ``CallResult``.

Probed facts (2026-12-20, live server): ``/v1/embeddings`` silently ignores
``input_type`` (query-vs-passage cosine 1.0, degrading retrieval asymmetry
invisibly), so only ``/v2/embed`` is used; there it honors asymmetry
(query-vs-document cosine 0.5503), returns 4096 dims, and a batch of 8
round-trips in 94ms.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any

import httpx

from apps.api.nim_gateway.local_rerank import LocalRerankGateway
from apps.api.nim_gateway.resilience import CallResult

LOCAL_EMBED_URL = "http://127.0.0.1:8001/v2/embed"
LOCAL_EMBED_MODEL = "nemotron-3.5-embed-8b-local"

# vLLM /v2/embed input_type vocabulary: document|query only.
_INPUT_TYPE_WIRE = {"query": "query", "passage": "document"}


def _reject_constant(value: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {value}")


class _SchemaMismatch(ValueError):
    pass


class LocalEmbedGateway:
    """Embed-only gateway serving the local NVFP4 vLLM endpoint."""

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        url: str = LOCAL_EMBED_URL,
        model: str = LOCAL_EMBED_MODEL,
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
        if role != "embed":
            raise ValueError(f"local embed adapter only serves the embed role, got {role!r}")
        if not isinstance(body, dict):
            return self._rejected("contract_mismatch", "embed request body must be a mapping")
        inputs = body.get("input")
        if (
            not isinstance(inputs, list)
            or not inputs
            or not all(isinstance(item, str) and item.strip() for item in inputs)
        ):
            return self._rejected(
                "contract_mismatch", "embed input must be a non-empty list of non-empty strings"
            )
        input_type = body.get("input_type", "query")
        if input_type not in _INPUT_TYPE_WIRE:
            return self._rejected("contract_mismatch", "input_type must be query or passage")
        if len(inputs) > self._batch_limit:
            return self._rejected(
                "batch_limit", f"embed batch of {len(inputs)} exceeds the local limit {self._batch_limit}"
            )

        wire_body = {
            "model": self._model,
            "texts": list(inputs),
            "input_type": _INPUT_TYPE_WIRE[input_type],
        }
        started = time.perf_counter()
        try:
            response = self._client.post(self._url, json=wire_body)
        except httpx.TimeoutException:
            return self._failed("timeout", "local embed request timed out", started)
        except httpx.HTTPError:
            return self._failed("transport_error", "local embed HTTP transport failed", started)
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
                    "message": f"Local embed endpoint returned HTTP {response.status_code}",
                },
                fallback=None,
            )
        try:
            payload = response.json(parse_constant=_reject_constant)
            vectors = _parse_vectors(payload, len(inputs))
        except (json.JSONDecodeError, ValueError, _SchemaMismatch) as exc:
            return CallResult(
                ok=False,
                status_code=response.status_code,
                body=None,
                attempts=1,
                cache_hit=False,
                latency_ms=latency_ms,
                error={"kind": "schema_mismatch", "message": f"malformed local embed response: {exc}"},
                fallback=None,
            )

        echoed_model = body.get("model") or self._model
        synthetic = {
            "model": echoed_model,
            "data": [
                {"index": index, "embedding": [float(value) for value in vector]}
                for index, vector in enumerate(vectors)
            ],
            "usage": _usage_of(payload),
        }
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

    def __enter__(self) -> LocalEmbedGateway:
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


class EmbedRoutingGateway:
    """Send the embed role to the local adapter; every other role to hosted.

    When ``local_rerank`` is wired (D-P4-05), the rerank role also goes local
    instead of to the withdrawn hosted rerank endpoint; every other role
    (rewrite, verify, answer) still goes hosted.

    Attribute access delegates to the hosted gateway (ledger, controls, ...),
    so existing wrappers like ``_CountingGateway`` keep working unchanged.
    """

    def __init__(
        self,
        *,
        hosted: Any,
        local_embed: LocalEmbedGateway,
        local_rerank: LocalRerankGateway | None = None,
    ) -> None:
        self._hosted = hosted
        self._local = local_embed
        self._local_rerank = local_rerank

    def call(self, role: str, body: Any) -> CallResult:
        if role == "embed":
            return self._local.call(role, body)
        if role == "rerank" and self._local_rerank is not None:
            return self._local_rerank.call(role, body)
        return self._hosted.call(role, body)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._hosted, name)


def _parse_vectors(payload: Any, expected: int) -> list[list[float]]:
    if not isinstance(payload, dict):
        raise _SchemaMismatch("response must be a JSON object")
    embeddings = payload.get("embeddings")
    if not isinstance(embeddings, dict):
        raise _SchemaMismatch("embeddings must be an object")
    vectors = embeddings.get("float")
    if not isinstance(vectors, list) or len(vectors) != expected:
        raise _SchemaMismatch(f"embeddings.float must hold exactly {expected} vectors")
    dimensions: int | None = None
    parsed: list[list[float]] = []
    for position, vector in enumerate(vectors):
        if not isinstance(vector, list) or not vector:
            raise _SchemaMismatch(f"embeddings.float[{position}] must be a non-empty array")
        for component, item in enumerate(vector):
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
                raise _SchemaMismatch(f"embeddings.float[{position}][{component}] must be a finite number")
        if dimensions is None:
            dimensions = len(vector)
        elif len(vector) != dimensions:
            raise _SchemaMismatch("embeddings.float vectors must share one dimension")
        parsed.append([float(item) for item in vector])
    return parsed


def _usage_of(payload: Any) -> dict[str, int] | None:
    if not isinstance(payload, dict):
        return None
    meta = payload.get("meta")
    if not isinstance(meta, dict):
        return None
    billed = meta.get("billed_units")
    if not isinstance(billed, dict):
        return None
    tokens = billed.get("input_tokens")
    if isinstance(tokens, int) and not isinstance(tokens, bool):
        return {"total_tokens": tokens}
    return None


__all__ = ["LOCAL_EMBED_MODEL", "LOCAL_EMBED_URL", "EmbedRoutingGateway", "LocalEmbedGateway"]