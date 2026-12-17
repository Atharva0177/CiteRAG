# P3-T07 — LLM-free retrieval metrics: validation proof

Task: TASKS.md P3-T07 (branch `p3-t07-retrieval-metrics`).
Spec: compute chunk- and page-level Recall@k and MRR from stored candidate/rerank
traces **without answer/judge LLM calls**; validate against hand-worked examples;
record dataset/config versions, config hash, git SHA, per-question diagnostics;
export slices by category/language/document; byte-stable replay.

Decisions honored: D-F10 (reproducibility — config hash + git SHA per run;
observability — trace contents per PRD §8), D-F11 (initial metric definitions
preserved exactly; Recall@k/MRR at chunk and page level from stored traces
without an LLM).

## 1. Documented formulas

Source of truth: `packages/eval/retrieval_metrics.py` module docstring; enforced
by `tests/test_retrieval_metrics.py` (17 tests, offline, network blocked by
conftest).

| Case | Formula |
| --- | --- |
| Recall@k (chunk, binary per item) | `1.0` if any gold `chunk_id` appears in the stored final-`k` rerank order (default k=8), else `0.0`. Stored `rerank_rank` is authoritative; metrics never re-rank (ties break by stored order). |
| Recall@k (page, binary per item) | `1.0` if any candidate page span `[page_start, page_end]` overlaps any gold `page_no` within the final-`k` window, else `0.0`. |
| MRR | `1 / rank` of the first gold chunk in stored rerank order; `0.0` if no gold chunk appears. Corpus MRR = mean over items. |
| Multiple valid sources | Any single gold source hit counts (gold schema allows multiple `expected_sources`). |
| Unanswerable items | `expected_sources == []`: excluded from every denominator; counted as `unanswerable_total`. |
| Missing final eight | Trace stores fewer than `k` candidates: metric evaluates against the stored list length; never padded. |
| Missing trace | Answerable item with no stored trace: conservative miss (`chunk_hit=false`, `rr=0.0`), counted as `missing_trace_total` — a broken pipeline can never inflate metrics. |
| Zero denominators | No evaluable item at a level ⇒ metric is `null` (JSON), never a division error. |
| `chunk_ids: null` sources | Contribute page-level gold only; chunk metric `null` (gold schema permits null until chunk-level gold exists). |
| Corpus aggregation | Mean of per-item binary hits / reciprocal ranks over evaluable items. |

## 2. Hand-worked example (exact fractions)

Example data: `proof/P3/eval_trace_example.json` (3 gold items: 2 traced, 1
unanswerable).

- **Item gold-draft-v1-001** (factoid, en, doc 1; gold `chunk-0000`, page 1):
  trace stores 8 candidates; gold at stored rank 3.
  chunk hit = 1 (3 ≤ 8); page hit = 1 (span 1–1 covers page 1); RR = 1/3.
- **Item gold-draft-v1-002** (table, hi, doc 2; gold `t-1`, page 3):
  trace stores only 5 candidates (missing final eight); gold absent; page spans
  {1},{1},{2},{4},{5} do not cover page 3.
  chunk hit = 0; page hit = 0; RR = 0.
- **Item gold-draft-v1-003** (unanswerable): excluded from all denominators.

Hand calculation:

```
recall@8 chunk = (1 + 0) / 2 = 1/2 = 0.5
recall@8 page  = (1 + 0) / 2 = 1/2 = 0.5
MRR            = (1/3 + 0) / 2 = 1/6 = 0.166666...
```

Computed report (verified equal to the exact fractions above, tolerance 1e-12;
byte-identical on replay):

