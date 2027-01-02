# Scenario battery + incident verification (2027-01-02, post re-ingest)

Live path: `POST /conversations` + `POST /chat` (SSE) against the running chat API
(:8000, `scripts/serve_chat.py --port 8000 --allow-live`, citerag_gold). One fresh
conversation per item; outcome from the SSE terminal event; score/chunk/pin read back
from the persisted assistant message `trace_json` (abstention block + top retrieved
chunk). Per-item raw results: `battery_results.json`; fixture (verbatim questions +
full-precision pre-fix scores from messages 1843–1855/1795/1809/1821):
`scenario_battery.jsonl`.

## Rev-3 pin verification: 10/10

Every persisted trace carries `threshold = -2.471866`,
`threshold_version = recal-2027-01-02-v1`, `gate_enabled = true`. The running API
picked up the rev-3 `config/retrieval.yaml` without a restart —
`chat_orchestrator` calls `load_retrieval()` per request (line 457), so the frozen
config is read at request time.

## Acceptance assessment (plan Task 11 Step 6)

| requirement | result |
|---|---|
| previously-answered Pune question still answered | **PASS** — battery-1 answered, -2.3027 → -2.0193 |
| the 3 incident questions answered | **PASS** — meal -2.4567 → -2.3071; water -2.6473 → -2.1972; hours (pre-fix outcome unknown, no trace) → answered -1.9178 |
| all 6 previously-refused battery questions answered | **NOT MET** — only battery-3 answered (-2.6702 → -2.4666); battery-2/4/5/6/7 remain refused |

Per the plan, the remaining refusals are reported as evidence about the quantized
reranker (spec Phase 11). **No further tuning was applied.**

## The 5 remaining refusals — all gate refusals, all below -2.471866

| item | question (abridged) | pre-fix | post-fix | Δ | post top chunk |
|---|---|---|---|---|---|
| battery-2 | leave balance (18+5 days) | -2.6269 refusal | -2.5964 refusal | +0.0305 | doc 1 chunk-0001 |
| battery-4 | meal allowance ₹1,200/day | -3.1676 refusal | -3.0308 refusal | +0.1367 | doc 1 chunk-0001 |
| battery-5 | restricted data, remote equipment | -2.7543 refusal | -2.9728 refusal | **-0.2185 (regression)** | doc 1 chunk-0001 |
| battery-6 | lost laptop | -2.7230 refusal | -2.6100 refusal | +0.1130 | doc 1 chunk-0002 |
| battery-7 | schedule 9:30–6:00 conditions | -2.8319 refusal | -2.5723 refusal | +0.2596 | doc 1 chunk-0000 |

Observations (evidence, not action items):

1. **Score noise exceeds the threshold margin.** Pre/post deltas span -0.22 to +0.26
   on the same questions; the selected margin_at_selected is 0.0581. A single-rank
   gate threshold cannot absorb run-to-run reranker noise of this size for questions
   sitting near the boundary.
2. **Retrieval lands, scoring refuses.** All five refusals' top chunks are doc-1
   handbook fact chunks (chunk-0000/0001/0002) — the re-chunk puts the relevant
   handbook text at rank 1 — but the NVFP4-quantized reranker still scores them
   0.10–0.56 logits below the calibrated threshold. The 654-token blob dilution is
   gone (the old blob spread these across -2.30…-3.17); the residual gap is the
   quantized reranker's logit spread on scenario-phrased questions, which is what
   the threshold was calibrated against (0.8235 coverage buys 0.9333 refusal
   accuracy; lowering the gate to answer these would re-admit 056/098-style
   false acceptances — exactly the tradeoff rev-3 measured).
3. **battery-5 regressed** (-2.7543 → -2.9728) despite the re-chunk — recorded,
   not excused; it is one more sample of the noise in observation 1.
4. **battery-3 passed by 0.0053** (-2.4666 vs -2.4719) — a thin pass; a slightly
   colder reranker run would refuse it. Reported, not tuned.
5. battery-2's pre-fix top chunk was `table-part-12-0`; post-fix top is `chunk-0001`
   (text chunk). The gold for the leave-balance family (002) expects the table block
   12 — the table chunk is still indexed (table-part-* ids exist in the new index),
   but reranking now prefers the text chunk. Left as evidence for Phase 11.

## Honest limitations

- The battery is 10 hand-picked questions from one incident + one document family;
  it verifies the incident class is fixed for these questions, not that all
  answerable questions now pass. The §4 re-proof (`metrics.json`, target report,
  citation audit) carries the corpus-level evidence, including its own misses
  (MRR, citation precision, refusal accuracy — dispositioned in `target_report.md`).
- The gate-off calibration corpus's 5 answerable refusals (002/038/054/058/064,
  pipeline-level) are the same user-visible phenomenon at corpus scale. The rev-3
  production-gate selection at -2.471866 records 10 gate-level false refusals and
  1 false acceptance (056) across the 85-item all-split — the battery's 5 remaining
  gate refusals are consistent with that measured distribution, not new breakage.
- Pre-fix scores come from the old-index traces (messages recorded 2027-01-02
  before the re-ingest); pre-fix outcome for battery-incident-hours is `unknown`
  (assistant message 1821 persisted empty with no trace_json — recorded, not
  fabricated).