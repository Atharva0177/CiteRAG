"""P3-T04 context assembly: C1–C8 labels, linked neighbors, token budget — offline.

Covers (TASKS.md P3-T04, PRD §7.4 FR-RET-6, §7.2 FR-CHK-7, D-F05/D-F06):
- the final ranked chunks are labeled C1..C8 consistently and distinctly from
  database IDs;
- neighbor chunks join ONLY through explicit continues_from links — never
  inferred from page/chunk adjacency — with chains capped at one hop and
  cycles/duplicate neighbors handled deterministically;
- the configurable token budget is enforced with a deterministic
  whole-chunk inclusion policy that never truncates text, never silently
  drops a ranked source (every one is included or excluded with a reason),
  and never cuts table rows;
- source document/page/section metadata and displayed text pass through
  verbatim; token counts are the stored per-chunk counts (language-agnostic).

Network is blocked by conftest; no hosted calls anywhere in this file.
"""
from __future__ import annotations

from apps.api.model_config import load_retrieval
from apps.api.services.context import (
    AssembledContext,
    ContextChunk,
    SourceChunk,
    assemble_context,
)
from apps.api.services.retrieval.rerank import RerankedCandidate

HINDI = "मैट्रिक्स कार्य को तेज़ करने में GPU सहायक है।"
MARATHI = "मॅट्रिक्स काम वेगाने करण्यासाठी GPU उपयुक्त आहे."


def make_source(row_id: int, chunk_id: str, *, document_id: int = 1, token_count: int = 100,
                continues_from_row_id: int | None = None, text: str = "chunk text",
                page_start: int = 1, page_end: int = 1, section_path: str | None = None,
                chunk_type: str = "text", collection_id: int = 1) -> SourceChunk:
    return SourceChunk(
        row_id=row_id, document_id=document_id, collection_id=collection_id,
        chunk_id=chunk_id, text=text, token_count=token_count,
        continues_from_row_id=continues_from_row_id,
        page_start=page_start, page_end=page_end, section_path=section_path,
        chunk_type=chunk_type,
    )


def make_ranked(chunk_id: str, document_id: int, rerank_rank: int, *,
                collection_id: int = 1) -> RerankedCandidate:
    return RerankedCandidate(
        chunk_id=chunk_id, document_id=document_id, collection_id=collection_id,
        dense_rank=rerank_rank, dense_score=0.9 - rerank_rank / 100,
        lexical_rank=None, lexical_score=None,
        rrf_rank=rerank_rank, rrf_score=1.0 / (60 + rerank_rank),
        rerank_rank=rerank_rank, rerank_score=-0.5 - rerank_rank / 100,
        page_start=1, page_end=1, section_path=None, chunk_type="text",
    )


def test_labels_c1_to_c8_in_rank_order():
    sources = {(1, f"chunk-{i}"): make_source(i, f"chunk-{i}", token_count=100)
               for i in range(1, 9)}
    ranked = [make_ranked(f"chunk-{i}", 1, i) for i in range(1, 9)]
    ctx = assemble_context(ranked, sources=sources, by_row_id={s.row_id: s for s in sources.values()},
                           budget=1000)
    primaries = [c for c in ctx.chunks if not c.is_neighbor]
    assert [c.label for c in primaries] == [f"C{i}" for i in range(1, 9)]
    assert [c.chunk_id for c in primaries] == [f"chunk-{i}" for i in range(1, 9)]
    assert ctx.used_tokens == 800
    assert ctx.budget_tokens == 1000


def test_neighbor_added_only_through_continues_from():
    pred = make_source(99, "pred", token_count=50, text="predecessor text", page_start=1)
    primary = make_source(1, "primary", token_count=100, continues_from_row_id=99,
                          text="primary text")
    sources = {(1, "primary"): primary}
    by_row_id = {1: primary, 99: pred}
    ranked = [make_ranked("primary", 1, 1)]
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    neighbor = [c for c in ctx.chunks if c.is_neighbor]
    assert len(neighbor) == 1
    assert neighbor[0].chunk_id == "pred"
    assert neighbor[0].label is None  # C-labels stay stable for the ranked eight
    assert neighbor[0].text == "predecessor text"
    assert neighbor[0].continues_from_chunk_id is None  # pred has no own link consumed
    assert ctx.used_tokens == 150


