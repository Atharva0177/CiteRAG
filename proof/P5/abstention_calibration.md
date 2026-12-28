# P5-T03 — Abstention threshold calibration (D-P5-01 resolution)

**Date:** 2026-12-22 · **Branch:** `feat/p5-t02-metrics` @ `099a2d8` (+ uncommitted pin) ·
**Module:** [`packages/eval/calibrate_abstention.py`](../../packages/eval/calibrate_abstention.py) ·
**Decision:** [D-P5-01](../../DECISION.md#d-p5-01) resolved · **Gate:** PRD §4 refusal accuracy ≥ 0.90, §7.4 FR-RET-5

## Selected operating point

| Field | Value |
|---|---|
| **Threshold** | **-2.423404** |
| **Version pin** | `p5-t03-v1` (pinned with the value in `config/retrieval.yaml`) |
| Refusal accuracy (all / fit / holdout) | **15/15 = 1.0** / 4/4 = 1.0 / 11/11 = 1.0 |
| Coverage (all / fit / holdout) | 0.788 (67/85) / 0.762 / 0.814 |
| False refusals / false acceptances (all) | 13 / 0 |
| Selection rule | maximize fit-split coverage subject to fit refusal accuracy ≥ 0.90; tie-break: fewer false refusals, then smaller threshold |

Gate semantics replayed exactly as production (`apps/api/services/abstention.py`):
refuse only when `top_score < threshold` (equal passes); missing/unusable top
score refuses (`no_candidates` / `invalid_score` paths).

## Data provenance

- Source: 100-item live run corpus [`proof/P5/full_run/corpus.jsonl`](full_run/corpus.jsonl),
  sha256 `fcc0bd0822902136ca625fb4fa47f30a8ef9f15734d3fcdfa37880e97a14a246`
  (eval_runs row 21, gold `final_v1`, git `099a2d8`).
- Label join: gold `answerability` (chunk+page both `answerable` → answerable;
  85 answerable / 15 unanswerable). Score join: `trace.retrieved` rank-1
  `rerank_score` (never list position); no missing/unusable scores in this run.
- Score scale: local NVFP4 reranker logits, all negative; P0-measured range
  [-4.1254, -0.6472] (D-P0-05). Sweep assumes **no scale** — candidates are
  midpoints of observed scores plus both ends, so the curve spans exactly the
  separation points that can change a decision.
- Every labeled item is persisted: [`abstention_labeled_scores.jsonl`](abstention_labeled_scores.jsonl)
  (100 rows, sorted by item_id). Full curve: [`abstention_curve.csv`](abstention_curve.csv)
  (candidates × {fit, holdout, all}). Machine-readable selection:
  [`abstention_selection.json`](abstention_selection.json).

## Leakage-safe selection

Deterministic split: `sha256(item_id)` parity → fit 46 / holdout 54
(unanswerables split 4 fit / 11 holdout — imbalanced; see limitations).
Threshold selected on the **fit** split only; holdout measured at the
selected point, never selected on.

## Curve at decision-relevant operating points (all-items rows)

| Threshold | Coverage | Refusal acc | False ref | False acc | Note |
|---|---|---|---|---|---|
| -2.679396 | 0.894 | 0.866 | 3 | 2 | misses 098+056 |
| -2.526210 | 0.847 | 0.933 | 7 | 1 | misses 056 only; **passes §4 gate**; fit evidence 0.75 → not selectable under the stated rule |
| -2.432263 | 0.788 | 0.933 | 13 | 1 | same coverage as selected, one fewer refusal caught |
| **-2.423404** | **0.788** | **1.0** | **13** | **0** | **selected** — catches 056 at zero extra coverage cost vs. the row above |
| -2.419229 | 0.776 | 1.0 | 14 | 0 | strictly worse (loses coverage, same accuracy) |
| -1.936102+ | ↓ | 1.0 | ↑ | 0 | 057 (-1.936) forces near-total refusal; degenerate |

Both wrongly-answered unanswerables are caught at the selected point:
056 (-2.4254, gate refuses) and 098 (-2.5300, gate refuses).

## Coverage tradeoff (documented, per acceptance criteria)

13 answerable items fall below the threshold (12 net new refusals — 059 was
already model-refused): 090 (-3.008), 085 (-2.807), 089 (-2.748), 088 (-2.655),
066 (-2.626), 083 (-2.574), 028 (-2.557), 026 (-2.518), 081 (-2.492),
059 (-2.486, already refused), 062 (-2.456), 020 (-2.452), 074 (-2.439).
Coverage ceiling without a gate is 0.929 (79/85 — six answerables are
model/verifier over-refusals independent of this gate, addressed under P5-T04).

By language at the selected threshold (D-P5-01 requirement):

| Lang | n answerable | n unanswerable | Coverage | Refusal acc |
|---|---|---|---|---|
| en | 74 | 14 | 0.811 | 1.0 |
| hi | 6 | 1 | 0.667 | 1.0 |
| mr | 5 | 0 | 0.600 | n/a (no unanswerable Marathi items) |

## Limitations

1. **Overlapping distributions.** Answerable top scores reach -3.008;
   unanswerable top scores reach -1.936 (057). 056/098 sit inside the
   answerable range, so no threshold separates them cleanly — the selected
   point is a midpoint between clustered scores; small score drift (different
   run, different reranker build) can move items across it.
2. **Small unanswerable n.** 15 items; fit split holds 4. Refusal-accuracy
   granularity on fit is 0.25, which forced the conservative selection.
3. **Alternative operating point.** -2.5262 keeps coverage 0.847 with
   all-items refusal accuracy 0.933 (still ≥ 0.90) but its fit-split evidence
   is 0.75 < target; choosing it post hoc would be selection on outcomes.
   Recorded here as the documented fallback if the coverage cost proves
   unacceptable in owner review.
4. **Scope.** The gate only adds refusals; the six model/verifier
   over-refusals (002/024/038/054/059/064) are unaffected (P5-T04 territory).

## Verification

- Offline replay: [`tests/test_abstention.py`](../../tests/test_abstention.py)
  replays the pinned value over all 100 labeled items — refusal accuracy 1.0
  ≥ 0.90 and coverage 0.788 asserted; pin == selection JSON asserted.
- Loader guards: threshold without version, version without threshold,
  blank version, non-numeric/non-finite threshold all rejected
  (`apps/api/model_config.py`).
- Mechanics suite: [`tests/test_calibrate_abstention.py`](../../tests/test_calibrate_abstention.py)
  (10 tests, synthetic fixtures only, no network).
- Reproduce: `python -m packages.eval.calibrate_abstention --corpus proof/P5/full_run/corpus.jsonl --out-dir proof/P5`

## Change control

- Config change: `config/retrieval.yaml` — `abstention_threshold: -2.423404`,
  `abstention_threshold_version: p5-t03-v1`. Config hash changes with the pin;
  git SHA + new config hash + confirmation eval-run row to be attached to
  [D-P5-01](../../DECISION.md#d-p5-01) after the post-fix 100-item re-run.
- Orchestrator now persists the version pin in every trace
  (`trace.abstention.threshold_version`, was hardcoded `uncalibrated`).
- Reversal trigger (per D-P5-01): reranker model/route/score-scale, retrieval,
  or gold-set changes require fresh calibration before this threshold is used.
