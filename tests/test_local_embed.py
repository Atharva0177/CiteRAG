"""Local NVFP4 embed adapter tests — offline, zero hosted quota.

LocalEmbedGateway speaks the production OpenAI-shaped embed contract on the
outside (so ``dense.embed_query`` and the worker's ``run_embedding`` need no
knowledge of the local server) and translates to the local vLLM ``/v2/embed``
surface on the inside (``texts`` + ``input_type`` document|query). The
hosted embed endpoint was withdrawn; the local adapter is the production
embed path (DECISION.md decision record). Loopback only: no Bearer key, no
hosted quota guard.

Run offline against ``httpx.MockTransport``; the live server is covered by
the reindex/retrieval-eval runs, not by unit tests.
"""

from __future__ import annotations

import json

import httpx
import pytest

from apps.api.nim_gateway.local_embed import (
    LOCAL_EMBED_MODEL,
    LOCAL_EMBED_URL,
    EmbedRoutingGateway,
    LocalEmbedGateway,
)
from apps.api.nim_gateway.resilience import CallResult
from apps.api.services.retrieval.dense import embed_query, load_embed_request
from apps.worker.tasks.embed import run_embedding
from tests.test_embedding_cache import InMemoryChunkRepo, make_items

DIM = 4


def vllm_payload(texts, *, tokens=8):
    """A real-shape local vLLM /v2/embed response (probe-verified 2026-12-20)."""

    return {
        "id": "emb-test",
        "embeddings": {"float": [[0.25 * (i + 1)] * DIM for i in range(len(texts))]},
        "texts": list(texts),
        "meta": {
            "api_version": {"version": 2},
            "billed_units": {"input_tokens": tokens, "image_tokens": 0},
        },
        "response_type": "embeddings_by_type",
    }


class Recorder:
    """MockTransport-backed client recorder: captures every loopback send."""

    def __init__(self, *, status=200, payload=None, raises=None):
        self.status = status
        self.payload = payload
        self.raises = raises
        self.requests: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.raises is not None:
                raise self.raises
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "boom"})
            body = self.payload
            if body is None:
                body = vllm_payload(json.loads(request.content)["texts"])
            # content= (not json=) so NaN payloads serialize as raw tokens:
            # httpx's json= rejects non-finite floats, and the adapter must
            # see the invalid literal to prove it rejects non-finite input.
            return httpx.Response(
                200,
                content=json.dumps(body).encode("utf-8"),
                headers={"content-type": "application/json"},
            )

        return httpx.Client(
            transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False
        )


def make_gateway(recorder=None, **kwargs):
    recorder = recorder or Recorder()
    return LocalEmbedGateway(client=recorder.client(), **kwargs), recorder


def hosted_body(texts, *, input_type="passage", model="nvidia/nemotron-3.5-embed-8b"):
    """The exact body shape dense.py / the embed worker send today."""

    return {
        "model": model,
        "input": list(texts),
        "input_type": input_type,
        "modality": "text",
        "encoding_format": "float",
        "truncate": "NONE",
    }


def sent_json(recorder) -> dict:
    assert len(recorder.requests) == 1
    return json.loads(recorder.requests[0].content)


# ---------------------------------------------------------------------------
# Contract constants (pinned provenance; decision record)
# ---------------------------------------------------------------------------


def test_local_constants_pin_the_loopback_route_and_served_name():
    assert LOCAL_EMBED_URL == "http://127.0.0.1:8001/v2/embed"
    assert LOCAL_EMBED_MODEL == "nemotron-3.5-embed-8b-local"


# ---------------------------------------------------------------------------
# Request translation
# ---------------------------------------------------------------------------


def test_passage_input_maps_to_document_and_uses_texts_field():
    gateway, recorder = make_gateway()
    result = gateway.call("embed", hosted_body(["alpha", "beta"]))
    sent = sent_json(recorder)
    assert sent == {
        "model": LOCAL_EMBED_MODEL,
        "texts": ["alpha", "beta"],
        "input_type": "document",
    }
    assert result.ok is True


def test_query_input_maps_to_query():
    gateway, recorder = make_gateway()
    gateway.call("embed", hosted_body(["question"], input_type="query"))
    assert sent_json(recorder)["input_type"] == "query"