```json
{"dataset":"draft_v1","items_evaluated_chunk":2,"items_evaluated_page":2,"items_total":3,"k":8,"missing_trace_total":0,"mrr":0.16666666666666666,"per_item":[{"category":"factoid","chunk_hit":1.0,"document_ids":[1],"final_count":8,"item_id":"gold-draft-v1-001","language":"en","missing_trace":false,"page_hit":1.0,"reciprocal_rank":0.3333333333333333,"unanswerable":false},{"category":"table","chunk_hit":0.0,"document_ids":[2],"final_count":5,"item_id":"gold-draft-v1-002","language":"hi","missing_trace":false,"page_hit":0.0,"reciprocal_rank":0.0,"unanswerable":false},{"category":"unanswerable","chunk_hit":null,"document_ids":[],"final_count":0,"item_id":"gold-draft-v1-003","language":"en","missing_trace":false,"page_hit":null,"reciprocal_rank":null,"unanswerable":true}],"recall_at_k_chunk":0.5,"recall_at_k_page":0.5,"slices":{"category":{"factoid":{"mrr":0.3333333333333333,"n":1,"recall_at_k_chunk":1.0,"recall_at_k_page":1.0},"table":{"mrr":0.0,"n":1,"recall_at_k_chunk":0.0,"recall_at_k_page":0.0}},"document":{"1":{"mrr":0.3333333333333333,"n":1,"recall_at_k_chunk":1.0,"recall_at_k_page":1.0},"2":{"mrr":0.0,"n":1,"recall_at_k_chunk":0.0,"recall_at_k_page":0.0}},"language":{"en":{"mrr":0.16666666666666666,"n":2,"recall_at_k_chunk":0.5,"recall_at_k_page":0.5},"hi":{"mrr":0.0,"n":1,"recall_at_k_chunk":0.0,"recall_at_k_page":0.0}}}}
```

Slices exported by category, language, and document (item counted under every
document it expects sources from), ready for P3-T08 error analysis.

## 3. Byte-stable replay

`report_to_json` serializes with `sort_keys=True`, fixed separators, ASCII
output. Recomputing the report from the same traces produces identical bytes
(asserted in `tests/test_retrieval_metrics.py::test_byte_stable_replay` and in
the generation script for this proof).

## 4. End-to-end harness run (offline, zero hosted calls)

`python -m packages.eval.run_retrieval --gold <gold.jsonl> --traces
<traces.jsonl> --config config --git-sha p3-t07-demo --out <row.json>` produced
an `eval_runs` row with exactly the PRD §8 columns:

- `config_hash`: sha256 over every file under `config/` (sorted by relative
  path; any config change changes the hash) — demo run hash prefix
  `96fc2a603c789882…`
- `git_sha`: `p3-t07-demo` (injected; defaults to `git rev-parse HEAD`,
  `unknown` when git is unavailable)
- `metrics_json`: the report above (round-trips through JSONB)
- `created_at`: UTC ISO timestamp

DB round-trip verified against a throwaway PostgreSQL (`citerag_pgtest`,
dropped after): migration `0007_eval_runs` applied via
`apps.api.db.migrate.up`, one row inserted through `write_eval_run`, and
`metrics_json->>'recall_at_k_chunk'` / `->>'mrr'` read back as `0.5` /
`0.16666666666666666`.

## 5. Test and check evidence

- `pytest tests/test_retrieval_metrics.py` → 17 passed (offline; conftest
  blocks the network, so no hosted call is possible in this file).
- `scripts/check.py` → 674 passed, 8 skipped, 1 third-party warning
  (starlette/anyio deprecation); ruff clean; `git diff --check` clean.
- PG-gated suite (`CITTERAG_PG_DSN` set, throwaway DB) → 153 passed, 0 skipped,
  including `test_upgrade_downgrade_on_empty_postgres` now applying and
  dropping `0007_eval_runs` on a real PostgreSQL.

## 6. Acceptance mapping

- **Recall@8 and first-gold reciprocal rank match independent calculations** →
  §2 exact-fraction hand calculation equals the computed report.
- **Traces and eval rows fully identify code/config/data used** → eval_runs row
  carries config hash (D-F10), git SHA, dataset version (`draft_v1` in the
  report), k, denominators, and per-item diagnostics; migration 0007 stores the
  PRD §8 columns.
- **No answer/judge LLM calls** → the metrics module and runner import no
  gateway; conftest network blocking is active for the whole test file.

Regeneration: the example file `proof/P3/eval_trace_example.json` is the input;
the report above is its exact output under `packages.eval.retrieval_metrics`.