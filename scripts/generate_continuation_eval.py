"""P2-T03 proof: evaluate continuation heuristics on labeled fixtures.

Runs ``find_continuations`` over positive/negative page-boundary fixtures
(repeated headers, page-number interruptions, columns, new headings, table
boundaries, document resets) and writes ``proof/P2/continuation_eval.md``
with per-fixture results, precision/recall/F1, and evidence diagnostics.

Run: ``conda run -n cv python -m scripts.generate_continuation_eval``
"""

from __future__ import annotations

from pathlib import Path

from packages.chunking.continuations import find_continuations
from packages.chunking.models import ParsedBlock

PROOF_DIR = Path("proof/P2")


def make_block(block_id: int, class_: str, text: str, page_no: int = 1, page_id: int = 1) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=page_id,
        page_no=page_no,
        order_idx=block_id,
        class_=class_,
        text=text,
        html=None,
        bbox_norm=[0.1, 0.1, 0.9, 0.2],
        bbox_px=[10.0, 10.0, 90.0, 20.0],
        bbox_pdf=[7.0, 7.0, 63.0, 14.0],
    )


def latex_table(cols: int, rows: int) -> str:
    head = " & ".join(f"\\thead{{C{i + 1}}}" for i in range(cols))
    body = "\n".join(" & ".join(str(r * cols + c) for c in range(cols)) for r in range(1, rows + 1))
    return f"\\begin{{tabular}}{{{'c' * cols}}}\n{head}\\\\\n{body}\\\\\n\\end{{tabular}}"


# Each fixture: (name, category, blocks, expected link pairs (block_id, continues_from)).
FIXTURES: list[tuple[str, str, list[ParsedBlock], list[tuple[int, int]]]] = [
    (
        "pos_mid_sentence_paragraph",
        "positive",
        [
            make_block(1, "Text", "The parser must handle text, tables, and potentially other", 1),
            make_block(2, "Text", "elements such as charts and dense layouts.", 2),
        ],
        [(2, 1)],
    ),
    (
        "pos_furniture_between_pages",
        "positive",
        [
            make_block(1, "Text", "The sentence continues into the next", 1),
            make_block(2, "Page-footer", "2", 1),
            make_block(3, "Page-header", "CiteRAG Report", 2),
            make_block(4, "Text", "elements across a page break.", 2),
        ],
        [(4, 1)],
    ),
    (
        "pos_table_same_shape",
        "positive",
        [
            make_block(1, "Table", latex_table(3, 2), 1),
            make_block(2, "Table", latex_table(3, 2), 2),
        ],
        [(2, 1)],
    ),
    (
        "neg_complete_sentence",
        "negative",
        [
            make_block(1, "Text", "The paragraph ends cleanly.", 1),
            make_block(2, "Text", "A new paragraph starts.", 2),
        ],
        [],
    ),
    (
        "neg_new_heading_breaks_chain",
        "negative",
        [
            make_block(1, "Text", "The sentence continues into the next", 1),
            make_block(2, "Section-header", "4 Methods"),
            make_block(3, "Text", "elements even across a heading.", 2),
        ],
        [],
    ),
    (
        "neg_same_page_columns",
        "negative",
        [
            make_block(1, "Text", "Left column sentence continues", 1),
            make_block(2, "Text", "into the right column on the same page.", 1),
        ],
        [],
    ),
    (
        "neg_table_to_text",
        "negative",
        [
            make_block(1, "Table", latex_table(3, 2), 1),
            make_block(2, "Text", "trailing text after table", 2),
        ],
        [],
    ),
    (
        "neg_table_shape_mismatch",
        "negative",
        [
            make_block(1, "Table", latex_table(3, 2), 1),
            make_block(2, "Table", latex_table(4, 2), 2),
        ],
        [],
    ),
    (
        "neg_document_page_reset",
        "negative",
        [
            make_block(1, "Text", "end of doc one mid", 5, page_id=1),
            make_block(2, "Text", "start of doc two mid", 1, page_id=2),
        ],
        [],
    ),
    (
        "neg_repeated_header_per_page",
        "negative",
        [
            make_block(1, "Text", "Page one paragraph complete.", 1),
            make_block(2, "Page-header", "CiteRAG Report", 2),
            make_block(3, "Text", "Page two paragraph complete.", 2),
            make_block(4, "Page-footer", "2", 2),
        ],
        [],
    ),
]


