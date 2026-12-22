"""Local NVFP4 rerank adapter tests — offline, zero hosted quota.

LocalRerankGateway speaks the production rerank contract on the outside (so
``rerank_candidates`` and the chat orchestrator need no knowledge of the local
server) and translates to the local vLLM ``/rerank`` surface on the inside
(Jina-shaped ``query``/``documents`` -> ``results[{index, relevance_score}]``).
The hosted rerank endpoint was withdrawn (NVIDIA "DEGRADED function cannot be
invoked"); the local adapter is the production rerank path (DECISION.md
D-P4-05). Loopback only: no Bearer key, no hosted quota guard.

Run offline against ``httpx.MockTransport``; the live server is covered by the
grid/corpus runs and the rerank smoke, not by unit tests.
"""

from __future__ import annotations

import json

import httpx
import pytest

from apps.api.nim_gateway.local_rerank import (
    LOCAL_RERANK_MODEL,
    LOCAL_RERANK_URL,
    LocalRerankGateway,
)
from apps.api.nim_gateway.resilience import CallResult


def vllm_rerank_payload(scores):
    """A real-shape local vLLM /rerank response (Jina-shaped)."""
    return {
        "id": "rerank-test",
        "model": LOCAL_RERANK_MODEL,
        "usage": {"prompt_tokens": 10, "total_tokens": 10},
        "results": [
            {"index": i, "document": {"text": f"doc {i}"}, "relevance_score": s}
            for i, s in enumerate(scores)
        ],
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
                docs = json.loads(request.content)["documents"]
                body = vllm_rerank_payload([0.1 * (i + 1) for i in range(len(docs))])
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
    return LocalRerankGateway(client=recorder.client(), **kwargs), recorder


def nvidia_body(texts, *, query="what is solar capacity", model="nvidia/nemotron-3.5-rerank-8b"):
    """The exact body shape apps/api/services/retrieval/rerank.py builds."""
    return {
        "model": model,
        "query": {"text": query},
        "passages": [{"text": t} for t in texts],
        "truncate": "NONE",
    }


# -- happy path -------------------------------------------------------------


def test_rerank_translates_to_vllm_wire_and_back():
    gw, rec = make_gateway()
    result = gw.call("rerank", nvidia_body(["alpha", "beta", "gamma"]))

    assert result.ok is True
    assert result.status_code == 200
    # one loopback POST to /rerank with the local served model + string docs
    assert len(rec.requests) == 1
    sent = json.loads(rec.requests[0].content)
    assert str(rec.requests[0].url) == LOCAL_RERANK_URL
    assert sent["model"] == LOCAL_RERANK_MODEL
    assert sent["query"] == "what is solar capacity"
    assert sent["documents"] == ["alpha", "beta", "gamma"]
    # response normalized to the NVIDIA rankings shape, caller model echoed
    assert result.body["model"] == "nvidia/nemotron-3.5-rerank-8b"
    rankings = result.body["rankings"]
    assert len(rankings) == 3
    assert {r["index"] for r in rankings} == {0, 1, 2}
    logits = [r["logit"] for r in rankings]
    assert logits == sorted(logits, reverse=True), "rankings must be non-increasing"


def test_synthetic_body_pins_local_served_model_alongside_echo():
    """Regression (2026-12-21): query_trace recorded only the requested
    contract model for rerank, so a run served entirely by the local NVFP4
    server still audited as ``nvidia/nemotron-3.5-rerank-8b``. The echoed
    ``model`` stays for the strict response validator; the identity that
    actually served the call is pinned as ``served_model`` for audit."""
    gw, _ = make_gateway()
    result = gw.call("rerank", nvidia_body(["a", "b"]))
    assert result.ok is True
    assert result.body["model"] == "nvidia/nemotron-3.5-rerank-8b"
    assert result.body["served_model"] == LOCAL_RERANK_MODEL


def test_rerank_sorts_unordered_results():
    # vLLM returns results in input order; adapter must sort by score desc.
    payload = vllm_rerank_payload([0.2, 0.9, 0.5])
    gw, _ = make_gateway(Recorder(payload=payload))
    result = gw.call("rerank", nvidia_body(["a", "b", "c"]))
    logits = [r["logit"] for r in result.body["rankings"]]
    assert logits == [0.9, 0.5, 0.2]
    # index follows the score, not the input position
    assert result.body["rankings"][0]["index"] == 1


# -- input rejection --------------------------------------------------------


def test_rejects_non_rerank_role():
    # mirrors LocalEmbedGateway: role mismatch is a programming error -> raise
    gw, _ = make_gateway()
    with pytest.raises(ValueError):
        gw.call("embed", {"input": ["x"]})


def test_rejects_non_mapping_body():
    gw, _ = make_gateway()
    result = gw.call("rerank", ["not", "a", "dict"])
    assert result.ok is False
    assert result.error["kind"] == "contract_mismatch"


def test_rejects_missing_query():
    gw, _ = make_gateway()
    result = gw.call("rerank", {"passages": [{"text": "a"}], "truncate": "NONE"})
    assert result.ok is False
    assert result.error["kind"] == "contract_mismatch"


def test_rejects_missing_or_empty_passages():
    gw, _ = make_gateway()
    for body in (
        {"query": {"text": "q"}, "truncate": "NONE"},
        {"query": {"text": "q"}, "passages": [], "truncate": "NONE"},
    ):
        result = gw.call("rerank", body)
        assert result.ok is False
        assert result.error["kind"] == "contract_mismatch"


def test_rejects_oversized_batch():
    gw, _ = make_gateway(batch_limit=4)
    result = gw.call("rerank", nvidia_body([f"t{i}" for i in range(5)]))
    assert result.ok is False
    assert result.error["kind"] == "batch_limit"


# -- transport / schema failures -------------------------------------------


def test_http_error_becomes_failed_callresult():
    gw, _ = make_gateway(Recorder(status=500))
    result = gw.call("rerank", nvidia_body(["a", "b"]))
    assert result.ok is False
    assert result.status_code == 500
    assert result.error["kind"] == "http_error"


def test_timeout_becomes_failed_callresult():
    gw, _ = make_gateway(Recorder(raises=httpx.ReadTimeout("slow")))
    result = gw.call("rerank", nvidia_body(["a", "b"]))
    assert result.ok is False
    assert result.error["kind"] == "timeout"


def test_non_finite_score_is_schema_mismatch():
    payload = {
        "id": "x",
        "model": LOCAL_RERANK_MODEL,
        "results": [
            {"index": 0, "document": {"text": "a"}, "relevance_score": 0.5},
            {"index": 1, "document": {"text": "b"}, "relevance_score": float("nan")},
        ],
    }
    gw, _ = make_gateway(Recorder(payload=payload))
    result = gw.call("rerank", nvidia_body(["a", "b"]))
    assert result.ok is False
    assert result.error["kind"] == "schema_mismatch"


def test_missing_results_is_schema_mismatch():
    gw, _ = make_gateway(Recorder(payload={"id": "x", "model": LOCAL_RERANK_MODEL}))
    result = gw.call("rerank", nvidia_body(["a", "b"]))
    assert result.ok is False
    assert result.error["kind"] == "schema_mismatch"


# -- routing gateway --------------------------------------------------------


def test_routing_gateway_sends_rerank_local_when_wired():
    from apps.api.nim_gateway.local_embed import EmbedRoutingGateway, LocalEmbedGateway

    class Hosted:
        def __init__(self):
            self.calls = []

        def call(self, role, body):
            self.calls.append(role)
            return CallResult(ok=True, status_code=200, body={}, attempts=1,
                              cache_hit=False, latency_ms=1.0, error=None, fallback=None)

    hosted = Hosted()
    rerank_gw, rerank_rec = make_gateway()
    embed_gw = LocalEmbedGateway(client=Recorder().client())
    routing = EmbedRoutingGateway(hosted=hosted, local_embed=embed_gw, local_rerank=rerank_gw)

    routing.call("rerank", nvidia_body(["a", "b"]))
    assert len(rerank_rec.requests) == 1
    assert hosted.calls == []  # rerank did not touch hosted

    routing.call("rewrite", {})
    assert hosted.calls == ["rewrite"]
    assert len(rerank_rec.requests) == 1  # rerank untouched


def test_routing_gateway_sends_rerank_hosted_when_not_wired():
    from apps.api.nim_gateway.local_embed import EmbedRoutingGateway, LocalEmbedGateway

    class Hosted:
        def __init__(self):
            self.calls = []

        def call(self, role, body):
            self.calls.append(role)
            return CallResult(ok=True, status_code=200, body={}, attempts=1,
                              cache_hit=False, latency_ms=1.0, error=None, fallback=None)

    hosted = Hosted()
    embed_gw = LocalEmbedGateway(client=Recorder().client())
    routing = EmbedRoutingGateway(hosted=hosted, local_embed=embed_gw)  # no local_rerank

    routing.call("rerank", nvidia_body(["a", "b"]))
    assert hosted.calls == ["rerank"]