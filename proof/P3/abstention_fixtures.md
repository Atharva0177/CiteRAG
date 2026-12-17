# P3-T05 Abstention Fixtures — gate mechanics and refusal path

Task: TASKS.md P3-T05 · PRD §7.4 FR-RET-5, §4 refusal accuracy, §17 · Decisions D-F06, D-P5-01
Module: `apps/api/services/abstention.py` · Tests: `tests/test_abstention.py` (16, offline)
Config audit: [`abstention_config_audit.md`](abstention_config_audit.md)

## 1. Gate mechanics

`evaluate_abstention(reranked, *, threshold, threshold_version=None) -> AbstentionDecision`

- **Top score** = the `rerank_rank == 1` candidate's `rerank_score` — selected by
  rank, never by list position (tested with unsorted input).
- **Below threshold** → `answerable=False`, reason `below_threshold`: generation is
  skipped and the refusal carries the reason (FR-RET-5).
- **Equal threshold passes** — FR-RET-5 refuses only *below*; the equal case is a
  tested boundary.
- **Observed logits are negative** (P0 range [−4.1254, −0.6472], D-P0-05); negative
  thresholds are supported (tested at −4.5 vs score −4.1).

## 2. Pre-calibration behavior (D-P5-01)

- `threshold=None` (production state) disables the gate: candidates pass with
  reason `gate_disabled_uninitialized`, version `uncalibrated`, `gate_enabled=False`.
  No threshold-based refusal fires before P5 labeled calibration.
- Synthetic fixture thresholds use version `synthetic-fixture-not-calibrated` and are
  never presented as calibrated values; decisions persist whichever version they used.

## 3. Safe paths

| Situation | Decision | Reason |
|---|---|---|
| Empty candidate list | refuse (any gate state) | `no_candidates` — nothing to answer from |
| Missing / non-numeric / bool / NaN / infinite top score | refuse | `invalid_score` — never generate from unevaluable evidence; unusable scores are not persisted as if valid |
| Rank-1 candidate absent from list | refuse | `invalid_score` |

## 4. Persistence and calibration readiness

- `AbstentionDecision.to_dict()` persists score, threshold, **threshold version**,
  and outcome — the persisted decision the task requires.
- `calibration_trace(decision, reranked)` emits every candidate's rerank rank/score
  plus decision facts, with `answerability_label: None` — the slot P5 joins labeled
  gold-set data into for the selection-curve report. No universal threshold is
  inferred from P0 score-range probes.

## 5. Fixture matrix (16 tests)

| Test | Contract point |
|---|---|
| `test_below_threshold_refuses_with_reason` | refuse + reason + persisted facts |
| `test_equal_to_threshold_is_answerable` | boundary: equal passes |
| `test_above_threshold_is_answerable` | pass |
| `test_top_score_comes_from_rank_one_not_list_position` | rank-based selection, unsorted input |
| `test_empty_candidates_refuse_regardless_of_threshold` | `no_candidates`, both gate states |
| `test_unset_threshold_disables_gate_before_calibration` | unset → pass, `uncalibrated` |
| `test_invalid_top_score_takes_safe_refusal_path` (×5: None, NaN, inf, str, bool) | `invalid_score`, score not persisted |
| `test_decision_persists_score_version_and_outcome` | to_dict fields |
| `test_calibration_trace_is_ready_for_later_labels` | trace shape, label slot None |
| `test_production_config_threshold_is_explicitly_unset` | real config: key present, null |
| `test_loader_rejects_non_numeric_or_non_finite_threshold` (×3) | loader guard |
| `test_negative_thresholds_are_supported` | observed negative logit scale |

## 6. Results

- `tests/test_abstention.py`: **16 passed** (RED verified first: ImportError on
  `apps.api.services.abstention`).
- Zero hosted calls: the module imports no gateway, no network, no generation —
  it is pure decision logic over already-ranked candidates, so "zero generation
  calls below gate" holds structurally.
- Full offline suite and `scripts/check.py`: see TASKS.md closure (657 passed /
  8 skipped expected: 641 + 16).