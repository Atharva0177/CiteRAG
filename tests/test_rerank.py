"""P3-T03 rerank: measured 30 -> 8 contract, validation, trace — offline fakes only.

Covers (TASKS.md P3-T03 steps 2-3, PRD §7.4 FR-RET-4, D-F06, D-P0-05):
- request body per the measured P0 contract (model, query.text, passages[].text,
  truncate NONE from frozen config/models.yaml);
- top-8 retention with 1-based output ranks and logits as scores;
- all eight final IDs trace back to merged candidates;
- duplicates, missing/out-of-range indices, ascending logits, wrong model,
  missing rankings, and gateway failure all raise RetrievalError (the rerank
  role has no named fallback — D-F10);
- empty fused input spends zero hosted calls;
- the query trace persists dense/lexical ranks+scores, RRF score/rank,
  rerank input/output rank+score, model IDs, and latency.

Network is blocked by conftest; no hosted calls anywhere in this file.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from apps.api.model_config import load_models, load_retrieval
from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.services.retrieval import RetrievalError, RetrievalResult
from apps.api.services.retrieval import rerank as rerank_mod
from apps.api.services.retrieval.rrf import FusedCandidate

QUERY = "Why does a GPU make matrix work faster?"


def make_fused(chunk_id: str, document_id: int = 1, rrf_rank: int = 1,
               collection_id: int = 1) -> FusedCandidate:
    return FusedCandidate(
        chunk_id=chunk_id, document_id=document_id, collection_id=collection_id,
        dense_rank=rrf_rank, dense_score=0.9 - rrf_rank / 1000,
        lexical_rank=None, lexical_score=None,
        rrf_rank=rrf_rank, rrf_score=1.0 / (60 + rrf_rank),
        page_start=rrf_rank, page_end=rrf_rank, section_path=None, chunk_type="text",
    )


class FakeGateway:
    """Records (role, body); returns a fixed rankings body or a failure."""

    def __init__(self, rankings=None, *, ok=True, latency_ms=17.0):
        self.rankings = rankings if rankings is not None else []
        self.ok = ok
        self.latency_ms = latency_ms
        self.calls: list[tuple[str, dict]] = []

    def call(self, role, body):
        self.calls.append((role, body))
        if not self.ok:
            return SimpleNamespace(
                ok=False, status_code=503, body=None, attempts=1, cache_hit=False,
                latency_ms=self.latency_ms, error={"kind": "transport_error", "message": "down"},
                fallback=None,
            )
        return SimpleNamespace(
            ok=True, status_code=200,
            body={"model": EXPECTED_MODELS["rerank"], "rankings": self.rankings},
            attempts=1, cache_hit=False, latency_ms=self.latency_ms, error=None, fallback=None,
        )


def descending_rankings(n: int, start: float = -0.5) -> list[dict]:
    """A valid full-coverage ranking: index order reversed so inputs are exercised."""
    return [{"index": n - 1 - i, "logit": start - i / 100} for i in range(n)]


def test_rerank_body_uses_measured_contract():
    fused = [make_fused("c1"), make_fused("c2")]
    gw = FakeGateway(descending_rankings(2))
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["t1", "t2"])
    # Rankings come back index-reversed, so c2 (index 1) reranks first.
    assert [c.chunk_id for c in outcome.candidates] == ["c2", "c1"]
    role, body = gw.calls[0]
    assert role == "rerank"
    assert body["model"] == EXPECTED_MODELS["rerank"]
    assert body["query"] == {"text": QUERY}
    assert body["passages"] == [{"text": "t1"}, {"text": "t2"}]
    assert body["truncate"] == "NONE"
    frozen_models = load_models()
    assert body["model"] == frozen_models.raw["rerank"]["model"]
    assert body["truncate"] == frozen_models.raw["rerank"]["request"]["truncate"]


def test_rerank_keeps_top8_with_ranks_and_scores_tracing_to_fused():
    fused = [make_fused(f"chunk-{i:02d}", document_id=1 + i % 3, rrf_rank=i + 1)
             for i in range(30)]
    rankings = descending_rankings(30)
    gw = FakeGateway(rankings)
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused,
                                           texts=[f"text {i}" for i in range(30)])
    assert len(outcome.candidates) == 8
    assert [c.rerank_rank for c in outcome.candidates] == list(range(1, 9))
    # The gateway response order is authoritative: highest logit first.
    want_ids = [fused[r["index"]].chunk_id for r in rankings[:8]]
    assert [c.chunk_id for c in outcome.candidates] == want_ids
    for position, cand in enumerate(outcome.candidates):
        assert cand.rerank_score == pytest.approx(rankings[position]["logit"])
    # Every final ID traces back to a merged candidate.
    fused_ids = {c.chunk_id for c in fused}
    assert {c.chunk_id for c in outcome.candidates} <= fused_ids


def test_fewer_candidates_than_limit_returns_all():
    fused = [make_fused(f"c{i}", rrf_rank=i + 1) for i in range(3)]
    gw = FakeGateway(descending_rankings(3))
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["a", "b", "c"])
    assert len(outcome.candidates) == 3
    assert [c.rerank_rank for c in outcome.candidates] == [1, 2, 3]


def test_empty_fused_spends_zero_gateway_calls():
    gw = FakeGateway([])
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=[], texts=[])
    assert outcome.candidates == []
    assert gw.calls == []
    assert outcome.gateway_calls == 0


def test_more_than_thirty_candidates_rejected_without_a_call():
    fused = [make_fused(f"c{i}", rrf_rank=i + 1) for i in range(31)]
    gw = FakeGateway([])
    with pytest.raises(RetrievalError):
        rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused,
                                     texts=[f"t{i}" for i in range(31)])
    assert gw.calls == []


def test_text_count_must_match_candidates():
    fused = [make_fused("c1")]
    gw = FakeGateway([])
    with pytest.raises(ValueError):
        rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=[])
    assert gw.calls == []


def test_gateway_failure_raises_retrieval_error():
    fused = [make_fused("c1")]
    gw = FakeGateway(ok=False)
    with pytest.raises(RetrievalError):
        rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["t1"])


@pytest.mark.parametrize(
    "body",
    [
        {"model": "some/other-model", "rankings": [{"index": 0, "logit": -1.0}]},  # wrong model
        {"model": EXPECTED_MODELS["rerank"]},  # missing rankings
        {"model": EXPECTED_MODELS["rerank"], "rankings": "not-a-list"},
        {"model": EXPECTED_MODELS["rerank"], "rankings": [
            {"index": 0, "logit": -1.0}, {"index": 0, "logit": -2.0}]},  # duplicate index
        {"model": EXPECTED_MODELS["rerank"], "rankings": [
            {"index": 0, "logit": -1.0}, {"index": 2, "logit": -2.0}]},  # missing index 1
        {"model": EXPECTED_MODELS["rerank"], "rankings": [
            {"index": 0, "logit": -1.0}, {"index": 5, "logit": -2.0}]},  # out of range
        {"model": EXPECTED_MODELS["rerank"], "rankings": [
            {"index": 0, "logit": -2.0}, {"index": 1, "logit": -1.0}]},  # ascending logits
        {"model": EXPECTED_MODELS["rerank"], "rankings": [
            {"index": 0, "logit": "high"}]},  # non-numeric logit
    ],
)
def test_malformed_rankings_raise_retrieval_error(body):
    fused = [make_fused("c1"), make_fused("c2")]
    gw = FakeGateway()
    gw.ok = True

    class OneShot(FakeGateway):
        def call(self, role, request_body):
            self.calls.append((role, request_body))
            return SimpleNamespace(
                ok=True, status_code=200, body=body, attempts=1, cache_hit=False,
                latency_ms=1.0, error=None, fallback=None,
            )

    one_shot = OneShot()
    with pytest.raises(RetrievalError):
        rerank_mod.rerank_candidates(QUERY, gateway=one_shot, fused=fused, texts=["a", "b"])


def test_absent_response_model_is_accepted_as_measured_live():
    """The live rerank route has been measured not to echo ``model``.

    P0-T05 run4 (proof/P0/t05_run4/model_responses/rerank.json) observed
    ``observed_model: null`` with the warning ``response model not supplied``;
    the validator must accept an absent model field while still rejecting a
    wrong one (the parametrized case above).
    """
    fused = [make_fused("c1"), make_fused("c2")]
    body = {"rankings": [{"index": 1, "logit": -0.5}, {"index": 0, "logit": -1.5}]}

    class OneShot(FakeGateway):
        def call(self, role, request_body):
            self.calls.append((role, request_body))
            return SimpleNamespace(
                ok=True, status_code=200, body=body, attempts=1, cache_hit=False,
                latency_ms=1.0, error=None, fallback=None,
            )

    one_shot = OneShot()
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=one_shot, fused=fused, texts=["a", "b"])
    assert [c.chunk_id for c in outcome.candidates] == ["c2", "c1"]
    assert outcome.model == EXPECTED_MODELS["rerank"]


def test_outcome_records_model_latency_and_call_count():
    fused = [make_fused("c1")]
    gw = FakeGateway(descending_rankings(1), latency_ms=42.0)
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["t1"])
    assert outcome.model == EXPECTED_MODELS["rerank"]
    assert outcome.latency_ms == 42.0
    assert outcome.gateway_calls == 1
    assert outcome.input_count == 1


def test_served_model_pins_local_identity_when_gateway_supplies_it():
    """Regression (2026-12-21): the query trace pinned the embed identity to
    the local served name while the rerank identity was recorded as the
    requested contract name — even for runs served entirely by the local
    NVFP4 server. LocalRerankGateway adds ``served_model`` to its synthetic
    body; it must flow into the outcome and the trace, while a hosted
    response (no such field) records None."""
    retrieval = RetrievalResult(
        query=QUERY, collection_id=1, doc_ids=[1], dense=[], lexical=[],
        trace={"collection_id": 1, "doc_ids": [1], "embed_model": EXPECTED_MODELS["embed"],
               "gateway_calls": 1, "dense_top_k": 40, "lexical_top_k": 40},
    )
    fused = [make_fused("c1", rrf_rank=1)]

    class LocalFake(FakeGateway):
        def call(self, role, body):
            self.calls.append((role, body))
            return SimpleNamespace(
                ok=True, status_code=200,
                body={"model": EXPECTED_MODELS["rerank"],
                      "served_model": "nemotron-3.5-rerank-8b-local",
                      "rankings": self.rankings},
                attempts=1, cache_hit=False, latency_ms=self.latency_ms, error=None, fallback=None,
            )

    outcome = rerank_mod.rerank_candidates(QUERY, gateway=LocalFake(descending_rankings(1)),
                                           fused=fused, texts=["t1"])
    assert outcome.served_model == "nemotron-3.5-rerank-8b-local"
    trace = rerank_mod.build_query_trace(retrieval, fused, outcome)
    assert trace["rerank_model"] == EXPECTED_MODELS["rerank"]
    assert trace["rerank_served_model"] == "nemotron-3.5-rerank-8b-local"

    hosted = rerank_mod.rerank_candidates(QUERY, gateway=FakeGateway(descending_rankings(1)),
                                          fused=fused, texts=["t1"])
    assert hosted.served_model is None
    hosted_trace = rerank_mod.build_query_trace(retrieval, fused, hosted)
    assert hosted_trace["rerank_served_model"] is None


def test_query_trace_persists_every_ranking_stage():
    retrieval = RetrievalResult(
        query=QUERY, collection_id=1, doc_ids=[1], dense=[], lexical=[],
        trace={"collection_id": 1, "doc_ids": [1], "embed_model": EXPECTED_MODELS["embed"],
               "gateway_calls": 1, "dense_top_k": 40, "lexical_top_k": 40},
    )
    fused = [make_fused("c1", rrf_rank=1), make_fused("c2", rrf_rank=2)]
    gw = FakeGateway(descending_rankings(2), latency_ms=9.5)
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["a", "b"])
    trace = rerank_mod.build_query_trace(retrieval, fused, outcome)

    # P3-T02 fields survive.
    assert trace["collection_id"] == 1
    assert trace["embed_model"] == EXPECTED_MODELS["embed"]
    # Fusion stage.
    assert trace["rrf_k"] == 60
    assert trace["fused_count"] == 2
    # Rerank stage: model IDs, capacity, latency, call count.
    assert trace["candidates_top_k"] == 30
    assert trace["rerank_model"] == EXPECTED_MODELS["rerank"]
    assert trace["rerank_input_count"] == 2
    assert trace["rerank_output_top_k"] == 8
    assert trace["rerank_latency_ms"] == 9.5
    assert trace["rerank_gateway_calls"] == 1
    assert trace["total_gateway_calls"] == 2
    # Frozen config agreement.
    frozen = load_retrieval()
    assert trace["candidates_top_k"] == frozen.candidates_top_k
    assert trace["rerank_output_top_k"] == frozen.rerank_output_top_k


def test_reranked_candidate_carries_input_and_output_stage_fields():
    fused = [make_fused("c1", rrf_rank=1, document_id=5)]
    gw = FakeGateway(descending_rankings(1))
    outcome = rerank_mod.rerank_candidates(QUERY, gateway=gw, fused=fused, texts=["t1"])
    cand = outcome.candidates[0]
    # Input side: RRF rank/score + dense/lexical stage fields.
    assert cand.rrf_rank == 1
    assert cand.rrf_score == pytest.approx(1 / 61)
    assert cand.dense_rank == 1 and cand.dense_score is not None
    # Output side: rerank rank/score.
    assert cand.rerank_rank == 1
    assert cand.rerank_score == pytest.approx(-0.5)
    # Provenance survives.
    assert cand.document_id == 5
    assert cand.chunk_id == "c1"


def test_default_output_limit_matches_frozen_config():
    import inspect

    sig = inspect.signature(rerank_mod.rerank_candidates)
    assert sig.parameters["limit"].default == load_retrieval().rerank_output_top_k == 8