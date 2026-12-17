"""P3-T03 RRF fusion: hand-calculated fixtures, overlaps, ties, caps — offline.

Covers (TASKS.md P3-T03 step 1, PRD §7.4 FR-RET-3, D-F06):
- Reciprocal Rank Fusion with constant k=60: score = sum over lists of 1/(k+rank);
- shared chunks sum both lists, disjoint chunks carry one term;
- deterministic tie-breaking by (document_id, chunk_id);
- fusion capped at the frozen candidates_top_k (30) with rrf_rank 1..n;
- provenance passthrough; empty and single-list inputs.

Network is blocked by conftest; no hosted calls anywhere in this file.
"""
from __future__ import annotations

from fractions import Fraction

import pytest

from apps.api.model_config import load_retrieval
from apps.api.services.retrieval import RetrievalCandidate
from apps.api.services.retrieval.rrf import RRF_K, FusedCandidate, rrf_fuse


def dense_cand(chunk_id: str, document_id: int, rank: int, score: float = 0.9,
               collection_id: int = 1) -> RetrievalCandidate:
    return RetrievalCandidate(
        chunk_id=chunk_id, document_id=document_id, collection_id=collection_id,
        dense_rank=rank, dense_score=score,
        page_start=rank, page_end=rank, section_path=None, chunk_type="text",
    )


def lexical_cand(chunk_id: str, document_id: int, rank: int, score: float = 0.5,
                 collection_id: int = 1) -> RetrievalCandidate:
    return RetrievalCandidate(
        chunk_id=chunk_id, document_id=document_id, collection_id=collection_id,
        lexical_rank=rank, lexical_score=score,
        page_start=rank, page_end=rank, section_path=None, chunk_type="text",
    )


def test_hand_calculated_overlap_and_disjoint_lists():
    # Dense ranks: A=1, B=2, C=3. Lexical ranks: C=1, D=2. k=60.
    # Hand calculation:
    #   A = 1/61                      (dense only)
    #   B = 1/62                      (dense only)
    #   C = 1/63 + 1/61               (shared: dense rank 3 + lexical rank 1)
    #   D = 1/62                      (lexical only)
    # Expected order: C, A, then the B/D tie at 1/62 broken by (document_id, chunk_id).
    dense = [dense_cand("A", 1, 1), dense_cand("B", 1, 2), dense_cand("C", 2, 3)]
    lexical = [lexical_cand("C", 2, 1), lexical_cand("D", 2, 2)]
    fused = rrf_fuse(dense, lexical)

    expected = {
        "A": Fraction(1, 61),
        "B": Fraction(1, 62),
        "C": Fraction(1, 63) + Fraction(1, 61),
        "D": Fraction(1, 62),
    }
    by_chunk = {c.chunk_id: c for c in fused}
    assert all(isinstance(c, FusedCandidate) for c in fused)
    assert set(by_chunk) == {"A", "B", "C", "D"}
    for chunk_id, want in expected.items():
        assert by_chunk[chunk_id].rrf_score == pytest.approx(float(want))
    # B (doc 1) precedes D (doc 2) on the tie.
    assert [c.chunk_id for c in fused] == ["C", "A", "B", "D"]
    assert [c.rrf_rank for c in fused] == [1, 2, 3, 4]


def test_shared_chunk_sums_both_lists():
    dense = [dense_cand("shared", 1, 1)]
    lexical = [lexical_cand("shared", 1, 1)]
    fused = rrf_fuse(dense, lexical)
    assert len(fused) == 1
    assert fused[0].rrf_score == pytest.approx(float(Fraction(1, 61) + Fraction(1, 61)))
    # Both stage contributions survive on the fused candidate.
    assert fused[0].dense_rank == 1 and fused[0].dense_score == 0.9
    assert fused[0].lexical_rank == 1 and fused[0].lexical_score == 0.5


def test_ties_break_deterministically_by_document_then_chunk():
    # Two chunks tie at exactly 1/(k+1); identical repeated runs must not reorder.
    dense = [dense_cand("zeta", 2, 1), dense_cand("alpha", 1, 1)]
    lexical: list[RetrievalCandidate] = []
    first = rrf_fuse(dense, lexical)
    second = rrf_fuse(dense, lexical)
    assert first == second
    assert [c.chunk_id for c in first] == ["alpha", "zeta"]  # doc 1 before doc 2


def test_fusion_caps_at_top30_with_ranks():
    dense = [dense_cand(f"chunk-{i:02d}", 1, i + 1, score=1.0 - i / 100) for i in range(50)]
    fused = rrf_fuse(dense, [])
    assert len(fused) == 30
    assert [c.rrf_rank for c in fused] == list(range(1, 31))
    # Highest dense score fuses first.
    assert fused[0].chunk_id == "chunk-00"


def test_empty_lists_return_empty():
    assert rrf_fuse([], []) == []


def test_single_list_chunks_carry_only_their_stage_fields():
    dense = [dense_cand("d1", 1, 1)]
    lexical = [lexical_cand("l1", 1, 1)]
    fused = rrf_fuse(dense, lexical)
    by_chunk = {c.chunk_id: c for c in fused}
    assert by_chunk["d1"].dense_rank == 1 and by_chunk["d1"].lexical_rank is None
    assert by_chunk["d1"].lexical_score is None
    assert by_chunk["l1"].lexical_rank == 1 and by_chunk["l1"].dense_rank is None
    assert by_chunk["l1"].dense_score is None


def test_provenance_passthrough():
    cand = RetrievalCandidate(
        chunk_id="p1", document_id=7, collection_id=3, dense_rank=1, dense_score=0.8,
        page_start=4, page_end=6, section_path="2. Results", chunk_type="table",
    )
    fused = rrf_fuse([cand], [])
    assert len(fused) == 1
    assert fused[0].document_id == 7
    assert fused[0].collection_id == 3
    assert fused[0].page_start == 4 and fused[0].page_end == 6
    assert fused[0].section_path == "2. Results"
    assert fused[0].chunk_type == "table"


def test_rrf_constant_and_frozen_config_agreement():
    # D-F06 freezes k=60; config/retrieval.yaml freezes 30 -> 8 product semantics.
    assert RRF_K == 60
    frozen = load_retrieval()
    assert frozen.candidates_top_k == 30
    assert frozen.rerank_output_top_k == 8
    # The default fusion cap equals the frozen candidates_top_k.
    import inspect

    from apps.api.services.retrieval import rrf as rrf_mod

    sig = inspect.signature(rrf_mod.rrf_fuse)
    assert sig.parameters["limit"].default == frozen.candidates_top_k


def test_custom_k_changes_scores():
    dense = [dense_cand("a", 1, 1), dense_cand("b", 1, 2)]
    fused = rrf_fuse(dense, [], k=10)
    by_chunk = {c.chunk_id: c for c in fused}
    assert by_chunk["a"].rrf_score == pytest.approx(1 / 11)
    assert by_chunk["b"].rrf_score == pytest.approx(1 / 12)