def test_no_inferred_adjacency_from_pages_or_chunk_numbers():
    # Adjacent page numbers and sequential chunk IDs must NOT create neighbors.
    sources = {(1, "chunk-002"): make_source(2, "chunk-002", token_count=100,
                                             text="second", page_start=2)}
    by_row_id = {2: sources[(1, "chunk-002")]}
    ranked = [make_ranked("chunk-002", 1, 1)]
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    assert all(not c.is_neighbor for c in ctx.chunks)
    assert ctx.trace["neighbors_added"] == []


def test_continuation_chain_adds_only_one_hop():
    # ranked B continues from A; A continues from Z. Only B and A join — Z is two hops.
    z = make_source(1, "Z", token_count=10)
    a = make_source(2, "A", token_count=10, continues_from_row_id=1)
    b = make_source(3, "B", token_count=10, continues_from_row_id=2)
    sources = {(1, "B"): b, (1, "A"): a}
    by_row_id = {s.row_id: s for s in (z, a, b)}
    ctx = assemble_context([make_ranked("B", 1, 1)], sources=sources, by_row_id=by_row_id, budget=1000)
    assert [c.chunk_id for c in ctx.chunks] == ["B", "A"]
    assert "Z" not in {c.chunk_id for c in ctx.chunks}


def test_cycle_between_continuation_links_is_safe():
    # A continues from B and B continues from A: no hang, no duplicate.
    a = make_source(1, "A", token_count=10, continues_from_row_id=2)
    b = make_source(2, "B", token_count=10, continues_from_row_id=1)
    sources = {(1, "A"): a, (1, "B"): b}
    by_row_id = {1: a, 2: b}
    ctx = assemble_context([make_ranked("A", 1, 1)], sources=sources, by_row_id=by_row_id, budget=1000)
    ids = [c.chunk_id for c in ctx.chunks]
    assert ids.count("A") == 1 and ids.count("B") == 1
    assert ids == ["A", "B"]


def test_duplicate_neighbor_shared_by_two_ranked_chunks_joins_once():
    pred = make_source(50, "pred", token_count=10)
    c1 = make_source(1, "one", token_count=10, continues_from_row_id=50)
    c2 = make_source(2, "two", token_count=10, continues_from_row_id=50)
    sources = {(1, "one"): c1, (1, "two"): c2}
    by_row_id = {1: c1, 2: c2, 50: pred}
    ctx = assemble_context([make_ranked("one", 1, 1), make_ranked("two", 1, 2)],
                           sources=sources, by_row_id=by_row_id, budget=1000)
    pred_entries = [c for c in ctx.chunks if c.chunk_id == "pred"]
    assert len(pred_entries) == 1
    assert ctx.trace["duplicate_neighbors_skipped"] == 1


def test_missing_neighbor_link_is_recorded_not_fatal():
    primary = make_source(1, "primary", token_count=10, continues_from_row_id=404)
    sources = {(1, "primary"): primary}
    by_row_id = {1: primary}  # row 404 does not exist
    ctx = assemble_context([make_ranked("primary", 1, 1)], sources=sources, by_row_id=by_row_id,
                           budget=1000)
    assert [c.chunk_id for c in ctx.chunks] == ["primary"]
    assert ctx.trace["missing_neighbor_links"] == [{"row_id": 404, "for_chunk_id": "primary"}]


def test_missing_source_is_excluded_with_reason():
    good = make_source(1, "good", token_count=10)
    sources = {(1, "good"): good}
    by_row_id = {1: good}
    ranked = [make_ranked("good", 1, 1), make_ranked("ghost", 1, 2)]  # ghost has no source
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    assert [c.chunk_id for c in ctx.chunks] == ["good"]
    assert ctx.trace["labels"] == {"C1": "good"}
    excluded = {e["chunk_id"]: e["reason"] for e in ctx.trace["excluded"]}
    assert excluded == {"ghost": "missing_source"}


def test_budget_boundary_exact_fit_includes_one_over_excludes():
    s1 = make_source(1, "s1", token_count=100)
    s2 = make_source(2, "s2", token_count=100)
    sources = {(1, "s1"): s1, (1, "s2"): s2}
    by_row_id = {1: s1, 2: s2}
    ranked = [make_ranked("s1", 1, 1), make_ranked("s2", 1, 2)]

    exact = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=200)
    assert [c.chunk_id for c in exact.chunks] == ["s1", "s2"]
    assert exact.used_tokens == 200

    over = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=199)
    assert [c.chunk_id for c in over.chunks] == ["s1"]
    assert over.used_tokens == 100
    excluded = {e["chunk_id"]: e["reason"] for e in over.trace["excluded"]}
    assert excluded == {"s2": "budget_exceeded"}


