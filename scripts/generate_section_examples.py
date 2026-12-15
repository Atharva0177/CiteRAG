"""P2-T03 proof: section path examples (embedding-only prefixes).

Writes ``proof/P2/section_path_examples.jsonl`` — one JSON object per line
covering single-heading documents (verbatim P1 evidence), numbered
hierarchies with sibling replacement, the no-heading fallback, and an
end-to-end chunk example showing ``embed_text`` prefixed while display
``text`` stays byte-identical.

Run: ``conda run -n cv python -m scripts.generate_section_examples``
"""

from __future__ import annotations

import json
from pathlib import Path

from packages.chunking.block_chunker import chunk_blocks
from packages.chunking.models import ChunkingConfig, ParsedBlock
from packages.chunking.sections import apply_section_paths, section_paths

PROOF_DIR = Path("proof/P2")


def make_block(block_id: int, class_: str, text: str, page_no: int = 1) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=1,
        page_no=page_no,
        order_idx=block_id,
        class_=class_,
        text=text,
        html=None,
        bbox_norm=[0.1, 0.1, 0.9, 0.2],
        bbox_px=[10.0, 10.0, 90.0, 20.0],
        bbox_pdf=[7.0, 7.0, 63.0, 14.0],
    )


def block_json(block: ParsedBlock) -> dict:
    return {"block_id": block.block_id, "class": block.class_, "text": block.text, "page_no": block.page_no}


def chunk_json(chunk) -> dict:
    return {
        "chunk_id": chunk.chunk_id,
        "display_text": chunk.text,
        "embed_text": chunk.embed_text,
        "block_ids": chunk.block_ids,
        "token_count": chunk.token_count,
    }


def example(name: str, blocks: list[ParsedBlock], note: str) -> dict:
    paths = section_paths(blocks)
    result = chunk_blocks(blocks, ChunkingConfig(min_tokens=1, max_tokens=800))
    embedded = apply_section_paths(result.chunks, blocks)
    return {
        "name": name,
        "note": note,
        "input_blocks": [block_json(b) for b in blocks],
        "section_paths": {str(b.block_id): paths[b.block_id] for b in blocks},
        "chunks": [chunk_json(c) for c in embedded],
    }


def main() -> None:
    examples = [
        example(
            "01_single_heading_p1_evidence",
            [
                make_block(1, "Section-header", "**CiteRAG Parser Digital Fixture**"),
                make_block(2, "Text", "This is the digital fixture body text."),
                make_block(3, "Text", "A second body paragraph follows here."),
            ],
            "Verbatim P1 heading (markdown bold stripped); every block inherits the document path.",
        ),
        example(
            "02_numbered_hierarchy",
            [
                make_block(1, "Title", "Report"),
                make_block(2, "Section-header", "3 Risks"),
                make_block(3, "Text", "Risk bodies live under section 3."),
                make_block(4, "Section-header", "3.2 Credit"),
                make_block(5, "Text", "Credit bodies nest one level deeper."),
                make_block(6, "Section-header", "4 Methods"),
                make_block(7, "Text", "Methods replaces the 3.x branch as a sibling."),
            ],
            "D-F05 example shape: Report > 3 Risks > 3.2 Credit; numbered sibling 4 Methods replaces the branch.",
        ),
        example(
            "03_no_heading_fallback",
            [
                make_block(1, "Text", "Orphan body without any heading."),
                make_block(2, "Text", "Another orphan paragraph."),
            ],
            "Fallback: empty section path; embed_text equals display text unchanged.",
        ),
        example(
            "04_display_text_untouched",
            [
                make_block(1, "Section-header", "**CiteRAG Parser Mixed Dense Fixture**"),
                make_block(2, "Text", "This page combines dense text with an embedded table."),
                make_block(3, "Text", "Mixed content pages test the parser's ability to segment regions."),
            ],
            "Embedding-only prefix: display_text has no path; embed_text starts with it.",
        ),
    ]
    out = PROOF_DIR / "section_path_examples.jsonl"
    out.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in examples) + "\n", encoding="utf-8")
    print(f"wrote {len(examples)} examples to {out}")


if __name__ == "__main__":
    main()