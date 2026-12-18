"""P2-T01: class-aware block text chunker tests (offline, deterministic).

Covers: short/long text, overlap reconstruction, block/paragraph boundaries,
excluded classes, oversized-block routing, determinism, config-driven mapping.
Zero hosted calls; token counting uses the documented whitespace proxy until
P2-T04 supplies the real tokenizer.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.chunking.block_chunker import chunk_blocks
from packages.chunking.models import ChunkingConfig, ParsedBlock

REPO_ROOT = Path(__file__).resolve().parents[1]


def make_block(
    block_id: int,
    text: str,
    *,
    class_: str = "Text",
    html: str | None = None,
    page_id: int = 1,
    page_no: int = 1,
    order_idx: int = 0,
) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=page_id,
        page_no=page_no,
        order_idx=order_idx,
        class_=class_,
        text=text,
        html=html,
        bbox_norm=[0.0, 0.0, 1.0, 1.0],
        bbox_px=[0, 0, 100, 100],
        bbox_pdf=[0, 0, 100, 100],
    )


def words(n: int, seed: int = 0) -> str:
    """Deterministic filler of n whitespace-separated tokens."""
    return " ".join(f"w{seed}_{i}" for i in range(n))


# --- short text -----------------------------------------------------------


def test_short_single_block_produces_one_chunk_with_provenance():
    blocks = [make_block(1, "Hello world this is short.")]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) == 1
    chunk = result.chunks[0]
    assert chunk.block_ids == [1]
    assert chunk.page_nos == [1]
    assert "Hello world this is short." in chunk.text
    assert chunk.token_count == 5  # whitespace proxy
    assert chunk.oversized is False


def test_short_title_block_is_indexable():
    # Title observed in P1-T07 maps to indexable.
    blocks = [make_block(1, "Annual Report 2026", class_="Title")]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) == 1
    assert "Annual Report 2026" in result.chunks[0].text


# --- excluded classes -----------------------------------------------------


def test_excluded_classes_kept_out_of_chunks_but_recorded():
    blocks = [
        make_block(1, "CiteRAG Technical Report - Q4 2026", class_="Page-header"),
        make_block(2, "Body paragraph one.", class_="Text"),
        make_block(3, "Page 1 of 1 - Confidential", class_="Page-footer"),
        make_block(4, "Section intro", class_="Section-header"),
        make_block(5, "Body paragraph two.", class_="Text"),
    ]
    result = chunk_blocks(blocks, ChunkingConfig())
    chunk_text = " ".join(c.text for c in result.chunks)
    assert "CiteRAG Technical Report" not in chunk_text
    assert "Page 1 of 1" not in chunk_text
    assert "Section intro" not in chunk_text
    assert "Body paragraph one." in chunk_text
    assert "Body paragraph two." in chunk_text
    excluded_ids = {b.block_id for b in result.excluded}
    assert excluded_ids == {1, 3, 4}
    # Excluded blocks retain provenance for the blocks table.
    for block in result.excluded:
        assert block.bbox_pdf is not None


# --- long text: block-boundary splitting ----------------------------------


def test_long_text_splits_on_block_boundaries_never_inside():
    # 10 blocks x 150 tokens = 1500 tokens > 800 max → at least 2 chunks.
    blocks = [make_block(i, words(150, seed=i), order_idx=i) for i in range(1, 11)]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) >= 2
    for chunk in result.chunks:
        assert chunk.token_count <= ChunkingConfig().max_tokens
        # Every chunk text is a concatenation of whole blocks: no intra-block cut.
        for block_id in chunk.block_ids:
            block = blocks[block_id - 1]
            assert block.text in chunk.text


def test_all_blocks_covered_exactly_once_across_chunks():
    blocks = [make_block(i, words(120, seed=i), order_idx=i) for i in range(1, 9)]
    result = chunk_blocks(blocks, ChunkingConfig())
    covered = [bid for chunk in result.chunks for bid in chunk.block_ids]
    # Every source block appears at least once (overlap may repeat some).
    assert set(covered) == set(range(1, 9))
    # No chunk repeats a block internally.
    for chunk in result.chunks:
        assert len(chunk.block_ids) == len(set(chunk.block_ids))


# --- overlap --------------------------------------------------------------


def test_overlap_repeats_trailing_blocks_at_about_twelve_percent():
    # Blocks sized so overlap carry is measurable: 12 blocks x 100 tokens.
    blocks = [make_block(i, words(100, seed=i), order_idx=i) for i in range(1, 13)]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) >= 2
    measured = []
    for prev, nxt in zip(result.chunks, result.chunks[1:], strict=False):
        overlap_ids = set(prev.block_ids) & set(nxt.block_ids)
        if overlap_ids:
            overlap_tokens = sum(blocks[bid - 1].text.count(" ") + 1 for bid in overlap_ids)
            measured.append(overlap_tokens / nxt.token_count)
    assert measured, "expected overlap between consecutive chunks"
    for ratio in measured:
        # "About 12%": block-granular overlap lands within a generous band.
        assert 0.0 <= ratio <= 0.30


def test_overlap_blocks_are_prefix_of_next_chunk():
    blocks = [make_block(i, words(100, seed=i), order_idx=i) for i in range(1, 13)]
    result = chunk_blocks(blocks, ChunkingConfig())
    for prev, nxt in zip(result.chunks, result.chunks[1:], strict=False):
        overlap_ids = [bid for bid in nxt.block_ids if bid in set(prev.block_ids)]
        # Overlapped blocks lead the next chunk (they are the carry-forward).
        assert nxt.block_ids[: len(overlap_ids)] == overlap_ids


# --- oversized blocks route to P2-T04, never split ------------------------


def test_oversized_block_emitted_whole_and_flagged():
    huge = words(1000)  # > max_tokens
    blocks = [make_block(1, huge)]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) == 1
    chunk = result.chunks[0]
    assert chunk.oversized is True
    assert chunk.text == huge  # intact; P2-T04 safe splitting owns the cut
    assert chunk.token_count == 1000


def test_oversized_block_not_split_even_with_neighbors():
    blocks = [
        make_block(1, words(50, seed=1)),
        make_block(2, words(1000, seed=2)),  # oversized
        make_block(3, words(50, seed=3)),
    ]
    result = chunk_blocks(blocks, ChunkingConfig())
    oversized = [c for c in result.chunks if c.oversized]
    assert len(oversized) == 1
    assert oversized[0].block_ids == [2]
    assert oversized[0].text == words(1000, seed=2)


# --- table/chart deferred to P2-T02 ---------------------------------------


def test_table_and_chart_blocks_deferred_not_text_chunked():
    blocks = [
        make_block(1, "Body text.", class_="Text"),
        make_block(2, "\\begin{tabular}...", class_="Table", html="<table></table>"),
        make_block(3, '<chart type="bar">...</chart>', class_="Chart"),
    ]
    result = chunk_blocks(blocks, ChunkingConfig())
    assert len(result.chunks) == 1
    assert result.chunks[0].block_ids == [1]
    deferred_ids = {b.block_id for b in result.structured}
    assert deferred_ids == {2, 3}


# --- determinism -----------------------------------------------------------


def test_chunking_is_deterministic():
    blocks = [make_block(i, words(130, seed=i), order_idx=i) for i in range(1, 10)]
    first = chunk_blocks(blocks, ChunkingConfig())
    second = chunk_blocks(blocks, ChunkingConfig())
    assert len(first.chunks) == len(second.chunks)
    for a, b in zip(first.chunks, second.chunks, strict=True):
        assert a.chunk_id == b.chunk_id
        assert a.text == b.text
        assert a.block_ids == b.block_ids
        assert a.page_nos == b.page_nos
        assert a.token_count == b.token_count


# --- config-driven class mapping -------------------------------------------


def test_mapping_loaded_from_parser_classes_yaml():
    # The chunker must consume the observed P1 inventory, not hardcoded guesses.
    result = chunk_blocks(
        [make_block(1, "x", class_="Section-header")],
        ChunkingConfig(config_path=REPO_ROOT / "config" / "parser_classes.yaml"),
    )
    assert result.chunks == []
    assert [b.block_id for b in result.excluded] == [1]


def test_list_item_and_caption_classes_are_indexable_from_yaml():
    # P3-T08 gold repair: List-item and Caption blocks carry primary-content
    # facts (gold items 045/046 lodging/expense facts; item 017 test-report
    # caption). Observed in the real gold-corpus parse; mapped indexable per
    # parser_classes.yaml mapping rule "primary content -> indexable".
    blocks = [
        make_block(1, "Expense policy:", class_="Text"),
        make_block(2, "**Lodging Cap:** Maximum $220 per night.", class_="List-item"),
        make_block(3, "Release 2.4.1 passed all five acceptance tests.", class_="Caption"),
    ]
    result = chunk_blocks(
        blocks,
        ChunkingConfig(config_path=REPO_ROOT / "config" / "parser_classes.yaml"),
    )
    assert result.excluded == []
    assert result.structured == []
    assert len(result.chunks) == 1
    text = result.chunks[0].text
    assert "Lodging Cap" in text
    assert "acceptance tests" in text


def test_picture_class_stays_retained_only():
    # Picture is ambiguous per mapping rule 3 (conservative retained_only):
    # kept out of chunks with provenance, never silently discarded.
    blocks = [make_block(1, "cluster:\nname: prod", class_="Picture")]
    result = chunk_blocks(
        blocks,
        ChunkingConfig(config_path=REPO_ROOT / "config" / "parser_classes.yaml"),
    )
    assert result.chunks == []
    assert [b.block_id for b in result.excluded] == [1]


def test_default_class_sets_mirror_parser_classes_yaml():
    # Drift guard: the production path (config_path=None -> DEFAULT_* sets)
    # must agree with the yaml inventory the chunker is documented to follow.
    import yaml

    from packages.chunking import block_chunker as bc

    data = yaml.safe_load(
        (REPO_ROOT / "config" / "parser_classes.yaml").read_text(encoding="utf-8")
    )
    observed = data.get("observed_classes", {})
    excluded = {
        c for c, s in observed.items()
        if (s or {}).get("chunk_behavior") == "excluded_from_index"
    }
    indexable = {
        c for c, s in observed.items()
        if (s or {}).get("chunk_behavior") == "indexable"
    }
    assert set(bc.DEFAULT_EXCLUDED_CLASSES) == excluded
    structured = {c for c in indexable if c in bc.DEFAULT_STRUCTURED_CLASSES}
    assert set(bc.DEFAULT_INDEXABLE_CLASSES) | structured == indexable


def test_empty_input_returns_empty_result():
    result = chunk_blocks([], ChunkingConfig())
    assert result.chunks == []
    assert result.excluded == []
    assert result.structured == []


def test_provenance_pages_and_order_tracked():
    blocks = [
        make_block(1, "Page one text.", page_id=10, page_no=1),
        make_block(2, "Page two text.", page_id=11, page_no=2),
    ]
    result = chunk_blocks(blocks, ChunkingConfig())
    chunk = result.chunks[0]
    assert chunk.page_nos == [1, 2]
    assert [b.page_id for b in result.chunks[0].source_blocks] == [10, 11]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))