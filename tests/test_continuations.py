"""P2-T03: section paths (embedding-only) and cross-page continuation links.

D-F05: prepend the section path to embedded text only, never displayed text;
cross-page continuation with ``continues_from`` only when supported by
layout/text evidence; conservative heuristics evaluated on labeled fixtures.
"""

from __future__ import annotations

from packages.chunking.block_chunker import chunk_blocks
from packages.chunking.continuations import ContinuationLink, find_continuations
from packages.chunking.models import ChunkingConfig, ParsedBlock
from packages.chunking.sections import apply_section_paths, clean_heading, section_paths


def make_block(
    block_id: int,
    class_: str,
    text: str,
    page_no: int = 1,
    page_id: int = 1,
    order_idx: int | None = None,
    html: str | None = None,
) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=page_id,
        page_no=page_no,
        order_idx=order_idx if order_idx is not None else block_id,
        class_=class_,
        text=text,
        html=html,
        bbox_norm=[0.1, 0.1, 0.9, 0.2],
        bbox_px=[10.0, 10.0, 90.0, 20.0],
        bbox_pdf=[7.0, 7.0, 63.0, 14.0],
    )


# ---------------------------------------------------------------------------
# Section paths
# ---------------------------------------------------------------------------


def test_single_heading_document_path_applies_to_all_blocks():
    blocks = [
        make_block(1, "Section-header", "**CiteRAG Parser Digital Fixture**"),
        make_block(2, "Text", "Body one."),
        make_block(3, "Text", "Body two."),
    ]
    paths = section_paths(blocks)
    assert paths[1] == "CiteRAG Parser Digital Fixture"
    assert paths[2] == "CiteRAG Parser Digital Fixture"
    assert paths[3] == "CiteRAG Parser Digital Fixture"


def test_clean_heading_strips_markdown_bold_and_whitespace():
    assert clean_heading("**CiteRAG Parser Digital Fixture**") == "CiteRAG Parser Digital Fixture"
    assert clean_heading("  3 Risks  ") == "3 Risks"


def test_numbered_headings_build_hierarchy():
    blocks = [
        make_block(1, "Title", "Report"),
        make_block(2, "Section-header", "3 Risks"),
        make_block(3, "Text", "Risk body."),
        make_block(4, "Section-header", "3.2 Credit"),
        make_block(5, "Text", "Credit body."),
    ]
    paths = section_paths(blocks)
    assert paths[1] == "Report"
    assert paths[2] == "Report > 3 Risks"
    assert paths[3] == "Report > 3 Risks"
    assert paths[4] == "Report > 3 Risks > 3.2 Credit"
    assert paths[5] == "Report > 3 Risks > 3.2 Credit"


def test_deeper_numbered_heading_replaces_shallower_sibling():
    blocks = [
        make_block(1, "Title", "Report"),
        make_block(2, "Section-header", "3 Risks"),
        make_block(3, "Text", "Risk body."),
        make_block(4, "Section-header", "3.2 Credit"),
        make_block(5, "Text", "Credit body."),
        make_block(6, "Section-header", "4 Methods"),
        make_block(7, "Text", "Method body."),
    ]
    paths = section_paths(blocks)
    assert paths[6] == "Report > 4 Methods"
    assert paths[7] == "Report > 4 Methods"


def test_no_headings_falls_back_to_empty_path():
    blocks = [make_block(1, "Text", "Orphan body."), make_block(2, "Text", "More body.")]
    paths = section_paths(blocks)
    assert paths[1] == ""
    assert paths[2] == ""


def test_embed_text_carries_path_and_display_text_unchanged():
    blocks = [
        make_block(1, "Section-header", "**CiteRAG Parser Digital Fixture**"),
        make_block(2, "Text", "Body one is here."),
        make_block(3, "Text", "Body two is here."),
    ]
    result = chunk_blocks(blocks, ChunkingConfig(min_tokens=1, max_tokens=800))
    assert result.chunks, "fixture must produce at least one chunk"
    chunk = result.chunks[0]
    display_before = chunk.text
    embedded = apply_section_paths(result.chunks, blocks)
    out = embedded[0]
    assert out.text == display_before, "display text must be untouched"
    assert out.embed_text is not None
    assert out.embed_text.startswith("CiteRAG Parser Digital Fixture\n\n")
    assert out.embed_text.endswith(display_before)