def test_missing_input_type_defaults_to_query():
    gateway, recorder = make_gateway()
    body = hosted_body(["question"])
    del body["input_type"]
    gateway.call("embed", body)
    assert sent_json(recorder)["input_type"] == "query"


def test_request_goes_to_the_local_v2_embed_route():
    gateway, recorder = make_gateway()
    gateway.call("embed", hosted_body(["alpha"]))
    assert str(recorder.requests[0].url) == LOCAL_EMBED_URL


def test_no_authorization_header_is_sent_to_loopback():
    gateway, recorder = make_gateway()
    gateway.call("embed", hosted_body(["alpha"]))
    assert "authorization" not in {key.lower() for key in recorder.requests[0].headers}


# ---------------------------------------------------------------------------
# Response normalization (OpenAI shape on the outside)
# ---------------------------------------------------------------------------


def test_response_is_openai_shaped_and_echoes_the_requested_model():
    gateway, _ = make_gateway()
    result = gateway.call("embed", hosted_body(["alpha", "beta"]))
    body = result.body
    assert body["model"] == "nvidia/nemotron-3.5-embed-8b"
    assert body["data"] == [
        {"index": 0, "embedding": [0.25] * DIM},
        {"index": 1, "embedding": [0.5] * DIM},
    ]
    assert result.ok is True
    assert result.status_code == 200
    assert result.attempts == 1
    assert result.cache_hit is False
    assert result.error is None
    assert result.fallback is None
    assert result.latency_ms >= 0.0


def test_usage_total_tokens_comes_from_billed_units():
    gateway, _ = make_gateway()
    result = gateway.call("embed", hosted_body(["alpha"]))
    assert result.body["usage"]["total_tokens"] == 8


def test_response_model_echoes_local_name_when_body_carries_none():
    gateway, _ = make_gateway()
    body = hosted_body(["alpha"])
    del body["model"]
    result = gateway.call("embed", body)
    assert result.body["model"] == LOCAL_EMBED_MODEL


# ---------------------------------------------------------------------------
# Rejections (no send for contract violations)
# ---------------------------------------------------------------------------


def test_oversized_batch_is_rejected_before_any_send():
    gateway, recorder = make_gateway(batch_limit=2)
    result = gateway.call("embed", hosted_body(["a", "b", "c"]))
    assert result.ok is False
    assert result.error["kind"] == "batch_limit"
    assert result.status_code is None
    assert result.attempts == 0
    assert recorder.requests == []


def test_non_embed_role_raises():
    gateway, _ = make_gateway()
    with pytest.raises(ValueError, match="embed"):
        gateway.call("answer", {"model": "x"})


def test_non_mapping_body_is_rejected():
    gateway, recorder = make_gateway()
    result = gateway.call("embed", ["not", "a", "mapping"])
    assert result.ok is False
    assert result.error["kind"] == "contract_mismatch"
    assert recorder.requests == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body.update(input="not-a-list"),
        lambda body: body.update(input=[]),
        lambda body: body.update(input=["ok", 3]),
        lambda body: body.update(input=["", "x"]),
        lambda body: body.update(input_type="image"),
    ],
)
def test_invalid_input_or_input_type_is_rejected_before_any_send(mutate):
    gateway, recorder = make_gateway()
    body = hosted_body(["alpha"])
    mutate(body)
    result = gateway.call("embed", body)
    assert result.ok is False
    assert result.error["kind"] == "contract_mismatch"
    assert recorder.requests == []


# ---------------------------------------------------------------------------
# Failure mapping
# ---------------------------------------------------------------------------


def test_http_error_returns_failed_result_with_status():
    gateway, _ = make_gateway(Recorder(status=500))
    result = gateway.call("embed", hosted_body(["alpha"]))
    assert result.ok is False
    assert result.error["kind"] == "http_error"
    assert result.status_code == 500
    assert result.attempts == 1


def test_connect_timeout_maps_to_timeout_kind():
    gateway, _ = make_gateway(Recorder(raises=httpx.ConnectTimeout("slow")))
    result = gateway.call("embed", hosted_body(["alpha"]))
    assert result.ok is False
    assert result.error["kind"] == "timeout"