def evaluate() -> tuple[list[str], dict[str, int]]:
    """Return (report lines, confusion counts) over all fixtures."""
    lines: list[str] = []
    tp = fp = fn = 0
    for name, category, blocks, expected in FIXTURES:
        predicted = find_continuations(blocks)
        predicted_pairs = [(link.block_id, link.continues_from) for link in predicted]
        expected_set = set(expected)
        predicted_set = set(predicted_pairs)
        true_pos = predicted_set & expected_set
        false_pos = predicted_set - expected_set
        false_neg = expected_set - predicted_set
        tp += len(true_pos)
        fp += len(false_pos)
        fn += len(false_neg)
        status = "PASS" if not false_pos and not false_neg else "FAIL"
        lines.append(
            f"| `{name}` | {category} | {sorted(predicted_pairs)} | {sorted(expected)} | {status} |"
        )
        for link in predicted:
            lines.append(f"  - evidence [{link.block_id}<-{link.continues_from}]: {link.evidence}")
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    stats = {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}
    return lines, stats


def main() -> None:
    lines, stats = evaluate()
    out = PROOF_DIR / "continuation_eval.md"
    content = f"""# P2-T03 — Continuation Heuristic Evaluation

**Date:** 2026-12-15
**Env:** conda `cv` (Python 3.12), offline, zero hosted calls
**Decision:** [D-F05](../../DECISION.md) — cross-page continuation with `continues_from`,
heuristics evaluated in P2 (parser does not infer continuation).

## Method

`find_continuations` (packages/chunking/continuations.py) runs over {len(FIXTURES)}
labeled fixtures covering the TASKS.md-required categories: mid-sentence page
breaks (positive), furniture/page-number interruptions (positive, must not
block), repeated same-shape tables (positive), complete sentences, new
headings, same-page columns, table→text boundaries, table shape mismatches,
and document page-number resets (negative). Ground truth is the expected
`(block_id, continues_from)` pair list per fixture.

## Per-fixture results

| Fixture | Category | Predicted | Expected | Status |
|---------|----------|-----------|----------|--------|
{chr(10).join(line for line in lines if line.startswith('|'))}

## Evidence diagnostics (predicted links)

```
{chr(10).join(line for line in lines if not line.startswith('|'))}
```

## Scores

| Metric | Value |
|--------|-------|
| True positives | {stats['tp']} |
| False positives | {stats['fp']} |
| False negatives | {stats['fn']} |
| Precision | {stats['precision']:.2f} |
| Recall | {stats['recall']:.2f} |
| F1 | {stats['f1']:.2f} |

## Acceptance mapping (TASKS.md P2-T03)

- Section prefixes are embedding-only: proven by
  `tests/test_continuations.py::test_embed_text_carries_path_and_display_text_unchanged`
  (display `text` byte-identical; path only in `embed_text`).
- Continuation graph directed, local, acyclic, never crosses documents:
  `test_links_are_directed_local_and_acyclic` (targets strictly earlier, page
  delta exactly +1) and `test_page_number_reset_never_links_across_documents`.
- Precision/recall reported above; every predicted link carries an `evidence`
  string naming pages and the fired rule, so bad links are actionable.

Reproduce: `conda run -n cv python -m scripts.generate_continuation_eval`
"""
    out.write_text(content, encoding="utf-8")
    print(f"wrote {out} | P={stats['precision']:.2f} R={stats['recall']:.2f} F1={stats['f1']:.2f}")


if __name__ == "__main__":
    main()