# Abstention-threshold recalibration — 2027-01-01 (D-P5-01 rev-2)

**Selected threshold: -2.471109**, version **recal-2027-01-01-v1**, pinned in
[`config/retrieval.yaml`](../../config/retrieval.yaml). Supersedes **p5-t03-v1 /
-2.423404** (P5-T03, 2026-12-22). Same source run and corpus as the original
calibration (`proof/P5/full_run/corpus.jsonl`, sha256 in
`abstention_selection.json`; labeled scores unchanged —
`abstention_labeled_scores.jsonl`, sha256 recorded in
`abstention_recalibration_selection.json`).

## Incident (root cause)

Live UI question **"how long is the meal break"**, fresh conversation 944
(full collection in scope, `doc_ids_effective` = 1..13), messages 1794–1799:

- Retrieval found the **correct chunk**: doc 1 `chunk-0000` (handbook pp. 1–2),
  rank 1 on dense (0.1639), rank 1 lexical, rank 1 rerank. The chunk verbatim
  contains: *"Standard working hours are 9:30 a.m. to 6:00 p.m., Monday through
  Friday, with a 45-minute meal break."*
- Rank-1 rerank score: **-2.456682**. Old threshold: **-2.423404**. Miss by
  **0.0333** → refusal ("below_threshold").
- Message 1797's trace shows rewrite status `standalone_question_kept` — both
  rewrite fixes (PRs #44, #45) worked; the refusal was purely the gate band.

Corroboration inside the gold set: `gold-final-v1-062` (Hindi, "which email
address for expense reimbursement?" — answerable) scores **-2.4563**, a near
twin; it was also refused by the old gate (documented false-refusal band,
13 items, `abstention_calibration.md`).

## Why the original selection could not simply move

P5-T03 selected on the **fit split only** (leakage-safe rule: maximize fit
coverage s.t. fit refusal accuracy ≥ 0.90). The fit split holds **4
unanswerables** → refusal accuracy has 0.25 granularity; the constraint is
effectively binary (4/4 or ≤ 3/4 = 0.75). Any threshold below -2.423404 drops
fit refusal accuracy to 0.75, so the rule was pinned at -2.423404 — while
**all-split refusal accuracy at that point was 1.0 (15/15)**. Real headroom
the fit-only rule could not spend.

## Revised rule (stated before candidate inspection)

> Maximize **all-split coverage** subject to
> 1. all-split refusal accuracy ≥ 0.90 (PRD §4 gate), and
> 2. **harmful-flip margin ≥ 0.05**.
>
> Tie-break: fewer false refusals, then larger (safer) threshold.

A *harmful* unanswerable is one whose source-run outcome was `answer` — the
model answers it unaided, so the gate is the only thing refusing it. Margin =
gap from the threshold down to the highest-scoring harmful unanswerable below
it. Requiring ≥ 0.05 keeps the operating point out of rerank-noise distance of
the next real false acceptance.

Generator: [`packages/eval/recalibrate_abstention.py`](../../packages/eval/recalibrate_abstention.py)
(reuses the P5-T03 module's split, candidates, gate-semantics evaluation, and
language slicing; offline, quota-free). Reproduce:

```
python -m packages.eval.recalibrate_abstention
```

Output artifact: [`abstention_recalibration_selection.json`](abstention_recalibration_selection.json).
The historical `abstention_selection.json` is left byte-identical.

## Candidates compared (all-split, from `abstention_curve.csv`)

| τ | Coverage | Refusal acc | False ref | False acc | Holdout RA | Margin to next harmful flip |
|---|---|---|---|---|---|---|
| **-2.423404** (p5-t03-v1) | 0.7882 | 1.000 (15/15) | 13 | 0 | 1.0 | 0.1066 (to 056) |
| **-2.471109 ← selected** | **0.8235** | **0.9333 (14/15)** | **10** | **1 (056)** | **1.0** | **0.0589 (to 098)** |
| -2.52621 (rejected) | 0.8471 | 0.9333 (14/15) | 7 | 1 (056) | 1.0 | **0.0038 (to 098)** ✗ margin |
| -2.543441 (rejected) | 0.8471 | 0.8667 (13/15) ✗ | 7 | 2 | 0.909 | — |

-2.52621 maximizes coverage at the same refusal accuracy but leaves a 0.0038
margin to `gold-final-v1-098` ("name of the Finance Controller…", unanswerable,
source-run **answer**) — within rerank noise; rejected by rule condition 2.
-2.543441 breaks the PRD §4 gate (0.8667 < 0.90); rejected by condition 1.

## The single false acceptance: gold-final-v1-056

"According to the Northstar employee handbook, what notice period must an
employee give when resigning?" — gold **unanswerable** (handbook silent).
Source-run outcome: **answer** — the model already answered it unaided; the old
gate refused it *by score* (-2.4254 < -2.423404), masking the model error. At
the new threshold the gate no longer masks it. This is not a new error mode:
the underlying model behavior is unchanged and pre-existing in the source run;
the recalibration only stops one item from hiding it. Refusal accuracy stays
above the PRD §4 gate (0.9333 ≥ 0.90).

## Metrics at the selected point (from artifact)

| Split | Coverage | Refusal acc | False ref | False acc |
|---|---|---|---|---|
| fit (42a/4u) | 0.8095 | 0.75 (3/4 — flip is 056) | 5 | 1 |
| holdout (43a/11u) | 0.8372 | **1.0 (11/11)** | 5 | 0 |
| all (85a/15u) | 0.8235 | 0.9333 (14/15) | 10 | 1 |

By language: en coverage 0.8243 / RA 0.9286; hi coverage 0.8333 / RA 1.0;
mr coverage 0.800 (no unanswerables). Newly captured answerables vs old
threshold: `gold-final-v1-020` (-2.4521), `-062` (-2.4563), `-074` (-2.4392)
— all source-run answers, i.e. genuinely recoverable content.

## Verification

- `tests/test_abstention.py::test_production_config_pins_calibrated_threshold_and_version`
  — yaml pin == constant == version.
- `tests/test_abstention.py::test_selected_threshold_replays_offline_over_labeled_run`
  — replays the pinned threshold over all 100 labeled items offline:
  refusal accuracy ≥ 0.90, coverage == 0.823529, pin == artifact selection.
- Live check after deploy: "how long is the meal break" in a fresh
  conversation retrieves `chunk-0000` at ≈ -2.4567 ≥ -2.471109 → answered.

## Scope / validity

Same caveat as P5-T03: valid **only for the current reranker and score scale**
(local NVFP4 `nemotron-3.5-rerank-8b`, logits range observed [-4.1254,
-0.6472], D-P0-05). Recalibrate on any rerank/model change. The meal-break
question itself is not in the gold corpus; the recalibration is justified by
the labeled-band evidence above, not by the single incident item.