def test_embed_text_equals_text_when_no_section_path():
    blocks = [make_block(1, "Text", "Orphan body only.")]
    result = chunk_blocks(blocks, ChunkingConfig(min_tokens=1, max_tokens=800))
    embedded = apply_section_paths(result.chunks, blocks)
    assert embedded[0].text == "Orphan body only."
    assert embedded[0].embed_text == "Orphan body only."


def test_no_duplicate_prefix_when_display_text_already_starts_with_path():
    # Title is indexable (D-P1-01), so a chunk can begin with the very text
    # that forms its section path; embed_text must not repeat it.
    blocks = [
        make_block(1, "Title", "Report"),
        make_block(2, "Text", "Report covers the risks and methods."),
    ]
    result = chunk_blocks(blocks, ChunkingConfig(min_tokens=1, max_tokens=800))
    embedded = apply_section_paths(result.chunks, blocks)
    chunk = embedded[0]
    assert chunk.text.startswith("Report")
    assert chunk.embed_text == chunk.text, "path already present in display text — no double prefix"


def test_section_paths_cover_every_block_including_excluded():
    blocks = [
        make_block(1, "Section-header", "Alpha"),
        make_block(2, "Page-header", "running head"),
        make_block(3, "Text", "body"),
        make_block(4, "Page-footer", "3"),
    ]
    paths = section_paths(blocks)
    assert set(paths) == {1, 2, 3, 4}


# ---------------------------------------------------------------------------
# Continuation links
# ---------------------------------------------------------------------------


def test_mid_sentence_page_break_creates_link():
    blocks = [
        make_block(1, "Text", "The parser must handle text, tables, and potentially other", page_no=1),
        make_block(2, "Text", "elements such as charts and dense layouts.", page_no=2),
    ]
    links = find_continuations(blocks)
    assert len(links) == 1
    link = links[0]
    assert link.block_id == 2
    assert link.continues_from == 1
    assert link.evidence


def test_complete_sentence_across_page_break_creates_no_link():
    blocks = [
        make_block(1, "Text", "The paragraph ends cleanly.", page_no=1),
        make_block(2, "Text", "A new paragraph starts.", page_no=2),
    ]
    assert find_continuations(blocks) == []


def test_new_section_heading_between_pages_blocks_link():
    blocks = [
        make_block(1, "Text", "The sentence continues into the next", page_no=1),
        make_block(2, "Section-header", "4 Methods"),
        make_block(3, "Text", "elements even across a heading.", page_no=2),
    ]
    assert find_continuations(blocks) == []


def test_page_furniture_between_pages_does_not_block_link():
    blocks = [
        make_block(1, "Text", "The sentence continues into the next", page_no=1),
        make_block(2, "Page-footer", "2", page_no=1),
        make_block(3, "Page-header", "CiteRAG Report", page_no=2),
        make_block(4, "Text", "elements across a page break.", page_no=2),
    ]
    links = find_continuations(blocks)
    assert len(links) == 1
    assert links[0].block_id == 4
    assert links[0].continues_from == 1


def test_same_page_column_blocks_never_link():
    blocks = [
        make_block(1, "Text", "Left column sentence continues", page_no=1),
        make_block(2, "Text", "into the right column on the same page.", page_no=1),
    ]
    assert find_continuations(blocks) == []


def test_table_to_text_across_page_break_creates_no_link():
    blocks = [
        make_block(
            1,
            "Table",
            "\\begin{tabular}{cc}\n\\thead{A} & \\thead{B}\\\\\n1 & 2\\\\\n\\end{tabular}",
            page_no=1,
        ),
        make_block(2, "Text", "trailing text after table", page_no=2),
    ]
    assert find_continuations(blocks) == []


def _latex_table(cols: int, rows: int) -> str:
    head = " & ".join(f"\\thead{{C{i + 1}}}" for i in range(cols))
    body = "\n".join(" & ".join(str(r * cols + c) for c in range(cols)) for r in range(1, rows + 1))
    return f"\\begin{{tabular}}{{{'c' * cols}}}\n{head}\\\\\n{body}\\\\\n\\end{{tabular}}"


