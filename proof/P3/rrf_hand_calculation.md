# P3-T03 Proof — RRF k=60 hand calculation and 30 → 8 rerank path

**Task:** [TASKS.md §P3-T03](../../TASKS.md) — merge with Reciprocal Rank Fusion
constant 60; rerank top 30 merged candidates and keep top 8; persist every
ranking stage in the query trace.
**Decisions:** D-F06 (k=60, 40+40 → 30 → 8), D-P0-05 (rerank route/capacity/scale
measured in P0: capacity ≥31, logits in [−4.1254, −0.6472] observed; product
semantics fixed regardless).
**Hosted calls:** zero. Rerank responses in these proofs come from in-memory
fakes; the real route was measured and recorded at P0 (`config/models.yaml`
`rerank.measured`, `proof/P0/t05_run4/model_limits.md`).

## The formula, hand-calculated

For a chunk appearing in ranked lists, its fused score is

```
rrf(chunk) = Σ_lists  1 / (k + rank_in_list),    k = 60
```

Raw dense cosine scores and lexical `ts_rank` values are **never** used in the
sum — only ranks — so incomparable scales cannot leak into the fusion (D-F06).

### Fixture (from `tests/test_rrf.py::test_hand_calculated_overlap_and_disjoint_lists`)

Dense ranks: A=1, B=2, C=3. Lexical ranks: C=1, D=2.

| chunk | terms | exact score | decimal |
|-------|-------|-------------|---------|
| C | 1/(60+3) dense + 1/(60+1) lexical | 1/63 + 1/61 | ≈ 0.032266 |
| A | 1/(60+1) dense only | 1/61 | ≈ 0.016393 |
| B | 1/(60+2) dense only | 1/62 | ≈ 0.016129 |
| D | 1/(60+2) lexical only | 1/62 | ≈ 0.016129 |

Shared chunk C sums both terms and outranks every single-list chunk. B and D
tie exactly at 1/62; the tie breaks by `(document_id, chunk_id)` — B is doc 1,
D is doc 2, so **C, A, B, D**. The test compares each `rrf_score` against the
exact `Fraction` converted to float, not against a value produced by the
implementation.

### Tie and overlap rules exercised by the tests

- **Overlap:** `test_shared_chunk_sums_both_lists` — one chunk at rank 1 in both
  lists scores exactly 2 × 1/61 and carries both stages' rank/score fields.
- **Ties:** `test_ties_break_deterministically_by_document_then_chunk` — equal
  scores order by document then chunk; repeated runs are identical (frozen
  comparison of the whole list).
- **Cap:** `test_fusion_caps_at_top30_with_ranks` — 50 dense chunks fuse to
  exactly 30 with `rrf_rank` 1..30; the default limit equals the frozen
  `candidates_top_k` from `config/retrieval.yaml` (asserted against the loader,
  not hardcoded twice).
- **Empty/disjoint:** empty lists → `[]`; single-list chunks carry only their
  own stage's fields (`dense_* = None` for lexical-only chunks and vice versa).
- **Constant:** `RRF_K == 60`; a custom `k=10` run reproduces 1/11 and 1/12 by
  hand, proving k is a parameter of the formula, not baked into it.

## The 30 → 8 path

`tests/test_rerank.py::test_rerank_keeps_top8_with_ranks_and_scores_tracing_to_fused`
fuses 30 candidates, serves a full-coverage ranking from a fake gateway, and
asserts:

- exactly **8** candidates survive, with `rerank_rank` 1..8;
- the response order is authoritative — expected chunk IDs are computed
  independently from the fixture's `rankings[i]["index"]` mapping;
- `rerank_score` equals the returned logit exactly;
- **every final ID traces back to a merged candidate** (`⊆ fused IDs`);
- the request body matches the measured contract: `model` from frozen
  `config/models.yaml` `rerank.model`, `query: {"text": …}`,
  `passages: [{"text": …}]`, `truncate: "NONE"` from `rerank.request.truncate`.

Concrete end-to-end output (30 in → 8 out, real modules, fake gateway):
[`rerank_trace.json`](rerank_trace.json) → `thirty_to_eight_example`.

## Failure behavior (D-F10: rerank has no named fallback)

All of these raise `RetrievalError` and never silently degrade — covered by
`test_gateway_failure_raises_retrieval_error` and the 8-case
`test_malformed_rankings_raise_retrieval_error` parametrization:

- gateway transport failure;
- response model differs from the approved contract;
- missing / non-list `rankings`; wrong length;
- duplicate indices, missing indices, out-of-range indices;
- non-numeric logit; ascending logits (violates the measured non-increasing order).

Capacity guard: more than 30 fused candidates is rejected **before** any call
(`test_more_than_thirty_candidates_rejected_without_a_call`); an empty fused
list short-circuits with zero hosted calls.

## Query trace persistence (step 3)

`build_query_trace` merges the P3-T02 retrieval trace with both new stages;
`test_query_trace_persists_every_ranking_stage` asserts every key:

| stage | persisted fields |
|-------|------------------|
| retrieval (P3-T02) | `collection_id`, `doc_ids`, `embed_model`, `gateway_calls`, `dense_top_k`, `lexical_top_k` |
| fusion | `rrf_k` (60), `fused_count`, `candidates_top_k` (30) |
| rerank | `rerank_model`, `rerank_input_count`, `rerank_output_top_k` (8), `rerank_latency_ms`, `rerank_gateway_calls`, `total_gateway_calls` |
| per candidate | dense rank/score, lexical rank/score, `rrf_rank`/`rrf_score` (input side), `rerank_rank`/`rerank_score` (output side), page/section/chunk-type provenance |

`rerank_output_top_k` and `candidates_top_k` in the trace are asserted equal to
the frozen `config/retrieval.yaml` values via `load_retrieval()`.

## Results

```
$ python -m pytest tests/test_rrf.py tests/test_rerank.py -q
28 passed in 0.17s
$ python -m ruff check .
All checks passed!
```

Full offline suite and `scripts/check.py`: recorded in the P3-T03 closure
(TASKS.md). No PG-gated tests are required for this task — fusion and rerank
are pure computation over in-memory contracts.