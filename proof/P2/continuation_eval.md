# P2-T03 — Continuation Heuristic Evaluation

**Date:** 2026-12-15
**Env:** conda `cv` (Python 3.12), offline, zero hosted calls
**Decision:** [D-F05](../../DECISION.md) — cross-page continuation with `continues_from`,
heuristics evaluated in P2 (parser does not infer continuation).

## Method

`find_continuations` (packages/chunking/continuations.py) runs over 10
labeled fixtures covering the TASKS.md-required categories: mid-sentence page
breaks (positive), furniture/page-number interruptions (positive, must not
block), repeated same-shape tables (positive), complete sentences, new
headings, same-page columns, table→text boundaries, table shape mismatches,
and document page-number resets (negative). Ground truth is the expected
`(block_id, continues_from)` pair list per fixture.

## Per-fixture results

| Fixture | Category | Predicted | Expected | Status |
|---------|----------|-----------|----------|--------|
| `pos_mid_sentence_paragraph` | positive | [(2, 1)] | [(2, 1)] | PASS |
| `pos_furniture_between_pages` | positive | [(4, 1)] | [(4, 1)] | PASS |
| `pos_table_same_shape` | positive | [(2, 1)] | [(2, 1)] | PASS |
| `neg_complete_sentence` | negative | [] | [] | PASS |
| `neg_new_heading_breaks_chain` | negative | [] | [] | PASS |
| `neg_same_page_columns` | negative | [] | [] | PASS |
| `neg_table_to_text` | negative | [] | [] | PASS |
| `neg_table_shape_mismatch` | negative | [] | [] | PASS |
| `neg_document_page_reset` | negative | [] | [] | PASS |
| `neg_repeated_header_per_page` | negative | [] | [] | PASS |

## Evidence diagnostics (predicted links)

```
  - evidence [2<-1]: pages 1->2: block 1 ends mid-sentence ('...s, and potentially other')
  - evidence [4<-1]: pages 1->2: block 1 ends mid-sentence ('... continues into the next')
  - evidence [2<-1]: table shape match (3 cols) across pages 1->2
```

## Scores

| Metric | Value |
|--------|-------|
| True positives | 3 |
| False positives | 0 |
| False negatives | 0 |
| Precision | 1.00 |
| Recall | 1.00 |
| F1 | 1.00 |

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
