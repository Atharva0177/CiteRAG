# Evaluation methodology (P5)

This document maps the evaluation tooling in `packages/eval/` to the §4
quality gates and the committed P5 proof artifacts. It is the entry point
for reproducing any number in `proof/P5/`.

## Gold dataset

- `packages/eval/gold/final_v1.jsonl` — 100 items, rev 3
  (sha256 `af5fdfbe…98bc42`, D-P5-06 citation-source revision).
  Composition: 35 factoid, 25 table, 15 multi-passage, 10 cross-document,
  15 unanswerable; 12 hi/mr items. ≥15% unanswerable floor met via the
  050→101 swap (P5-T01).
- Owner-reviewed sample: `proof/P5/gold_sample_review.md` (11/11 approved).
- Draft history: `packages/eval/gold/draft_v1.jsonl` (rows 20-era runs).

## The eight §4 metrics

Computed by `packages/eval/run_full.py` over a corpus of per-item traces
(`corpus.jsonl` + `answers/<item_id>.json`), judged correctness added by
`packages/eval/judge_answers.py`:

| Metric | Definition | Denominator |
|---|---|---|
| Recall@8 (chunk & page) | gold chunk (and page span) in final 8 | answerable items |
| MRR | reciprocal rank of first gold chunk | answerable items |
| Citation precision | displayed citations supported & matching gold source | displayed citations |
| Citation recall | gold citations present in displayed set | gold citations |
| Unsupported claim rate | claims not `supported` after entailment | verified claims |
| Refusal accuracy | unanswerables correctly refused | unanswerable items |
| Answer correctness | judge mean (0/0.5/1) | judged answers |
| Latency p50/p95 | per-stage and total answer latency | answered queries |

Answer/refusal denominators are kept separate (D-F11). Non-gate diagnostics
(citation coverage, answerable coverage) are reported alongside but never
substitute for a gate.

## Pipeline stages measured

rewrite → retrieval (dense + lexical, scoped) → RRF fusion → rerank →
context assembly → abstention gate → answer → verify (structural, quote
gate, entailment) → citation resolution. Each stage's latency and decisions
are recorded per item in the trace (`latency_ms`, `abstention`,
`verifier_records`, `citations`).

## Tooling map (`packages/eval/`)

| Module | Purpose |
|---|---|
| `run_full.py` | full corpus → `full_metrics.json` (eight metrics + provenance) |
| `judge_answers.py` | LLM-judge answer correctness (checkpoint + `--resume`; D-P5-07 model) |
| `target_report.py` | P5-T07 baseline generator: checks the eight §4 targets against a committed eval-run row and renders the pass/fail table |
| `error_analysis.py` | per-item stage attribution for retrieval misses (closed error-code set) |
| `retrieval_metrics.py` | Recall@8/MRR from traces (P3-T07 origin) |
| `citation_metrics.py` | citation precision/recall/unsupported + audit corpus |
| `calibrate_abstention.py` | abstention threshold calibration (D-P5-01) |
| `calibrate_quotes.py` | quote-gate calibration (D-P5-02) |
| `ablate_all.py` / `ablate_retrieval.py` | ablation grids (verifier-off, single-parse, rerank/hybrid toggles) |
| `human_audit.py` + `storage/p5_audit_handoff.py` | 20% stratified human audit worksheet + judge/human join |
| `finalize_gold.py` | gold-set freeze tooling (P5-T01) |

## Reproducing the P5 baseline

```bash
# baseline target check (row 24 of proof/P5/eval_run_rows.jsonl)
python -m packages.eval.target_report --row-id 24

# tests for the generator (incl. committed-data check)
python -m pytest tests/test_target_report.py
```

Full re-generation of rows 23/24 requires the live hosted stack
(DATABASE_URL + CITERAG_ALLOW_LIVE_NIM gates) and the local vLLM
embed/rerank servers — see `proof/P5/bundled_run/gate_report.md` for the
exact provenance of the committed run.

## Artifact layout (`proof/P5/`)

- `eval_run_rows.jsonl` — index of every eval_runs row (20–33) with
  key metrics + provenance (config hash, git SHA, corpus/gold sha256).
- `bundled_run/` — row 23/24 corpus, answers, `full_metrics*.json`,
  `gate_report.md`, blind audit worksheet (`audit/`).
- `judge/` — raw judgments, judge scores, language summary (row 24).
- `ablation_runs/`, `ablations.md`, `ablation_metrics.csv` — P5-T05 grid
  (rows 25–33) and verifier-off (row 29).
- `baseline.md`, `worst_15.md`, `target_decisions.md` — P5-T07 deliverables.

## Change control

Any prompt/model/threshold/chunking change requires a decision record with
config hash + git SHA + an eval re-run (DECISION.md). Target values in §4
may only change inside a formally reopened P5 with new evidence, written
reason, and owner approval — never silently (D-F11 point 5, D-P5-03).