def test_connection_error_maps_to_transport_error_kind():
    gateway, _ = make_gateway(Recorder(raises=httpx.ConnectError("refused")))
    result = gateway.call("embed", hosted_body(["alpha"]))
    assert result.ok is False
    assert result.error["kind"] == "transport_error"


# ---------------------------------------------------------------------------
# Malformed vLLM responses (never cache or return a wrong vector)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"embeddings": {"float": [[0.1] * DIM]}},  # count mismatch for 2 texts
        {"embeddings": {"float": []}},
        {},  # missing embeddings
        {"embeddings": []},
        {"embeddings": {"float": [[0.1] * DIM, [0.2] * (DIM + 1)]}},  # inconsistent dimensions
        {"embeddings": {"float": [[], [0.1] * DIM]}},  # empty vector
        {"embeddings": {"float": [["a"] * DIM, [0.1] * DIM]}},  # non-numeric component
        {"embeddings": {"float": [[float("nan")] * DIM, [0.1] * DIM]}},  # non-finite component
    ],
)
def test_malformed_vllm_response_is_rejected(payload):
    gateway, _ = make_gateway(Recorder(payload=payload))
    result = gateway.call("embed", hosted_body(["alpha", "beta"]))
    assert result.ok is False
    assert result.error["kind"] == "schema_mismatch"


# ---------------------------------------------------------------------------
# Production call sites stay unchanged (end-to-end through real code)
# ---------------------------------------------------------------------------


def test_dense_embed_query_works_through_the_local_gateway():
    gateway, recorder = make_gateway()
    vector = embed_query("What makes a citation verifiable?", gateway=gateway)
    assert vector == [0.25] * DIM
    sent = sent_json(recorder)
    assert sent["texts"] == ["What makes a citation verifiable?"]
    assert sent["input_type"] == "query"


def test_load_embed_request_carries_the_local_model_identity():
    body = load_embed_request()
    assert body["model"] == LOCAL_EMBED_MODEL


def test_run_embedding_end_to_end_caches_local_vectors():
    repo = InMemoryChunkRepo()
    gateway, recorder = make_gateway()
    summary = run_embedding(
        repo=repo, gateway=gateway, document_id=1, items=make_items(3), model=LOCAL_EMBED_MODEL
    )
    assert summary["embedded"] == 3
    assert summary["failed"] == 0
    assert len(recorder.requests) == 1  # one batch of 3
    rows = list(repo.chunks.values())
    assert all(row.embed_status == "embedded" for row in rows)
    assert all(row.embed_model == LOCAL_EMBED_MODEL for row in rows)
    assert all(row.vector_dim == DIM for row in rows)
    assert len(repo.cache) == 3
    assert all(cache_model == LOCAL_EMBED_MODEL for (_, cache_model) in repo.cache)


# ---------------------------------------------------------------------------
# Routing gateway: embed local, everything else hosted
# ---------------------------------------------------------------------------


class FakeInner:
    """Hosted-gateway double recording every role routed to it."""

    def __init__(self):
        self.calls: list[str] = []
        self.ledger = object()  # attribute-delegation probe

    def call(self, role, body):
        self.calls.append(role)
        return CallResult(
            ok=True, status_code=200, body={"hosted": role}, attempts=1,
            cache_hit=False, latency_ms=1.0, error=None, fallback=None,
        )


def test_routing_gateway_sends_embed_local_and_everything_else_hosted():
    inner = FakeInner()
    local, recorder = make_gateway()
    routing = EmbedRoutingGateway(hosted=inner, local_embed=local)

    embed_result = routing.call("embed", hosted_body(["q"], input_type="query"))
    assert embed_result.ok is True
    assert embed_result.body["model"] == "nvidia/nemotron-3.5-embed-8b"  # echoed, never the inner double
    assert len(recorder.requests) == 1

    answer_result = routing.call("answer", {"model": "super-vl"})
    assert answer_result.body == {"hosted": "answer"}
    assert inner.calls == ["answer"]
    assert len(recorder.requests) == 1  # embed never reached the inner gateway


def test_routing_gateway_delegates_other_attributes_to_the_hosted_gateway():
    inner = FakeInner()
    local, _ = make_gateway()
    routing = EmbedRoutingGateway(hosted=inner, local_embed=local)
    assert routing.ledger is inner.ledger