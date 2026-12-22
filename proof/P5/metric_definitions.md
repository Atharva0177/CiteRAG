# P5-T02 — Metric definitions and harness validation

Task: [P5-T02](../../TASKS.md#p5-t02) · Decisions: [D-F10](../../DECISION.md#d-f10), [D-F11](../../DECISION.md#d-f11) · PRD §4, §8, §13

Harness: `packages/eval/metrics.py` (formulas + composition),
`packages/eval/schemas.py` (input + provenance validation),
`packages/eval/run_full.py` (driver), `tests/test_eval_metrics.py` (18 formula
tests on hand-labeled sets). All pure: stored traces in, numbers out. No LLM,
no gateway, no network.

## The eight §4 metrics

| Metric | PRD §4 gate | Formula (as implemented) | Source module |
|---|---|---|---|
| chunk Recall@8 | ≥ 0.90 | Binary per item: 1.0 when any gold chunk id appears in the final 8 stored rerank results; corpus mean. Unanswerable items excluded from denominators; missing/empty traces are conservative misses (0.0), never silently dropped. | `retrieval_metrics.compute_metrics` (P3-T07, reused) |
| page Recall@8 | ≥ 0.90 | Binary per item: 1.0 when any candidate page span `[page_start, page_end]` overlaps any gold `page_no` within the final 8. | `retrieval_metrics` (reused) |
| MRR | ≥ 0.75 | `1 / rank` of the first gold chunk in stored rerank order; 0.0 when absent; corpus mean. Metrics never re-rank — stored `rerank_rank` is authoritative. | `retrieval_metrics` (reused) |
| citation precision | ≥ 0.95 | Displayed citation chips whose resolved `(document_id, chunk_id)` identity is in the item's gold `expected_sources`. Chips cite context labels; `trace.context.labels` resolves label → stored chunk id, so matching is exact, never heuristic. Unresolvable labels count as displayed-but-unmatched. | `citation_metrics.citation_precision` (P4-T08, reused) |
| citation recall | ≥ 0.98 | Fraction of displayed factual claims (`type: "claim"`) carrying at least one citation chip (chip `claim_index` match; position fallback per the audit rule). | `metrics.citation_recall` (new) |
| unsupported claim rate | ≤ 3% | Verifier `unsupported` verdicts over all initial factual claims, all attempts counted. `failed`/`unavailable` claims are counted separately — fail-closed, not judged unsupported. | `citation_metrics.unsupported_claim_rate` (reused) |
| refusal accuracy | ≥ 0.90 | Unanswerable gold items (empty `expected_sources`) with `outcome == "refusal"`, over **every** unanswerable gold item: a missing corpus record counts against (listed in `no_record`). Over-refusals of answerable items are reported separately (`over_refusals`) and never enter the denominator. | `metrics.refusal_accuracy` (new) |
| answer correctness | ≥ 0.85 | Mean of Ultra judge scores (0..1) over answered items. Judge input is an optional JSONL (`{item_id, score}`); without it the status is `not_judged` and the value `None` — the harness never fabricates a correctness number. Partial coverage is reported as `partial` with `missing_items`. | `metrics.answer_correctness` (new) |

### Query latency (question → verified answer)

- Per-stage p50/p95 over `trace.latency_ms`: `rewriting`, `retrieving`,
  `reranking`, `verifying`, `answering`, `total`. `total` is the
  question-to-verified-answer latency the PRD p95 ≤ 30 s gate applies to.
- **Nearest-rank percentiles**: the `ceil(q/100 · n)`-th sorted value —
  deterministic and hand-computable; empty population → `null`.
- Populations separated: `answer` vs `refusal`, each with its own `n`
  denominator; `failures` are counted, never folded into either. Per-stage
  `n` tracks records actually carrying that stage.
- Gateway call counts per role ride in each corpus record's
  `trace.gateway_calls` (D-F10 observability) and are reported unmodified.
- `latency.by_language` slices keep hi/mr results separate (D-F11).

## Provenance (D-F10) — fail explicitly

`run_full.py` refuses to run when any of these is missing or dirty
(`schemas.validate_provenance` → `ProvenanceError`):

- `config_hash` — sha256 over every file under `config/`, sorted by path
  (reused from `run_retrieval.config_hash`).
- `git_sha` — real HEAD SHA; `"unknown"` fails the run.
- `gold_sha256` / `corpus_sha256` — dataset identity of both inputs.
- model identities — `embed`, `rerank`, `answer`, `verify` from the corpus
  traces' `trace.models`.
- prompt versions — `trace.rewrite.prompt_version` values.

Corpus records referencing unknown gold ids, duplicate record ids, missing
keys, or invalid outcomes fail via `validate_records`. The `eval_runs` row
(migration 0007) embeds the full result (provenance + metrics) as
`metrics_json`; writing happens only with an explicit `--dsn`.

## Reconciliation

Every aggregate is re-derived from the per-question rows
(`payload["per_item"]`): citation recall/precision, refusal accuracy
denominators, latency population sizes and p95. `metrics.reconcile` returns
violation strings; `run_full` raises instead of emitting an unreconciled
report. Byte-stable serialization (sorted keys, fixed separators, ASCII) —
same inputs, identical bytes.

## Validation evidence (2026-12-22)

- **Unit tests** (TASKS Verify: "unit-test every formula on hand-labeled
  small sets"): `tests/test_eval_metrics.py` — 18 tests, all green; full
  suite 1009 passed / 8 skipped; ruff clean.
- **Judge-free replay** (TASKS Verify: "replay full run without judge"):
  `python -m packages.eval.run_full --gold packages/eval/gold/draft_v1.jsonl
  --corpus proof/P4/corpus.jsonl` over the stored 36-record P4 corpus.
  Reconciliation passed; result stored as `eval_runs` row and summarized in
  [`eval_run_rows.jsonl`](eval_run_rows.jsonl).
- **Replay caveat**: the P4 corpus covers 36 of 100 draft-gold items, so the
  replay's retrieval/refusal denominators include conservative misses for
  the 64 absent records (by design — a partial corpus can only depress
  metrics, never inflate them). Replay numbers are harness-validation
  evidence, **not** the P5 gate baseline.
- **Live 100-question run + Ultra judge + 20% human audit** remain pending:
  local embed/rerank GPU servers are stopped (owner choice) and the run
  needs owner approval for quota. `answer_correctness` reports `not_judged`
  until judge scores exist.