def test_budget_is_never_exceeded_and_text_is_never_truncated():
    long_text = "x" * 5000
    s1 = make_source(1, "s1", token_count=600, text=long_text, chunk_type="table")
    s2 = make_source(2, "s2", token_count=600, text="tail")
    sources = {(1, "s1"): s1, (1, "s2"): s2}
    by_row_id = {1: s1, 2: s2}
    ranked = [make_ranked("s1", 1, 1, ), make_ranked("s2", 1, 2)]
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    assert ctx.used_tokens <= ctx.budget_tokens
    included = {c.chunk_id: c for c in ctx.chunks}
    assert included["s1"].text == long_text  # whole chunk or nothing — no row cutting
    assert included["s1"].token_count == 600


def test_every_ranked_chunk_is_included_or_excluded_with_a_reason():
    s1 = make_source(1, "s1", token_count=100)
    ghost_text = make_source(2, "s2", token_count=100)
    sources = {(1, "s1"): s1}  # s2 missing
    by_row_id = {1: s1, 2: ghost_text}
    ranked = [make_ranked("s1", 1, 1), make_ranked("s2", 1, 2), make_ranked("phantom", 1, 3)]
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=50)
    included = {c.chunk_id for c in ctx.chunks}
    excluded = {e["chunk_id"] for e in ctx.trace["excluded"]}
    ranked_ids = {c.chunk_id for c in ranked}
    assert included | excluded == ranked_ids
    assert not (included & excluded)
    assert all(e["reason"] in {"missing_source", "budget_exceeded"} for e in ctx.trace["excluded"])


def test_labels_and_ids_are_distinct_and_stable_across_runs():
    sources = {(42, "abc-123"): make_source(7, "abc-123", document_id=42, token_count=10,
                                            text=HINDI, section_path="2. Results",
                                            chunk_type="table", page_start=4, page_end=6)}
    by_row_id = {7: sources[(42, "abc-123")]}
    ranked = [make_ranked("abc-123", 42, 1)]
    first = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    second = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=1000)
    assert first == second
    chunk = first.chunks[0]
    assert isinstance(chunk, ContextChunk)
    assert chunk.label == "C1"          # model-facing label
    assert chunk.chunk_id == "abc-123"  # database identity
    assert chunk.document_id == 42      # database identity, never conflated with label
    assert chunk.text == HINDI          # displayed text verbatim
    assert chunk.page_start == 4 and chunk.page_end == 6
    assert chunk.section_path == "2. Results"
    assert chunk.chunk_type == "table"
    assert first.trace["labels"] == {"C1": "abc-123"}


def test_multilingual_token_counts_drive_the_budget():
    # Budget arithmetic uses stored per-chunk token counts, not characters.
    hi = make_source(1, "hi", token_count=300, text=HINDI)
    mr = make_source(2, "mr", token_count=300, text=MARATHI)
    sources = {(1, "hi"): hi, (1, "mr"): mr}
    by_row_id = {1: hi, 2: mr}
    ranked = [make_ranked("hi", 1, 1), make_ranked("mr", 1, 2)]
    ctx = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=600)
    assert ctx.used_tokens == 600
    assert len(ctx.chunks) == 2
    over = assemble_context(ranked, sources=sources, by_row_id=by_row_id, budget=599)
    assert len(over.chunks) == 1


def test_neighbor_must_also_fit_the_budget():
    pred = make_source(99, "pred", token_count=200)
    primary = make_source(1, "primary", token_count=100, continues_from_row_id=99)
    sources = {(1, "primary"): primary}
    by_row_id = {1: primary, 99: pred}
    ctx = assemble_context([make_ranked("primary", 1, 1)], sources=sources, by_row_id=by_row_id,
                           budget=250)
    assert [c.chunk_id for c in ctx.chunks] == ["primary"]
    excluded = {e["chunk_id"]: (e["reason"], e["kind"]) for e in ctx.trace["excluded"]}
    assert excluded == {"pred": ("budget_exceeded", "neighbor")}


def test_default_budget_comes_from_frozen_config():
    frozen = load_retrieval()
    assert frozen.context_token_budget > 0
    # Omitting the budget uses the frozen config value (None means "read config",
    # so the module stays importable from any working directory).
    sources = {(1, f"c{i}"): make_source(i, f"c{i}", token_count=100) for i in range(1, 9)}
    ranked = [make_ranked(f"c{i}", 1, i) for i in range(1, 9)]
    ctx = assemble_context(ranked, sources=sources, by_row_id={s.row_id: s for s in sources.values()})
    assert isinstance(ctx, AssembledContext)
    assert ctx.budget_tokens == frozen.context_token_budget