def test_table_to_same_shape_table_across_pages_links():
    blocks = [
        make_block(1, "Table", _latex_table(3, 2), page_no=1),
        make_block(2, "Table", _latex_table(3, 2), page_no=2),
    ]
    links = find_continuations(blocks)
    assert len(links) == 1
    assert links[0].block_id == 2
    assert links[0].continues_from == 1
    assert "table" in links[0].evidence.lower()


def test_table_to_different_shape_table_creates_no_link():
    blocks = [
        make_block(1, "Table", _latex_table(3, 2), page_no=1),
        make_block(2, "Table", _latex_table(4, 2), page_no=2),
    ]
    assert find_continuations(blocks) == []


def test_each_block_gets_at_most_one_continues_from():
    blocks = [
        make_block(1, "Text", "first mid sentence", page_no=1),
        make_block(2, "Text", "second mid sentence", page_no=2),
        make_block(3, "Text", "third mid sentence", page_no=3),
    ]
    links = find_continuations(blocks)
    targets = [link.block_id for link in links]
    assert len(targets) == len(set(targets))
    assert len(links) == 2


def test_links_are_directed_local_and_acyclic():
    blocks = [
        make_block(1, "Text", "alpha mid", page_no=1),
        make_block(2, "Text", "beta mid", page_no=2),
        make_block(3, "Text", "gamma end.", page_no=3),
        make_block(4, "Text", "delta mid", page_no=3),
        make_block(5, "Text", "epsilon end", page_no=4),
        make_block(6, "Text", "zeta end.", page_no=5),
    ]
    links = find_continuations(blocks)
    by_id = {b.block_id: b for b in blocks}
    for link in links:
        assert link.continues_from < link.block_id, "links must point backwards"
        assert by_id[link.block_id].page_no - by_id[link.continues_from].page_no == 1, "page-local"
        assert by_id[link.block_id].page_id == by_id[link.continues_from].page_id, "same page/document"
    # acyclic: strictly decreasing targets make cycles impossible; assert chain walk terminates
    source_map = {link.block_id: link.continues_from for link in links}
    for start in source_map:
        seen = set()
        node = start
        while node in source_map:
            assert node not in seen, "cycle detected"
            seen.add(node)
            node = source_map[node]


def test_page_number_reset_never_links_across_documents():
    blocks = [
        make_block(1, "Text", "end of doc one mid", page_no=5, page_id=1),
        make_block(2, "Text", "start of doc two mid", page_no=1, page_id=2),
    ]
    assert find_continuations(blocks) == []


def test_links_carry_actionable_evidence_diagnostics():
    blocks = [
        make_block(1, "Text", "The sentence continues into the next", page_no=1),
        make_block(2, "Text", "elements across a page break.", page_no=2),
    ]
    links = find_continuations(blocks)
    assert len(links) == 1
    evidence = links[0].evidence
    assert "1" in evidence and "2" in evidence, "evidence should name the pages"
    assert len(evidence) > 10


def test_find_continuations_is_deterministic():
    blocks = [
        make_block(1, "Text", "alpha mid", page_no=1),
        make_block(2, "Text", "beta mid", page_no=2),
        make_block(3, "Text", "gamma end.", page_no=3),
    ]
    first = find_continuations(blocks)
    second = find_continuations(blocks)
    assert first == second
    assert all(isinstance(link, ContinuationLink) for link in first)


def test_verbatim_p1_fixture_blocks_chain_correctly():
    # Shapes mirror proof/P1/parse_mixed_dense.json: Section-header title,
    # Text bodies, LaTeX table; links must respect the real class inventory.
    blocks = [
        make_block(1, "Section-header", "**CiteRAG Parser Mixed Dense Fixture**"),
        make_block(2, "Text", "This page combines dense text with an embedded table.", page_no=1),
        make_block(3, "Text", "Mixed content pages test the parser's ability to", page_no=1),
        make_block(4, "Text", "segment regions across the page boundary.", page_no=2),
        make_block(5, "Table", _latex_table(3, 2), page_no=2),
    ]
    paths = section_paths(blocks)
    assert paths[2] == "CiteRAG Parser Mixed Dense Fixture"
    links = find_continuations(blocks)
    assert [(link.block_id, link.continues_from) for link in links] == [(4, 3)]