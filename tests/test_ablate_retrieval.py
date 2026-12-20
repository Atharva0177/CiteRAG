"""P3-T08 RED tests: retrieval ablation harness (offline, fake dependencies).

The harness runs the frozen retrieval pipeline (D-F06: dense top-40 + lexical
top-40 -> RRF k=60 cap 30 -> rerank 30->8) under per-config stage toggles and
writes trace JSONL consumable by the P3-T07 metrics (``load_traces`` +
``compute_metrics``). All tests here are LLM-free: fakes stand in for the
gateway, vector store, and repositories.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
from apps.api.repositories.vector_store import SearchHit, VectorPayload
from apps.api.services.retrieval.lexical import LexicalHit
from apps.api.services.retrieval.rerank import load_rerank_request
from packages.eval.ablate_retrieval import (
    CONFIGS,
    PipelineDeps,
    QueryRun,
    batch_embed_queries,
    check_quota,
    plan_gateway_calls,
    run_config,
    run_query,
)
from packages.eval.run_retrieval import load_traces

# --------------------------------------------------------------------------
# Fakes
# --------------------------------------------------------------------------


class FakeResult:
    def __init__(self, *, ok=True, body=None, error=None, latency_ms=1.0):
        self.ok = ok
        self.body = body
        self.error = error
        self.latency_ms = latency_ms


class FakeGateway:
    """Records calls; embed returns dim-4 vectors, rerank reverses the input."""

    def __init__(self, dim: int = 4):
        self.calls: list[tuple[str, dict]] = []
        self.dim = dim

    def call(self, role: str, body: dict) -> FakeResult:
        self.calls.append((role, body))
        if role == "embed":
            inputs = body["input"]
            return FakeResult(
                body={
                    "model": body["model"],
                    "data": [
                        {"index": i, "embedding": [0.1] * self.dim} for i in range(len(inputs))
                    ],
                }
            )
        if role == "rerank":
            n = len(body["passages"])
            rankings = [{"index": n - 1 - p, "logit": float(n - p)} for p in range(n)]
            return FakeResult(body={"model": body["model"], "rankings": rankings})
        raise AssertionError(f"unexpected role {role}")

    def roles(self) -> list[str]:
        return [role for role, _ in self.calls]


def _payload(doc_id: int, chunk_id: str, page: int) -> VectorPayload:
    return VectorPayload(
        chunk_id=chunk_id,
        doc_id=doc_id,
        collection_id=1,
        page_start=page,
        page_end=page,
        section_path=None,
        chunk_type="text",
        lang="en",
    )


class FakeStore:
    """Dense hits: doc1 chunk-0000..0004 then doc2 chunk-0000..0002, scores descending."""

    DENSE_ORDER = [
        (1, "chunk-0000", 1),
        (1, "chunk-0001", 1),
        (1, "chunk-0002", 2),
        (1, "chunk-0003", 2),
        (1, "chunk-0004", 3),
        (2, "chunk-0000", 1),
        (2, "chunk-0001", 4),
        (2, "chunk-0002", 4),
    ]

    def __init__(self):
        self.searches: list[dict] = []

    def search_scoped(self, collection, *, vector, collection_id, doc_ids=None, limit=40):
        self.searches.append({"collection": collection, "limit": limit})
        hits = [
            SearchHit(score=1.0 - 0.01 * rank, payload=_payload(doc_id, chunk_id, page))
            for rank, (doc_id, chunk_id, page) in enumerate(self.DENSE_ORDER)
        ]
        if doc_ids is not None:
            allowed = {int(value) for value in doc_ids}
            hits = [hit for hit in hits if hit.payload.doc_id in allowed]
        return hits[:limit]


class FakeLexicalRepo:
    """Lexical hits: the dense order reversed, to keep the two sides distinct."""

    def __init__(self):
        self.calls: list[dict] = []

    def search_scoped(self, *, collection_id, doc_ids, query, limit):
        self.calls.append({"query": query, "limit": limit})
        order = list(reversed(FakeStore.DENSE_ORDER))
        hits = [
            LexicalHit(
                chunk_id=chunk_id,
                document_id=doc_id,
                collection_id=collection_id,
                rank=1.0 - 0.01 * rank,
                page_start=page,
                page_end=page,
                section_path=None,
                chunk_type="text",
            )
            for rank, (doc_id, chunk_id, page) in enumerate(order)
        ]
        if doc_ids is not None:
            allowed = {int(value) for value in doc_ids}
            hits = [hit for hit in hits if hit.document_id in allowed]
        hits.sort(key=lambda hit: (-hit.rank, hit.document_id, hit.chunk_id))
        return hits[:limit]


class FakeScopeRepo:
    def __init__(self, doc_ids=(1, 2, 3)):
        self.doc_ids = list(doc_ids)

    def list_indexed_document_ids(self, *, collection_id: int) -> list[int]:
        return list(self.doc_ids)


def make_deps(**overrides) -> PipelineDeps:
    kwargs = dict(
        gateway=FakeGateway(),
        store=FakeStore(),
        lexical_repo=FakeLexicalRepo(),
        scope_repo=FakeScopeRepo(),
        collection_id=1,
        collection_name="test_chunks",
        chunk_texts={
            # Rerank needs a text for every fused candidate, so the fake corpus
            # must be fully covered (test_missing_chunk_text overrides to {}).
            (1, "chunk-0000"): "Standard working hours are nine to six with a meal break.",
            (1, "chunk-0001"): "Employees accrue paid time off monthly.",
            (1, "chunk-0002"): "The office is closed on public holidays.",
            (1, "chunk-0003"): "Parking is available behind the building.",
            (1, "chunk-0004"): "Visitors must sign in at the front desk.",
            (2, "chunk-0000"): "The leave policy allows twenty days per year.",
            (2, "chunk-0001"): "Sick leave is tracked separately.",
            (2, "chunk-0002"): "Maternity leave follows national guidelines.",
        },
    )
    kwargs.update(overrides)
    return PipelineDeps(**kwargs)


GOLD_ITEMS = [
    {
        "id": "g-001",
        "dataset": "test",
        "question": "working hours and meal break",
        "language": "en",
        "category": "factoid",
        "document_scope": [1],
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [9],
                "chunk_ids": ["chunk-0000"],
                "quote": "Standard working hours are nine to six with a meal break.",
            }
        ],
    },
    {
        "id": "g-002",
        "dataset": "test",
        "question": "leave policy days",
        "language": "en",
        "category": "factoid",
        "document_scope": [2],
        "expected_sources": [
            {
                "document_id": 2,
                "page_no": 4,
                "block_ids": [3],
                "chunk_ids": ["chunk-0001"],
                "quote": "twenty days per year",
            }
        ],
    },
    {
        "id": "g-003",
        "dataset": "test",
        "question": "unanswerable question",
        "language": "en",
        "category": "unanswerable",
        "document_scope": [1],
        "expected_sources": [],
    },
]


# --------------------------------------------------------------------------
# Config contract
# --------------------------------------------------------------------------


def test_configs_cover_required_ablations():
    assert set(CONFIGS) == {"baseline", "no_rerank", "no_hybrid_dense", "no_hybrid_lexical"}
    baseline = CONFIGS["baseline"]
    assert (baseline.dense, baseline.lexical, baseline.fuse, baseline.rerank) == (True, True, True, True)
    assert CONFIGS["no_rerank"].rerank is False
    assert CONFIGS["no_rerank"].fuse is True
    assert CONFIGS["no_hybrid_dense"].lexical is False
    assert CONFIGS["no_hybrid_dense"].fuse is False
    assert CONFIGS["no_hybrid_dense"].rerank is True
    assert CONFIGS["no_hybrid_lexical"].dense is False
    assert CONFIGS["no_hybrid_lexical"].fuse is False
    assert CONFIGS["no_hybrid_lexical"].rerank is True


def test_configs_agree_with_frozen_retrieval_yaml():
    import yaml

    raw = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "retrieval.yaml").read_text("utf-8"))
    retrieval = raw["retrieval"]
    assert CONFIGS["baseline"].rerank_output_top_k == retrieval["rerank_output_top_k"] == 8
    assert retrieval["candidates_top_k"] == 30
    assert load_rerank_request()["model"] == EXPECTED_MODELS["rerank"]


# --------------------------------------------------------------------------
# run_query: baseline
# --------------------------------------------------------------------------


def test_baseline_runs_dense_lexical_fuse_rerank_in_order():
    deps = make_deps()
    run = run_query("working hours and meal break", config=CONFIGS["baseline"], deps=deps)
    assert isinstance(run, QueryRun)
    assert deps.gateway.roles() == ["embed", "rerank"]
    assert len(deps.store.searches) == 1
    assert len(deps.lexical_repo.calls) == 1
    assert run.final, "baseline must produce a final list"
    ranks = [entry["rerank_rank"] for entry in run.final]
    assert ranks == list(range(1, len(run.final) + 1))
    # The fake rerank reverses its input: final rank 1 is the last fused candidate.
    fused_last = run.fused[-1]
    assert run.final[0]["chunk_id"] == fused_last.chunk_id
    assert run.final[0]["rerank_score"] > run.final[-1]["rerank_score"]


def test_baseline_final_is_capped_at_eight():
    deps = make_deps()
    run = run_query("q", config=CONFIGS["baseline"], deps=deps)
    assert len(run.final) == 8  # corpus has 8 chunks; fused cap 30 not binding


def test_rerank_passages_come_from_chunk_texts():
    deps = make_deps()
    run_query("q", config=CONFIGS["baseline"], deps=deps)
    rerank_bodies = [body for role, body in deps.gateway.calls if role == "rerank"]
    assert len(rerank_bodies) == 1
    passages = rerank_bodies[0]["passages"]
    assert all("text" in passage for passage in passages)
    # Every fused candidate must resolve to a stored text; missing ones raise.
    assert len(passages) == len(run_query("q", config=CONFIGS["baseline"], deps=make_deps()).fused)


def test_missing_chunk_text_raises_before_any_rerank_call():
    deps = make_deps(chunk_texts={})
    with pytest.raises(Exception):
        run_query("q", config=CONFIGS["baseline"], deps=deps)
    assert "rerank" not in deps.gateway.roles()


# --------------------------------------------------------------------------
# run_query: ablations
# --------------------------------------------------------------------------


def test_no_rerank_spends_no_rerank_calls_and_keeps_fused_order():
    deps = make_deps()
    run = run_query("q", config=CONFIGS["no_rerank"], deps=deps)
    assert "rerank" not in deps.gateway.roles()
    assert run.gateway_calls == 1  # embed only
    assert [entry["rrf_rank"] for entry in run.final] == list(range(1, 9))
    assert all("rerank_rank" not in entry for entry in run.final)
    assert len(run.final) == 8


def test_no_hybrid_dense_skips_lexical_and_store_stays_scoped():
    deps = make_deps()
    run = run_query("q", config=CONFIGS["no_hybrid_dense"], deps=deps, doc_ids=[1])
    assert deps.lexical_repo.calls == []
    assert deps.store.searches, "dense search must still run"
    assert deps.gateway.roles() == ["embed", "rerank"]
    assert all(entry.get("lexical_rank") is None for entry in run.final)
    assert run.final[0]["rerank_rank"] == 1


def test_no_hybrid_lexical_spends_zero_gateway_calls_with_supplied_vector():
    deps = make_deps()
    run = run_query(
        "q",
        config=CONFIGS["no_hybrid_lexical"],
        deps=deps,
        query_vector=[0.1, 0.2, 0.3, 0.4],
    )
    # Supplied vector skips the embed call; the lexical-only config still reranks.
    assert deps.gateway.roles() == ["rerank"]
    assert deps.store.searches == []
    assert run.gateway_calls == 1  # rerank only
    assert all(entry.get("dense_rank") is None for entry in run.final)


def test_empty_scope_short_circuits_with_zero_calls():
    deps = make_deps(scope_repo=FakeScopeRepo(doc_ids=[]))
    run = run_query("q", config=CONFIGS["baseline"], deps=deps)
    assert run.empty_scope is True
    assert run.gateway_calls == 0
    assert run.final == []


def test_doc_scope_is_intersected_with_indexed_documents():
    deps = make_deps(scope_repo=FakeScopeRepo(doc_ids=[1, 2]))
    run = run_query("q", config=CONFIGS["baseline"], deps=deps, doc_ids=[2, 99])
    assert run.doc_ids == [2]


# --------------------------------------------------------------------------
# Batching + quota planning
# --------------------------------------------------------------------------


def test_batch_embed_queries_batches_and_aligns():
    gateway = FakeGateway(dim=3)
    queries = [f"query {i}" for i in range(70)]
    vectors = batch_embed_queries(queries, gateway, batch_limit=32)
    assert len(vectors) == 70
    assert all(len(vector) == 3 for vector in vectors)
    embed_bodies = [body for role, body in gateway.calls if role == "embed"]
    assert [len(body["input"]) for body in embed_bodies] == [32, 32, 6]
    assert embed_bodies[0]["input"][0] == "query 0"
    assert embed_bodies[2]["input"][-1] == "query 69"


def test_batch_embed_queries_rejects_malformed_response():
    class BadGateway(FakeGateway):
        def call(self, role, body):
            self.calls.append((role, body))
            return FakeResult(ok=False, error={"kind": "gateway_failure"})

    with pytest.raises(Exception):
        batch_embed_queries(["q"], BadGateway())


def test_plan_gateway_calls_counts_batches_and_reranks():
    plan = plan_gateway_calls(["baseline", "no_rerank", "no_hybrid_dense"], n_items=100, batch_limit=32)
    assert plan["embed_batch_calls"] == math.ceil(100 / 32)  # 4, shared across configs
    assert plan["rerank_calls"] == 200  # baseline + no_hybrid_dense; no_rerank spends none
    assert plan["total_hosted_calls"] == plan["embed_batch_calls"] + plan["rerank_calls"]


def test_check_quota_refuses_over_budget():
    plan = {"embed_batch_calls": 4, "rerank_calls": 200, "total_hosted_calls": 204}
    with pytest.raises(Exception):
        check_quota(plan, max_hosted_calls=200)
    check_quota(plan, max_hosted_calls=204)  # exactly at budget passes


# --------------------------------------------------------------------------
# run_config: traces + metrics integration
# --------------------------------------------------------------------------


def test_run_config_writes_trace_jsonl_and_metrics(tmp_path):
    deps = make_deps()
    out = tmp_path / "no_rerank.jsonl"
    result = run_config("no_rerank", GOLD_ITEMS, deps, traces_path=out)
    assert out.is_file()
    records = [json.loads(line) for line in out.read_text("utf-8").splitlines() if line.strip()]
    assert {record["item_id"] for record in records} == {"g-001", "g-002", "g-003"}
    traces = load_traces(out)
    assert set(traces) == {"g-001", "g-002", "g-003"}
    report = result.report
    # g-001 gold chunk-0000 (doc 1): dense rank 1, lexical last; fused keeps it;
    # no-rerank final = fused[:8] over an 8-chunk corpus -> hit.
    assert report.items_total == 3
    assert report.unanswerable_total == 1
    assert report.missing_trace_total == 0
    assert report.recall_at_k_chunk == pytest.approx(1.0)
    assert result.config == "no_rerank"
    assert result.gateway_calls == 3  # one embed per item


def test_run_config_baseline_uses_shared_query_vectors():
    deps = make_deps()
    vectors = batch_embed_queries([item["question"] for item in GOLD_ITEMS], deps.gateway, batch_limit=32)
    calls_before = len(deps.gateway.calls)  # the shared embed step already spent 1 call
    result = run_config(
        "baseline",
        GOLD_ITEMS,
        deps,
        query_vectors_by_item={"g-001": vectors[0], "g-002": vectors[1], "g-003": vectors[2]},
    )
    # run_config itself must only rerank: supplied vectors skip every embed.
    new_roles = deps.gateway.roles()[calls_before:]
    assert new_roles and all(role == "rerank" for role in new_roles)
    assert result.gateway_calls == 3
    assert result.report.recall_at_k_chunk is not None


def test_run_config_metrics_exclude_unanswerable_but_keep_trace():
    deps = make_deps()
    result = run_config("baseline", GOLD_ITEMS, deps)
    by_id = {entry.item_id: entry for entry in result.report.per_item}
    assert by_id["g-003"].unanswerable is True
    assert by_id["g-003"].chunk_hit is None
    assert result.traces_by_item["g-003"], "unanswerable items still get retrieved + traced"


def test_query_run_stage_facts_recorded():
    deps = make_deps()
    run = run_query("q", config=CONFIGS["baseline"], deps=deps)
    assert set(run.stage_ms) >= {"embed", "dense_search", "lexical", "fuse", "rerank"}
    assert all(value >= 0.0 for value in run.stage_ms.values())
    assert run.trace["collection_id"] == 1
    assert run.trace["embed_model"] == LOCAL_EMBED_MODEL