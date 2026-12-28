# P5 confirmation gate re-check — live 100-question re-run

**Run:** confirmation re-run of the §4 gate baseline (eval_runs row 21), exercising
all three P5 calibration/swap fixes at once:

- abstention threshold **-2.423404** pinned `p5-t03-v1` (D-P5-01 / P5-T03)
- verify role **nvidia/nemotron-3.5-lightning-30b-a3b**, thinking off (D-P5-04)
- quote gate **92** pinned `p5-t04-v1` (D-P5-02 / P5-T04)

**Provenance:** git `4267a6906be95a48221502c51381467e58b9592a`, config hash
`cd348ae5682c58455f38b83cac106950f7c0a50e217eeed963c4573ee835cdb6`,
corpus sha256 `5ac1817c94a92af5aa2c858aa704a46b8c4c81e9317b7c02f66db57870766c75`,
eval_runs row **22** (`metrics_json` authoritative; index row in
`proof/P5/eval_run_rows.jsonl`).

**Population:** 100 items → 65 answers, 34 refusals, 1 failure, **0 audit
violations**. Answer/refusal denominators kept separate (D-F11); the single
failure is counted apart, not silently folded into refusals.

## §4 gate scoreboard

| Gate | Target | Row 21 (pre-fix) | Row 22 (confirm) | Verdict |
|---|---|---|---|---|
| Recall@8 | ≥ 0.90 | 1.000 | 1.000 | PASS |
| MRR | ≥ 0.75 | 0.972 | 0.972 | PASS |
| Citation precision | ≥ 0.95 | 0.9194 | **0.9362** (88/94) | **FAIL — gold-label review pending owner** |
| Citation recall | ≥ 0.98 | 1.000 | 1.000 | PASS |
| Unsupported claim rate | ≤ 3% | 0.000 | 0.000 (8 unavailable) | PASS |
| Refusal accuracy | ≥ 0.90 | 0.8667 | **1.000** (15/15) | **PASS — fixed by T03** |
| Answer correctness | ≥ 0.85 | not_judged | not_judged | PENDING — judge is P5-T06 |
| Latency p95 (answer) | ≤ 30 s | 78.6 s | **16.06 s** | **PASS — fixed by D-P5-04 swap** |

Scoreboard: 6 PASS, 1 FAIL (citation precision — known gold-label issue, see
below), 1 pending (judge).

### Fixed gates — detail

- **Refusal accuracy 1.000** (was 0.8667): all 15 unanswerable items refused at
  the pinned threshold. Over-refusal cost: 19 answerable items also refused →
  answerable coverage 65/85 = 0.765, close to the 0.788 predicted by the T03
  selection curve (documented tradeoff, D-P5-01).
- **Latency p95 16.06 s** (was 78.6 s): verify stage p95 6.80 s / p50 1.68 s
  under Lightning with thinking off; answer stage p95 9.68 s; total p50 7.38 s.
  Per-language slices (en/hi/mr) in `full_metrics.json` → `latency.by_language`.

### Citation precision 0.9362 — still FAIL, owner review pending

Unchanged root cause from row 21 analysis: gold `expected_sources` label
granularity, not pipeline behavior — 8 adjacent-block mismatches, 9 markdown
escape artifacts (`\%`, `\$`, `\&`), and the 059/002 chunk misattribution
(T01 owner review). Gate-on projection from the row-21 analysis was ~0.934;
measured 0.9362 is consistent. The 6 missing coverage items are the same known
mismatches. Options (owner decision): expand/repair gold `expected_sources`
with approval, or document the residual limitation in D-P5-03. No silent
target change (P5-T07 rule).

## Single failure — gold-final-v1-084 (root-caused, fail-closed correct)

**Error:** `verifier_failed: results[0]: claim_index 0 was not sent for
verification; omitted claim indices [1] (one-to-one coverage required)`

**Chain:** claim 0 dropped at the quote stage (match 65.0 < 92 — the pinned
gate working as designed), so the entailment batch carried only claim **1**.
Lightning returned `{"claim_index": 0, "verdict": "supported", ...}`
(raw output persisted in `answers/gold-final-v1-084.json` →
`verifier_records[0].raw_output`) — it judged the right claim semantically but
echoed index **0**, matching the hardcoded example index in
`config/prompts/verify.txt` line 19 (`{"claim_index": 0, ...}`). The strict
validator (`apps/api/verifier/schemas.py`) correctly fail-closed: invalid
verifier output is terminal with no repair budget (D-F07), so the item failed
instead of displaying a mislabeled verdict.

**Model-specific, not a code bug:** the identical exposure exists in the row-21
run — item 084 sent `[1]` under qwen, which echoed `claim_index: 1` and passed
(schema ok). Only 084 had a batch not starting at claim 0 in either run
(058/065 dropped claim 1 but still started at 0 and passed). Exposure rate
1/65 verified answers; failure rate 1/100 items.

**Disposition:** recorded as a D-P5-04 limitation (Lightning index-anchoring
edge case). No prompt/code change made: the prompt example is illustrative and
the rules already require exact indices; hardening the prompt or adding a
schema-violation retry round would be a change-controlled change (decision
record + new prompt version + full eval re-run) — left as an owner decision.
Fail-closed behavior preserved safety in every observed case.

## Artifacts

- `corpus.jsonl` / `answers/` — 100 per-item traces (this dir)
- `full_metrics.json` — all eight §4 metrics + provenance (run_full.py output)
- `removed_claims.jsonl` — 6 regeneration-policy removals (quote-stage drops
  are per-item in `verifier_records`)
- eval_runs row 22 in PG (`citerag_gold`); index rows 21+22 appended to
  `proof/P5/eval_run_rows.jsonl`