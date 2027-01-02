# Abstention recalibration rev-3 — 2027-01-02

**Decision:** D-P5-01 rev-3 — supersedes rev-2 (`recal-2027-01-01-v1`, threshold `-2.471109`).
**New pin:** `abstention_threshold: -2.471866`, `abstention_threshold_version: recal-2027-01-02-v1` (`config/retrieval.yaml`).
**Delta from rev-2 threshold:** 0.000757 — the rule moved the pin, not hand-picking.

## Why recalibration was required

The selection rule is a property of the reranker score scale, and the score scale
changed. Incident: six false refusals on the P6-T07 scenario battery over
`01_employee_handbook.pdf`. Root cause: doc 1 `chunk-0000` was a single 654-token
blob — context dilution plus rank-1 misselection, not a gate miscalibration.

Full re-ingest (`scripts/reingest_gold.py`, spec
`docs/superpowers/specs/2027-01-02-chunk-granularity-reingest-design.md`):

- 27/27 pages re-parsed (WSL2 Nemotron-3.5-Parse double pass); parse diff clean, 363/363 blocks.
- Re-chunked at `max_tokens=250`: 56 → 102 chunks (max 253 tokens; the one >250
  chunk is doc 3 `chunk-0001` at 253, within the plan's ≤260 packer-drift tolerance).
  Evidence: `proof/P5/chunk_stats.json`.
- All 102 chunks embedded locally (NVFP4, zero hosted quota) and landed; both
  Qdrant collections at 102 points, 13 docs `indexed`.

## Selection rule (unchanged from rev-2)

Maximize all-split coverage subject to all-split refusal accuracy ≥ 0.90
(PRD §4) and harmful-flip margin ≥ 0.05; tie-break: fewer false refusals, then
larger (higher) threshold. Fit/holdout split 46/54 as in rev-2.

The rule was **not** revised — only the data underneath it. Re-chunking rescaled
the rerank-score distribution, so the rev-2 threshold no longer sat where the rule
puts it on the new scale.

## Source run

Gate-disabled live run over the frozen 100-item gold set (`final_v1`, 85 answerable /
15 unanswerable), `packages/eval/run_answer_draft.py --live --gate-off`,
collection 1 / user 4. 100/100 items recorded `gate_disabled_uninitialized`:
79 answers, 18 refusals, 3 failures.

Known run issues (documented, not blockers):

- **3 transient failures** — gold-final-v1-083/086/088, all `cross_document`:
  invalid JSON answer output (083) and verifier errors (086, 088). Per the
  documented rule, a gate-passed source failure counts as gate-covered in
  coverage; refusal accuracy is unaffected (no unanswerable failures).
- **1 audit violation** — gold-final-v1-034 `removed_claim_displayed`
  (verifier-removed claim still displayed; answerable item answered at top score
  -1.702552). Product-quality flag for the final report; does not enter
  calibration inputs.
- Quota note: an earlier invalid run (gate not actually disabled — `--config` only
  stamps the recorded hash) consumed a full ~600-call budget before the `--gate-off`
  fix (commit `f4c4980`); its artifacts were deleted and the run re-executed.

## Result at the selected threshold (-2.471866)

| Split | Coverage | Refusal accuracy | False refusals | False acceptances |
|---|---|---|---|---|
| all (100) | 0.8235 (70/85) | 14/15 = 0.9333 | 10 | 1 |
| fit (46) | 0.8333 | 3/4 = 0.75 | 4 | 1 |
| holdout (54) | 0.8140 | 11/11 = 1.0 | 6 | 0 |

- Harmful-flip margin at selected: **0.058118** (next harmful unanswerable
  gold-final-v1-098 at -2.529984; rule minimum 0.05). Sole false acceptance is
  gold-final-v1-056 (source model answered it — same item as rev-2; the gate no
  longer masks that model error).
- By language at threshold: en coverage 0.851 (RA 0.929), hi 0.833 (RA 1.0),
  mr 0.40 (3 false refusals of 5 answerable — Marathi coverage remains weak;
  tiny n, recorded as a known limitation, not tuned).
- Coverage aggregation note: the replay test
  (`tests/test_abstention.py::test_selected_threshold_replays_offline_over_labeled_run`)
  uses the rule's `predicted_refusal` aggregation (gate refuses OR source refused);
  rev-2 data had zero failures, so rev-2 numbers are identical under either
  aggregation.

## Artifacts

- Labeled scores: `proof/P5/chunk_rework_2027-01-02/abstention_labeled_scores.jsonl`
  (sha256 `d624df371c9c25e0817e649629dea3f6e85146d942b9ded603488c6da392641c`)
- Curve: `proof/P5/chunk_rework_2027-01-02/abstention_curve.csv`
- Selection: `proof/P5/chunk_rework_2027-01-02/abstention_recalibration_selection_rev3.json`
- Provenance override: `proof/P5/chunk_rework_2027-01-02/recal_provenance_rev3.json`
- Corpus (gate-off run + traces): `proof/P5/chunk_rework_2027-01-02/corpus.jsonl`
- Generator: `packages/eval/recalibrate_abstention.py` (`--scores`, `--provenance`;
  rule constants unchanged)

Rev-2 artifacts (`proof/P5/abstention_labeled_scores.jsonl`,
`proof/P5/abstention_recalibration_selection.json`,
`proof/P5/abstention_recalibration_2027-01-01.md`) stay committed and byte-frozen.

## Validity

The pin is valid only for the current reranker and chunking scale. Recalibrate on
rerank changes or re-chunking.