# P5 baseline — all eight §4 targets vs measured results

**Task:** P5-T07 step 1. **Generator:** `packages/eval/target_report.py`
(table below is its output for row 24; regenerate with
`python -m packages.eval.target_report --row-id 24`). Tests:
`tests/test_target_report.py` (8 passed, including a committed-data check
that row 24 passes all eight targets).

## Identities

| Identity | Value |
|---|---|
| Generation run | eval_runs row **23** (`citerag_gold` PG), bundled live 100-question re-evaluation |
| Judged re-score | eval_runs row **24** (judge qwen4-35b-a3b per D-P5-07, 65/65 judged) |
| Git SHA (generation) | `30a67d376fc2b258aca07f620965f4dad98d4bd9` |
| Config hash (row 24) | `85abc36119dd8947ec84ea74517824dc6422703e9e0865bdbf7d00f1d266e89c` |
| Gold dataset | `packages/eval/gold/final_v1.jsonl` rev 3, sha256 `af5fdfbe…98bc42` (D-P5-06) |
| Corpus | `proof/P5/bundled_run/corpus.jsonl`, sha256 `0eb3b570…4700d923` |
| Models | answer `nemotron-3.5-super-vl-120b-a12b`; rewrite/verify `nemotron-3.5-lightning-30b-a3b`; embed `nemotron-3.5-embed-8b-local`; rerank `nemotron-3.5-rerank-8b` |
| Abstention pin | −2.423404 (`p5-t03-v1`, D-P5-01) · quote gate 92 (D-P5-02, run label `p5-t04-v2`) · verify prompt `p4-t04-verify-v2` (D-P5-04) |
| Raw rows | `proof/P5/eval_run_rows.jsonl` · traces `proof/P5/bundled_run/corpus.jsonl` + `answers/` · judgments `proof/P5/judge/` |

## §4 target check (row 24)

| Metric | Target | Value | Denominator | Verdict |
|---|---|---|---|---|
| Recall@8 (chunk) | ≥ 0.90 | **1.0000** | 85 answerable items (chunk & page) | PASS |
| MRR | ≥ 0.75 | **0.9863** | 85 answerable items | PASS |
| Citation precision | ≥ 0.95 | **0.9681** | 94 citations (91 supported) | PASS |
| Citation recall | ≥ 0.98 | **1.0000** | 92 gold citations (92 cited) | PASS |
| Unsupported claim rate | ≤ 3% | **0.0000** | 7 verified-unavailable claims | PASS |
| Refusal accuracy | ≥ 0.90 | **1.0000** | 15 unanswerable items (15/15) | PASS |
| Answer correctness | ≥ 0.85 | **0.9231** | 65 judged answers | PASS |
| Latency p95 (answer total) | ≤ 30 s | **14.86 s** | 65 answered queries (p50 6.03 s) | PASS |

**Scoreboard: 8 PASS / 0 FAIL.** Same table in
`proof/P5/bundled_run/gate_report.md` (row 23/24 cross-check).

## Population and denominators

100 gold items → **65 answers, 35 refusals, 0 failures**, 0 audit violations
(034 violation root-caused as reviewed false positive — gate_report.md).
Answer and refusal denominators kept separate per D-F11.

- 20 of 35 refusals are over-refusals of answerable items →
  **answerable coverage 65/85 = 0.765**. Documented tradeoff of the
  fail-closed abstention design (D-P5-01); worst-15 analysis
  (`worst_15.md` Group B) is the evidence base for any recalibration.
- Retrieval metrics (Recall@8, MRR) are computed over the 85 answerable
  items; refusal accuracy over the 15 unanswerables; correctness over the
  65 judged answers.

## Per-language answer correctness (row 24 judge)

| Language | Mean | n | Note |
|---|---|---|---|
| en | 0.9224 | 58 | — |
| hi | 1.0000 | 4 | small slice — indicative |
| mr | 0.8333 | 3 | small slice — indicative; worst-15 item 069 (mr) answered in English, content-correct |
| combined | 0.9231 | 65 | gate metric |

Slice sizes are small for hi/mr; treat as indicative until the 20% human
audit join (worksheet committed blind at `proof/P5/bundled_run/audit/`).

## Non-gate diagnostics (recorded, not gates)

- **Citation coverage 77/90 = 0.8556** — 13 label-granularity misses
  (table-part adjacency, e.g. 075/084 chunk-vs-table-part pairs). Outside
  the rev-3 revision scope; disposition under D-P5-03 / P5-T07 in
  `target_decisions.md`.
- **Latency detail:** answering p95 6.50 s, verifying p95 7.16 s,
  reranking p95 0.63 s, retrieving p95 0.26 s. Slowest single item: 084 at
  22.37 s (strict-regeneration path), still under the 30 s target.

## Verdict

All eight §4 targets are met by the committed baseline. No target
recalibration is required; residual limitations and per-miss dispositions
are recorded in `proof/P5/target_decisions.md` under D-P5-03.