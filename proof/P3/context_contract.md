# P3-T04 Context Contract — labeled C1–C8 assembly under token budget

Task: TASKS.md P3-T04 · PRD §7.4 FR-RET-6, §7.2 FR-CHK-7, §10 · Decisions D-F05, D-F06
Module: `apps/api/services/context.py` · Tests: `tests/test_context_assembly.py` (15, offline)
Proof data: `proof/P3/context_examples.json` (generated from the real module, 0 hosted calls)

## 1. The contract

`assemble_context(ranked, *, sources, by_row_id, budget=None) -> AssembledContext`

- **Input**: the final reranked candidates (P3-T03 output, 8 after the 30→8 rerank),
  plus source chunks keyed by `(document_id, chunk_id)` — chunk IDs are unique only
  within a document (migration 0004) — and a `row_id` index for link resolution.
- **Labels**: ranked primaries are labeled `C1..C8` in rank order. Labels are
  model-facing only and stable across runs; `document_id`, `chunk_id`, and `row_id`
  travel alongside and are never conflated with labels (tested: label `"C1"` vs
  `chunk_id "abc-123"` vs `document_id 42` in one chunk).
- **Neighbors**: join ONLY through explicit `continues_from` links (chunks.continues_from
  → chunks.id, FR-CHK-7 heuristic links). Adjacency is never inferred from page numbers
  or chunk-ID sequences (tested). Chains are capped at one hop: the predecessor's own
  predecessor is not followed, so continuation cycles cannot hang or duplicate
  (tested: A↔B cycle yields `["A", "B"]`, each once). A neighbor shared by two ranked
  chunks joins once; the second sighting counts as `duplicate_neighbors_skipped`
  (tested). A link to a nonexistent row is recorded in `missing_neighbor_links` and is
  not fatal (tested).
- **Budget**: `used + token_count <= budget` per chunk, whole-chunk inclusion only —
  text is never truncated and table rows are never cut (tested with a 5000-char
  table chunk at budget 1000: included verbatim). Budget arithmetic uses the stored
  per-chunk `token_count`, so it is language-agnostic: Hindi/Marathi chunks are counted
  in tokens, not characters (tested). `budget=None` reads the frozen
  `context_token_budget` (default 8000, `config/retrieval.yaml`, validated positive by
  `load_retrieval`); recalibration lands with P5.
- **No silent drops**: every ranked chunk ends up either included or in
  `trace["excluded"]` with a reason — `missing_source` or `budget_exceeded` — and kind
  (`primary`/`neighbor`). Included ∪ excluded = ranked set, disjoint (tested).
  Neighbors must also fit the budget; an over-budget neighbor is excluded with
  `kind: "neighbor"` (tested). Exact-fit boundary: 200-token budget with two 100-token
  chunks includes both; 199 excludes the second (tested).

## 2. Trace persisted for the query trace

| Key | Shape | Meaning |
|---|---|---|
| `labels` | `{C1: chunk_id, ...}` | model-facing label → database identity |
| `excluded` | `[{chunk_id, document_id, reason, kind}]` | every ranked chunk not included, with reason |
| `neighbors_added` | `[{chunk_id, for_chunk_id}]` | linked neighbors joined, in join order |
| `duplicate_neighbors_skipped` | int | neighbor already in context |
| `missing_neighbor_links` | `[{row_id, for_chunk_id}]` | `continues_from` pointing at a nonexistent row |

## 3. Test matrix (15 tests, all offline — conftest blocks network)

| Test | Contract point |
|---|---|
| `test_labels_c1_to_c8_in_rank_order` | C1..C8 in rank order, used 800/1000 |
| `test_neighbor_added_only_through_continues_from` | linked neighbor joins, label None, verbatim text |
| `test_no_inferred_adjacency_from_pages_or_chunk_numbers` | page/ID adjacency creates no neighbors |
| `test_continuation_chain_adds_only_one_hop` | Z (two hops) never joins |
| `test_cycle_between_continuation_links_is_safe` | A↔B cycle: each once, no hang |
| `test_duplicate_neighbor_shared_by_two_ranked_chunks_joins_once` | joins once, counter = 1 |
| `test_missing_neighbor_link_is_recorded_not_fatal` | `{row_id: 404, for_chunk_id}` recorded |
| `test_missing_source_is_excluded_with_reason` | `missing_source`, labels still C1-only |
| `test_budget_boundary_exact_fit_includes_one_over_excludes` | 200 fits / 199 excludes |
| `test_budget_is_never_exceeded_and_text_is_never_truncated` | 5000-char table chunk verbatim |
| `test_every_ranked_chunk_is_included_or_excluded_with_a_reason` | partition, no overlap, reasons closed set |
| `test_labels_and_ids_are_distinct_and_stable_across_runs` | first == second; label vs IDs vs text |
| `test_multilingual_token_counts_drive_the_budget` | 600 fits / 599 excludes, token counts not chars |
| `test_neighbor_must_also_fit_the_budget` | excluded neighbor: `(budget_exceeded, neighbor)` |
| `test_default_budget_comes_from_frozen_config` | default budget == frozen config value |

## 4. Results

- `tests/test_context_assembly.py`: **15 passed** (RED verified first: ImportError on
  `apps.api.services.context` before the module existed).
- Full offline suite: see closure entry in TASKS.md (641 passed / 8 skipped expected).
- Ruff: clean. `scripts/check.py`: clean.
- Zero hosted calls anywhere in this task.

## 5. GREEN-phase note

One test fixture bug found during GREEN (not an implementation bug): the
`test_labels_and_ids_are_distinct_and_stable_across_runs` fixture keyed its `sources`
mapping by `(1, "abc-123")` while the source and ranked candidate carried
`document_id=42`. The key contract is `(document_id, chunk_id)`; the fixture was
corrected to `(42, "abc-123")`. Implementation untouched.