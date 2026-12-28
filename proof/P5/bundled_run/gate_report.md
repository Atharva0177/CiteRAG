# P5 bundled gate re-check — live 100-question re-evaluation (row 23)

**Run:** bundled re-evaluation exercising the full fix list at once:

- verify prompt **v2 hardening** (`p4-t04-verify-v2`, 084 index-anchoring fix, D-P5-04)
- gold **rev 3** (`af5fdfbe…98bc42`, D-P5-06 citation-source revision)
- quote gate **92** re-calibrated on rev-3 gold — **retained**, run label
  `p5-t04-v2`, production pin unchanged `p5-t04-v1` (D-P5-02 recalibration addendum)
- abstention **-2.423404** pinned `p5-t03-v1` (D-P5-01), Lightning verify (D-P5-04)

**Provenance:** git `30a67d376fc2b258aca07f620965f4dad98d4bd9`, config hash
`593ff18cd4148b2f8425e435ff99e0b678c8170a70732c0551bc258eaaa73d66`,
corpus sha256 `0eb3b570466a9a419bf3d0da83eea32cbb222a9eb972e1547004e44c6800d923`,
eval_runs row **23** (`metrics_json` authoritative; index row appended to
`proof/P5/eval_run_rows.jsonl`).

**Population:** 100 items → 65 answers, 35 refusals, **0 failures**, 1 audit
violation (root-caused below — reviewed false positive). Answer/refusal
denominators kept separate (D-F11). 20 of 35 refusals are over-refusals of
answerable items → answerable coverage 65/85 = 0.765 (same documented
tradeoff as row 22, D-P5-01).

## §4 gate scoreboard

| Gate | Target | Row 22 (confirm) | Row 23 (bundled) | Verdict |
|---|---|---|---|---|
| Recall@8 | ≥ 0.90 | 1.000 | **1.000** (chunk & page) | PASS |
| MRR | ≥ 0.75 | 0.972 | **0.986** | PASS |
| Citation precision | ≥ 0.95 | 0.9362 FAIL | **0.9681** (91/94) | **PASS — fixed** |
| Citation recall | ≥ 0.98 | 1.000 | **1.000** (92/92) | PASS |
| Unsupported claim rate | ≤ 3% | 0.000 | **0.000** (7 unavailable) | PASS |
| Refusal accuracy | ≥ 0.90 | 1.000 | **1.000** (15/15) | PASS |
| Answer correctness | ≥ 0.85 | not_judged | **0.9231** (65/65 judged) | **PASS — judged** |
| Latency p95 (answer total) | ≤ 30 s | 16.06 s | **14.86 s** | PASS |

Scoreboard: **8 PASS, 0 FAIL**. The row-22 citation-precision
FAIL is resolved: rev-3 gold removed the label-granularity mismatches that
suppressed the score; the live 91/94 is consistent with the offline rev-3
projection (93/94 rescore) within run-to-run variance.

## Judge addendum — P5-T06 answer correctness (row 24)

The pending correctness gate is now measured. Judge model **qwen4-35b-a3b**
per D-P5-07 (the P5-designated Ultra model is not provisioned for this
account — deterministic account-level 404; swap approved 2026-12-26).

- **Run:** 65 judge calls over the row-23 corpus; **65 ok / 0 parse_error /
  0 transport_error**. The first pass hit six HTTP 429 rate-limit responses
  (items 027/031/034/039/040/045); the judge tool's incremental checkpoint +
  `--resume` retried exactly those six and merged — no judgment was spent
  twice, none lost.
- **Correctness: 0.9231** (mean over 65 judged items) ≥ **0.85** gate → PASS.
- **Language slices:** en 0.9224 (n=58), hi 1.0 (n=4), mr 0.8333 (n=3).
  Slice sample sizes are small for hi/mr; treat as indicative until the
  20% human audit join (worksheet committed blind at
  `proof/P5/bundled_run/audit/`).
- **Artifacts:** `proof/P5/judge/raw_judgments.jsonl` (65 rows, strict JSON
  per item), `judge_scores.jsonl` (65 `{item_id, score}` rows),
  `language_summary.json`. Re-scored metrics: `full_metrics_judged.json`,
  eval_runs row **24** (config hash `85abc36119dd8947ec84ea74517824dc6422703e9e0865bdbf7d00f1d266e89c`
  — post-swap; generation git SHA `30a67d3…` and corpus sha unchanged for
  comparability with row 23).
- Judge/human disagreement review and adjudication remain P5-T06 steps,
  pending the human audit (owner-executed).

### Latency detail

- Total p50 6.03 s / p95 14.86 s; answering p95 6.50 s; verifying p95 7.16 s
  (Lightning, thinking off); reranking p95 0.63 s; retrieving p95 0.26 s.
- Per-language slices in `full_metrics.json` → `latency.by_language`.

### 084-class exposure — fixed

Row 22's single failure (084, verifier echoed claim_index 0 for a batch
starting at claim 1) did **not** recur: 0 failures in this run; the verify
prompt v2 hardening is active in every verifier record
(`config_identity.prompt_version = p4-t04-verify-v2`). 084 answered normally
(1 matched citation; its quote-stage drop is per-item in the trace).

## Audit violation — gold-final-v1-034, reviewed false positive

`removed_claim_displayed`: the strict-regeneration path fired exactly as
designed and the audit heuristic is conservative by design:

1. Attempt 1: claim 0 removed — quote match 77.9 < 92 (gate working); 1/2 =
   50% removed > 30% threshold → strict regeneration (permitted once).
2. Attempt 2 (`p4-t01-answer-strict-v1`): the model re-emitted the same
   sentence but the strict prompt's exact-quote requirement made the quote
   match pass — `quote_ok: true`, entailment **supported**
   (`verifier_records[1]`, raw output persisted).
3. The displayed sentence is therefore **fully verified in its final attempt**;
   no unverified text is displayable (FR-VER-2 holds).

The audit (`citation_metrics.audit_corpus`) flags any removed text reappearing
in the final output **without** checking re-verification in later attempts —
intentionally strict. Not silently relaxed here; an attempt-aware refinement
of the audit (flag only removals not re-verified in the final attempt) is an
owner decision (eval-tooling change, not production).

## Coverage diagnostic (not a §4 gate)

Citation coverage 77/90 = **0.8556** — unchanged from the rev-3 offline
rescore. 13 missing entries remain, all known label-granularity rows outside
the rev-3 revision scope (table-part adjacency: 084/086/075/077/029/033/036/
052/065/067/068 chunk-vs-table-part pairs). Disposition under D-P5-03 /
P5-T07 (owner): further gold expansion or documented residual limitation.

## Artifacts

- `corpus.jsonl` / `answers/` — 100 per-item traces (this dir)
- `full_metrics.json` — all eight §4 metrics + provenance (run_full.py output)
- `full_metrics_judged.json` — row-23 re-score with judge scores (row 24)
- `../judge/` — raw judgments, judge scores, language summary (P5-T06)
- `removed_claims.jsonl` — regeneration-policy removals (034 attempt 1;
  `appears_in_final: true` root-caused above)
- eval_runs row 23 in PG (`citerag_gold`); index row appended to
  `proof/P5/eval_run_rows.jsonl`