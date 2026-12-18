"""P3-T02: scoped dense + lexical top-40 retrieval — offline fakes + PG-gated SQL.

Covers (TASKS.md P3-T02, PRD §7.3/§7.4 FR-RET-2, D-F06/D-P0-03/D-P0-04):

- the standalone query is embedded ONLY through the gateway, with the
  measured query-input flags from config/models.yaml (input_type query,
  truncate NONE, D-P0-04) — never a direct HTTP call;
- dense top-40 and lexical top-40 with identical collection restrictions and
  an optional doc_ids subset, deterministic tie-breaking, and complete
  provenance (chunk/document/page/section) on every candidate;
- scope is structural: only documents indexed in the selected collection can
  appear (deleted/failed/in-progress documents never surface), and an empty
  eligible scope spends zero hosted calls;
- raw dense and lexical scores are never mixed into one comparable field;
- empty indexes, fewer than 40 results, ties, multilingual (Devanagari)
  terms, cross-collection isolation, and doc_ids subsets;
- the real PostgreSQL lexical SQL and the indexed-document scope query run
  against a real empty PostgreSQL (CITTERAG_PG_DSN-gated).

The network is blocked by conftest; no quota is spent offline.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.repositories.vector_store import SearchHit, VectorPayload, scope_filter
from apps.api.services.retrieval import (
    DENSE_TOP_K,
    LEXICAL_TOP_K,
    RetrievalError,
    RetrievalResult,
)
from apps.api.services.retrieval import dense as dense_mod
from apps.api.services.retrieval import lexical as lexical_mod
from apps.api.services.retrieval import service as svc

PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")

QUERY = "Why does a GPU make matrix work faster?"
HINDI_QUERY = "मैट्रिक्स कार्य तेज़ कैसे करें"


# ---------------------------------------------------------------------------
# Offline doubles
# ---------------------------------------------------------------------------


def make_payload(chunk_id: str, doc_id: int, collection_id: int, **overrides) -> VectorPayload:
    base = dict(
        chunk_id=chunk_id,
        doc_id=doc_id,
        collection_id=collection_id,
        page_start=1,
        page_end=2,
        section_path="1. Methods",
        chunk_type="text",
        lang="en",
    )
    base.update(overrides)
    return VectorPayload(**base)


def make_hit(score: float, payload: VectorPayload) -> SearchHit:
    return SearchHit(score=score, payload=payload)


class FakeGateway:
    """Records embed calls; replays one scripted 4096-free small vector."""

    def __init__(self, *, ok: bool = True, vector: list[float] | None = None, model: str | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.ok = ok
        self.vector = vector if vector is not None else [0.25, -0.5, 0.75, 0.125]
        self.model = model or EXPECTED_MODELS["embed"]

    def call(self, role: str, body: dict):
        self.calls.append((role, body))
        if not self.ok:
            return SimpleNamespace(
                ok=False,
                status_code=503,
                body=None,
                error={"kind": "transport_error", "message": "simulated outage"},
                latency_ms=1.0,
            )
        return SimpleNamespace(
            ok=True,
            status_code=200,
            body={"model": self.model, "data": [{"index": 0, "embedding": list(self.vector)}]},
            error=None,
            latency_ms=2.0,
        )


class FakeScopedStore:
    """Vector-store double recording every scoped search."""

    def __init__(self, hits: list[SearchHit]):
        self.hits = hits
        self.searches: list[dict] = []

    def search_scoped(self, collection, *, vector, collection_id, doc_ids=None, limit=40):
        self.searches.append(
            {"collection": collection, "vector": vector, "collection_id": collection_id,
             "doc_ids": doc_ids, "limit": limit}
        )
        return self.hits[:limit]


class FakeLexicalRepo:
    def __init__(self, hits: list[lexical_mod.LexicalHit]):
        self.hits = hits
        self.calls: list[dict] = []

    def search_scoped(self, *, collection_id, doc_ids, query, limit):
        self.calls.append({"collection_id": collection_id, "doc_ids": doc_ids,
                           "query": query, "limit": limit})
        return self.hits


class FakeScopeRepo:
    def __init__(self, indexed_ids: list[int]):
        self.indexed_ids = indexed_ids
        self.calls: list[dict] = []

    def list_indexed_document_ids(self, *, collection_id):
        self.calls.append({"collection_id": collection_id})
        return list(self.indexed_ids)


def make_lexical_hit(chunk_id: str, document_id: int, rank: float, collection_id: int = 1) -> lexical_mod.LexicalHit:
    return lexical_mod.LexicalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        collection_id=collection_id,
        rank=rank,
        page_start=1,
        page_end=1,
        section_path=None,
        chunk_type="text",
    )


# ---------------------------------------------------------------------------
# Query embedding through the gateway only (D-P0-04 flags)
# ---------------------------------------------------------------------------


def test_embed_query_sends_measured_query_input_flags():
    gateway = FakeGateway()
    vector = dense_mod.embed_query(QUERY, gateway=gateway)
    assert len(gateway.calls) == 1
    role, body = gateway.calls[0]
    assert role == "embed"
    assert body["model"] == EXPECTED_MODELS["embed"]
    assert body["input"] == [QUERY]
    assert body["input_type"] == "query", "measured query-input flag (D-P0-04)"
    assert body["modality"] == "text"
    assert body["encoding_format"] == "float"
    assert body["truncate"] == "NONE"
    assert vector == [0.25, -0.5, 0.75, 0.125]


def test_embed_query_empty_question_raises_without_a_gateway_call():
    gateway = FakeGateway()
    with pytest.raises(ValueError):
        dense_mod.embed_query("   ", gateway=gateway)
    assert gateway.calls == []


def test_embed_query_gateway_failure_raises_retrieval_error():
    with pytest.raises(RetrievalError):
        dense_mod.embed_query(QUERY, gateway=FakeGateway(ok=False))


@pytest.mark.parametrize(
    "body",
    [
        {"model": "other/model", "data": [{"index": 0, "embedding": [0.1]}]},
        {"model": EXPECTED_MODELS["embed"], "data": []},
        {"model": EXPECTED_MODELS["embed"], "data": [{"index": 1, "embedding": [0.1]}]},
        {"model": EXPECTED_MODELS["embed"], "data": [{"index": 0, "embedding": []}]},
        {"nope": True},
    ],
)
def test_embed_query_malformed_response_raises(body):
    gateway = FakeGateway()
    gateway.call = lambda role, b: SimpleNamespace(  # type: ignore[method-assign]
        ok=True, status_code=200, body=body, error=None, latency_ms=1.0
    )
    with pytest.raises(RetrievalError):
        dense_mod.embed_query(QUERY, gateway=gateway)


def test_dense_multilingual_query_embedded_verbatim():
    gateway = FakeGateway()
    dense_mod.embed_query(HINDI_QUERY, gateway=gateway)
    assert gateway.calls[0][1]["input"] == [HINDI_QUERY]


# ---------------------------------------------------------------------------
# Dense candidates: ranking, cap, scope pass-through, provenance
# ---------------------------------------------------------------------------


def test_dense_candidates_sort_by_score_with_deterministic_tie_break():
    hits = [
        make_hit(0.50, make_payload("chunk-b", doc_id=1, collection_id=1)),
        make_hit(0.90, make_payload("chunk-c", doc_id=1, collection_id=1)),
        make_hit(0.90, make_payload("chunk-a", doc_id=1, collection_id=1)),
    ]
    store = FakeScopedStore(hits)
    candidates = dense_mod.dense_candidates(QUERY, gateway=FakeGateway(), store=store,
                                            collection="citterag_chunks", collection_id=1)
    assert [c.chunk_id for c in candidates] == ["chunk-a", "chunk-c", "chunk-b"]
    assert [c.dense_rank for c in candidates] == [1, 2, 3]
    assert candidates[0].dense_score == 0.90


def test_dense_candidates_carry_full_provenance():
    payload = make_payload("chunk-p", doc_id=7, collection_id=3, page_start=4, page_end=6,
                           section_path="2. Results", chunk_type="table", lang="hi")
    store = FakeScopedStore([make_hit(0.8, payload)])
    candidates = dense_mod.dense_candidates(QUERY, gateway=FakeGateway(), store=store,
                                            collection="citterag_chunks", collection_id=3)
    (c,) = candidates
    assert (c.chunk_id, c.document_id, c.collection_id) == ("chunk-p", 7, 3)
    assert (c.page_start, c.page_end) == (4, 6)
    assert c.section_path == "2. Results"
    assert c.chunk_type == "table"


def test_dense_candidates_cap_at_top40_and_pass_scope_to_store():
    hits = [make_hit(1.0 - i / 100, make_payload(f"chunk-{i:03d}", doc_id=1, collection_id=1))
            for i in range(50)]
    store = FakeScopedStore(hits)
    candidates = dense_mod.dense_candidates(
        QUERY, gateway=FakeGateway(), store=store, collection="citterag_chunks",
        collection_id=1, doc_ids=[1, 2], limit=DENSE_TOP_K,
    )
    assert len(candidates) == DENSE_TOP_K == 40
    search = store.searches[0]
    assert search["collection_id"] == 1
    assert search["doc_ids"] == [1, 2]
    assert search["limit"] == 40


# ---------------------------------------------------------------------------
# Vector-store scope filter shape (structural collection/doc restriction)
# ---------------------------------------------------------------------------


def test_scope_filter_requires_collection_and_supports_doc_subset():
    base = scope_filter(collection_id=5)
    assert base["must"] == [{"key": "collection_id", "match": {"value": 5}}]
    # No doc subset: a collection-only filter, no doc-id clause at all.
    assert all(clause["key"] != "doc_id" for clause in base["must"])

    # Doc subset: the restriction is a mandatory `must` doc-id `match any`
    # clause (Qdrant rejects the Elasticsearch `min_should_match` field and
    # Qdrant's own `min_should` expects a struct — verified against live 1.20).
    subset = scope_filter(collection_id=5, doc_ids=[2, 9])
    assert subset["must"] == [
        {"key": "collection_id", "match": {"value": 5}},
        {"key": "doc_id", "match": {"any": [2, 9]}},
    ]
    assert "should" not in subset
    assert "min_should_match" not in subset
    assert "min_should" not in subset


# ---------------------------------------------------------------------------
# Lexical candidates: ranking, cap, empty query
# ---------------------------------------------------------------------------


def test_lexical_candidates_sort_cap_and_carry_provenance():
    hits = [make_lexical_hit(f"chunk-{i:02d}", document_id=1 + (i % 2), rank=0.5)
            for i in range(45)]
    repo = FakeLexicalRepo(hits)
    candidates = lexical_mod.lexical_candidates(QUERY, repo=repo, collection_id=1)
    assert len(candidates) == LEXICAL_TOP_K == 40
    ranks = [c.lexical_rank for c in candidates]
    assert ranks == list(range(1, 41))
    # All ranks tie at 0.5: deterministic order is (document_id, chunk_id).
    # doc-1 chunks (even indices) all precede doc-2 chunks (odd indices).
    assert [c.chunk_id for c in candidates[:4]] == ["chunk-00", "chunk-02", "chunk-04", "chunk-06"]
    assert candidates[0].document_id == 1
    assert candidates[0].collection_id == 1


def test_lexical_candidates_pass_scope_and_limit_to_repo():
    repo = FakeLexicalRepo([])
    lexical_mod.lexical_candidates(QUERY, repo=repo, collection_id=2, doc_ids=[3], limit=17)
    call = repo.calls[0]
    assert call["collection_id"] == 2
    assert call["doc_ids"] == [3]
    assert call["limit"] == 17


def test_lexical_empty_query_makes_zero_repo_calls():
    repo = FakeLexicalRepo([make_lexical_hit("x", 1, 0.5)])
    assert lexical_mod.lexical_candidates("  ", repo=repo, collection_id=1) == []
    assert repo.calls == []


# ---------------------------------------------------------------------------
# Service: eligible scope, zero-call empty scope, score separation
# ---------------------------------------------------------------------------


def build_service(*, indexed: list[int], dense_hits: list[SearchHit], lexical_hits):
    gateway = FakeGateway()
    store = FakeScopedStore(dense_hits)
    lexical_repo = FakeLexicalRepo(lexical_hits)
    scope_repo = FakeScopeRepo(indexed)
    return svc, gateway, store, lexical_repo, scope_repo


def test_retrieve_restricts_to_indexed_documents_of_the_collection():
    svc_mod, gateway, store, lexical_repo, scope_repo = build_service(
        indexed=[1, 3],
        dense_hits=[make_hit(0.9, make_payload("chunk-a", doc_id=3, collection_id=1))],
        lexical_hits=[make_lexical_hit("chunk-a", document_id=3, rank=0.4)],
    )
    result = svc_mod.retrieve(
        query=QUERY, collection_id=1, doc_ids=[2, 3, 4], gateway=gateway,
        vector_store=store, lexical_repo=lexical_repo, scope_repo=scope_repo,
        collection_name="citterag_chunks",
    )
    assert result.doc_ids == [3], "only indexed documents of the collection survive"
    assert store.searches[0]["doc_ids"] == [3]
    assert lexical_repo.calls[0]["doc_ids"] == [3]
    assert len(gateway.calls) == 1
    assert [c.chunk_id for c in result.dense] == ["chunk-a"]
    assert [c.chunk_id for c in result.lexical] == ["chunk-a"]


def test_retrieve_empty_eligible_scope_spends_zero_hosted_calls():
    svc_mod, gateway, store, lexical_repo, scope_repo = build_service(
        indexed=[], dense_hits=[], lexical_hits=[],
    )
    result = svc_mod.retrieve(
        query=QUERY, collection_id=1, gateway=gateway, vector_store=store,
        lexical_repo=lexical_repo, scope_repo=scope_repo, collection_name="citterag_chunks",
    )
    assert result.dense == [] and result.lexical == []
    assert gateway.calls == [], "no embed call without any eligible document"
    assert lexical_repo.calls == []
    assert store.searches == []
    assert result.trace["gateway_calls"] == 0


def test_retrieve_empty_query_raises():
    svc_mod, gateway, store, lexical_repo, scope_repo = build_service(
        indexed=[1], dense_hits=[], lexical_hits=[],
    )
    with pytest.raises(RetrievalError):
        svc_mod.retrieve(
            query="  ", collection_id=1, gateway=gateway, vector_store=store,
            lexical_repo=lexical_repo, scope_repo=scope_repo, collection_name="citterag_chunks",
        )


def test_retrieve_never_mixes_dense_and_lexical_scores():
    svc_mod, gateway, store, lexical_repo, scope_repo = build_service(
        indexed=[1],
        dense_hits=[make_hit(0.9, make_payload("chunk-a", doc_id=1, collection_id=1))],
        lexical_hits=[make_lexical_hit("chunk-b", document_id=1, rank=0.4)],
    )
    result = svc_mod.retrieve(
        query=QUERY, collection_id=1, gateway=gateway, vector_store=store,
        lexical_repo=lexical_repo, scope_repo=scope_repo, collection_name="citterag_chunks",
    )
    (dense_c,) = result.dense
    (lexical_c,) = result.lexical
    assert dense_c.lexical_rank is None and dense_c.lexical_score is None
    assert lexical_c.dense_rank is None and lexical_c.dense_score is None
    assert isinstance(result, RetrievalResult)


def test_retrieve_trace_records_scope_and_model():
    svc_mod, gateway, store, lexical_repo, scope_repo = build_service(
        indexed=[1, 2],
        dense_hits=[make_hit(0.9, make_payload("chunk-a", doc_id=1, collection_id=1))],
        lexical_hits=[make_lexical_hit("chunk-a", document_id=1, rank=0.4)],
    )
    result = svc_mod.retrieve(
        query=QUERY, collection_id=1, gateway=gateway, vector_store=store,
        lexical_repo=lexical_repo, scope_repo=scope_repo, collection_name="citterag_chunks",
    )
    assert result.trace["collection_id"] == 1
    assert result.trace["doc_ids"] == [1, 2]
    assert result.trace["embed_model"] == EXPECTED_MODELS["embed"]
    assert result.trace["gateway_calls"] == 1
    assert result.trace["dense_top_k"] == 40
    assert result.trace["lexical_top_k"] == 40


# ---------------------------------------------------------------------------
# Query-side lexical parser (P3-T08 Finding 1: OR-joined content lexemes)
# ---------------------------------------------------------------------------


def test_build_lexical_tsquery_or_joins_content_words():
    tsquery = lexical_mod.build_lexical_tsquery(
        "What are the working hours at Northstar?"
    )
    assert tsquery == "'working' | 'hours' | 'northstar'"


def test_build_lexical_tsquery_keeps_devanagari_and_digits():
    tsquery = lexical_mod.build_lexical_tsquery("मैट्रिक्स कार्य तेज़ कैसे करें X200-RO")
    assert "'मैट्रिक्स'" in tsquery
    assert "'कार्य'" in tsquery
    # Hyphen splits into two lexemes; digits survive.
    assert "'x200'" in tsquery and "'ro'" in tsquery


def test_build_lexical_tsquery_deduplicates_and_lowercases():
    tsquery = lexical_mod.build_lexical_tsquery("Hours hours HOURS of work")
    assert tsquery == "'hours' | 'work'"


def test_build_lexical_tsquery_all_stopwords_keeps_everything():
    # Never produce an empty tsquery from a non-empty question.
    tsquery = lexical_mod.build_lexical_tsquery("what is the")
    assert tsquery == "'what' | 'is' | 'the'"


def test_build_lexical_tsquery_no_tokens_is_none():
    assert lexical_mod.build_lexical_tsquery("   ...  !!  ") is None


def test_psycopg_lexical_repo_passes_built_tsquery():
    # The production repository sends the OR-joined tsquery (not the raw
    # question) to to_tsquery('simple', ...); capture the parameters via a
    # recording connection double.
    captured: dict = {}

    class RecordingConn:
        def execute(self, sql, params):
            captured["sql"] = sql
            captured["params"] = params
            return _EmptyCursor()

        def close(self):
            pass

    class _EmptyCursor:
        def fetchall(self):
            return []

    repo = lexical_mod.PsycopgLexicalRepository(
        "postgresql://unused", connect=lambda: RecordingConn()
    )
    repo.search_scoped(collection_id=1, doc_ids=None, query="Working hours?", limit=40)
    assert "to_tsquery('simple', %s::text)" in captured["sql"]
    assert "plainto_tsquery" not in captured["sql"]
    assert captured["params"][0] == "'working' | 'hours'"


# ---------------------------------------------------------------------------
# PostgreSQL: real lexical SQL + indexed-document scope (CITTERAG_PG_DSN gated)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_pg_lexical_collection_scope_ties_multilingual_and_cascade():
    import psycopg

    from apps.api.db import migrate
    from apps.api.db.repository import PsycopgRepository

    migrate.down(PG_DSN, all=True)
    try:
        applied = migrate.up(PG_DSN)
        assert "0006_conversations" in applied
        assert applied[-1].startswith("0007_eval_runs")
        repo = PsycopgRepository(PG_DSN)
        owner = repo.dev_user_id(email="p3-t02-owner@dev.local")
        c1 = repo.create_collection(user_id=owner, name="p3-t02-one", confidential=False)
        c2 = repo.create_collection(user_id=owner, name="p3-t02-two", confidential=False)

        def indexed_doc(collection_id: int, name: str, status: str = "indexed") -> int:
            import hashlib

            created = repo.create_document(
                collection_id=collection_id, filename=f"{name}.pdf",
                sha256=hashlib.sha256(name.encode("utf-8")).hexdigest(),
            )
            with psycopg.connect(PG_DSN) as conn:
                conn.execute("UPDATE documents SET status = %s WHERE id = %s", (status, created.id))
                conn.commit()
            return created.id

        def add_chunk(document_id: int, chunk_id: str, text: str) -> None:
            with psycopg.connect(PG_DSN) as conn:
                conn.execute(
                    "INSERT INTO chunks (document_id, chunk_id, chunk_type, text, embed_text, "
                    "token_count, page_start, page_end) VALUES (%s, %s, 'text', %s, %s, 5, 1, 1)",
                    (document_id, chunk_id, text, text),
                )
                conn.commit()

        d1 = indexed_doc(c1.id, "doc-one")
        d2 = indexed_doc(c1.id, "doc-two")
        d3 = indexed_doc(c2.id, "doc-three")
        d4 = indexed_doc(c1.id, "doc-failed", status="failed")
        add_chunk(d1, "alpha-1", "GPU matrix multiplication uses parallel cores.")
        add_chunk(d2, "alpha-2", "GPU matrix multiplication uses parallel cores.")
        add_chunk(d3, "beta-1", "मैट्रिक्स कार्य को तेज़ करने में GPU सहायक है।")
        add_chunk(d4, "failed-1", "GPU matrix multiplication uses parallel cores.")

        lexical_repo = lexical_mod.PsycopgLexicalRepository(PG_DSN)
        scope_repo = svc.PsycopgDocumentScopeRepository(PG_DSN)

        # Cross-collection isolation: collection 1 never sees collection 2's chunk.
        hits = lexical_repo.search_scoped(collection_id=c1.id, doc_ids=None, query="GPU", limit=40)
        assert {h.chunk_id for h in hits} == {"alpha-1", "alpha-2"}

        # Optional doc_ids subset restricts further.
        hits = lexical_repo.search_scoped(collection_id=c1.id, doc_ids=[d2], query="GPU", limit=40)
        assert {h.chunk_id for h in hits} == {"alpha-2"}

        # Multilingual: `simple` configuration keeps Devanagari tokens.
        hits = lexical_repo.search_scoped(collection_id=c2.id, doc_ids=None, query="मैट्रिक्स", limit=40)
        assert {h.chunk_id for h in hits} == {"beta-1"}

        # Empty query short-circuits to no rows.
        assert lexical_repo.search_scoped(collection_id=c1.id, doc_ids=None, query=" ", limit=40) == []

        # Ties are deterministic across repeated runs (same order every time).
        first = [h.chunk_id for h in lexical_repo.search_scoped(
            collection_id=c1.id, doc_ids=None, query="GPU", limit=40)]
        second = [h.chunk_id for h in lexical_repo.search_scoped(
            collection_id=c1.id, doc_ids=None, query="GPU", limit=40)]
        assert first == second and len(first) == 2

        # Deleted document cascades away its chunks.
        with psycopg.connect(PG_DSN) as conn:
            conn.execute("DELETE FROM documents WHERE id = %s", (d1,))
            conn.commit()
        hits = lexical_repo.search_scoped(collection_id=c1.id, doc_ids=None, query="GPU", limit=40)
        assert {h.chunk_id for h in hits} == {"alpha-2"}

        # Only indexed documents are eligible: failed/queued never surface.
        assert scope_repo.list_indexed_document_ids(collection_id=c1.id) == [d2]
        assert scope_repo.list_indexed_document_ids(collection_id=c2.id) == [d3]
    finally:
        migrate.down(PG_DSN, all=True)