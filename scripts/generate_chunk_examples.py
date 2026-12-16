"""Generate proof/P2/text_chunk_examples.jsonl for P2-T01.

Runs the deterministic block chunker over representative sample block sets
(short text, long text with overlap, excluded classes, oversized block,
table/chart deferral) and writes one JSON line per chunk plus summary lines.
Zero hosted calls; whitespace token proxy (P2-T04 replaces it).
"""

from __future__ import annotations

import json
from pathlib import Path

from packages.chunking.block_chunker import chunk_blocks
from packages.chunking.models import ChunkingConfig, ParsedBlock

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT = REPO_ROOT / "proof" / "P2" / "text_chunk_examples.jsonl"


def block(block_id: int, text: str, *, class_: str = "Text", page_no: int = 1, order_idx: int = 0) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=page_no,
        page_no=page_no,
        order_idx=order_idx,
        class_=class_,
        text=text,
        html=None,
        bbox_norm=[0.0, 0.0, 1.0, 1.0],
        bbox_px=[0, 0, 100, 100],
        bbox_pdf=[0, 0, 100, 100],
    )


def words(n: int, seed: int) -> str:
    return " ".join(f"w{seed}_{i}" for i in range(n))


def main() -> None:
    samples: list[tuple[str, list[ParsedBlock]]] = [
        (
            "short_text",
            [block(1, "CiteRAG produces grounded answers with verbatim citations.")],
        ),
        (
            "excluded_classes",
            [
                block(1, "CiteRAG Technical Report", class_="Page-header"),
                block(2, "Body paragraph one.", order_idx=1),
                block(3, "Page 1 of 1", class_="Page-footer", order_idx=2),
                block(4, "Introduction", class_="Section-header", order_idx=3),
                block(5, "Body paragraph two.", order_idx=4),
            ],
        ),
        (
            "long_text_overlap",
            [block(i, words(120, seed=i), order_idx=i) for i in range(1, 9)],
        ),
        (
            "oversized_block",
            [
                block(1, words(50, seed=1)),
                block(2, words(1000, seed=2)),
                block(3, words(50, seed=3)),
            ],
        ),
        (
            "table_chart_deferred",
            [
                block(1, "Table 1 shows results.", order_idx=0),
                block(2, "<table>...</table>", class_="Table", order_idx=1),
                block(3, "<chart type='bar'>...</chart>", class_="Chart", order_idx=2),
            ],
        ),
    ]

    config = ChunkingConfig(config_path=REPO_ROOT / "config" / "parser_classes.yaml")
    lines: list[str] = []
    for name, blocks in samples:
        result = chunk_blocks(blocks, config)
        lines.append(
            json.dumps(
                {
                    "sample": name,
                    "kind": "summary",
                    "blocks_in": len(blocks),
                    "chunks": len(result.chunks),
                    "excluded": [b.block_id for b in result.excluded],
                    "structured": [b.block_id for b in result.structured],
                }
            )
        )
        for chunk in result.chunks:
            lines.append(
                json.dumps(
                    {
                        "sample": name,
                        "kind": "chunk",
                        "chunk_id": chunk.chunk_id,
                        "block_ids": chunk.block_ids,
                        "page_nos": chunk.page_nos,
                        "token_count": chunk.token_count,
                        "oversized": chunk.oversized,
                        "text_preview": chunk.text[:120],
                    },
                    ensure_ascii=False,
                )
            )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(lines)} lines to {OUT}")


if __name__ == "__main__":
    main()