# P5 Ablations — what each stage earns

TASKS.md [P5-T05](../../TASKS.md#p5-t05). All four ablations run against the same
frozen gold set (`final_v1` rev-3, 100 items, sha256 `eb744eb5…`, 15% unanswerable).
Machine-readable summary: [`ablation_metrics.csv`](ablation_metrics.csv).

Shared config hash for every grid row: `85abc36119dd8947ec84ea74517824dc6422703e9e0865bdbf7d00f1d266e89c`.

## 1. Retrieval ablations — double-pass (production corpus)

`citerag_gold` / `citerag_gold_chunks`, double-pass parse (production default per
D-F04, selected in the P1-T08 concurrency benchmark). Artifacts:
[`ablation_runs/`](ablation_runs/) (traces, per-config metrics/errors/latency,
`retrieval_manifest.json`). Eval rows 25–28, git `e75a600`.

| Config | chunkR@8 | pageR@8 | MRR | eval row |
|---|---|---|---|---|
| baseline (dense+lexical+rerank) | 1.0 | 1.0 | 0.9863 | 25 |
| no_rerank | 1.0 | 1.0 | 0.9029 | 26 |
| no_hybrid_dense (lexical only) | 1.0 | 1.0 | 0.9863 | 27 |
| no_hybrid_lexical (dense only) | 1.0 | 1.0 | 0.9863 | 28 |

**What rerank earns:** +0.0833 MRR (0.9029 → 0.9863). The only stage with a
measurable ranking gain on this corpus.

**What hybrid retrieval earns:** no measurable MRR delta — either single channel
alone already reaches MRR 0.9863 / chunkR@8 1.0 here. The hybrid's value is
defensive redundancy (the P3-T08 lexical-parser outage showed one channel can
collapse), not a measured ranking gain at saturation. Kept as configured.

## 2. Retrieval ablations — single-pass parse twin

Isolated twin, production corpus never modified: PG database `citerag_gold_sp`
(standard migrations, copied document/page ids so gold stays valid), Qdrant
collection `citerag_gold_sp_chunks`, one full-page parse request per page
(`mode="single"`, no crop/merge). 353 blocks → 46 chunks (double-pass: 56).
Zero hosted calls: query vectors reused from the rows 25–28 cache, chunk embed
and rerank on local NVFP4 endpoints, hosted gateway slot a fail-loud stub.
Driver: `scripts/run_p5_t05_single_parse.py` (phases parse/build/remap/grid).
Artifacts: [`ablation_runs/single_parse/`](ablation_runs/single_parse/)
(`single_parse_manifest.json`, traces/metrics/errors/latency per config).
Eval rows 30–33, git `bdad8ff`.

| Config | chunkR@8 | pageR@8 | MRR | vs double-pass | eval row |
|---|---|---|---|---|---|
| baseline | 1.0 | 1.0 | 0.9882 | +0.0020 | 30 |
| no_rerank | 1.0 | 1.0 | 0.8941 | −0.0088 | 31 |
| no_hybrid_dense | 1.0 | 1.0 | 0.9882 | 0 | 32 |
| no_hybrid_lexical | 1.0 | 1.0 | 0.9882 | 0 | 33 |

Rerank earns +0.0941 MRR here (vs +0.0833 double-pass); hybrid deltas again 0.

### Gold remap (parse-quality effect, measured not assumed)

Single-pass chunk ids differ from production, so every gold `expected_source`
quote was re-located in the single-pass corpus by NFKC/whitespace-normalized
containment (block surface, then chunk surface, then a per-line fallback that
strips table edge-pipes). Result: **125/125 sources matched** — 124 exact,
1 line-fallback (`remap_report.json`):

- `gold-final-v1-052` doc 13 `chart-353`, quote
  `| Total Revenue | $125.0 | $136.4 | $142.8 | +14.2% |` — the single pass
  serialized the table as LaTeX tabular and the chunker re-emitted rows without
  the leading/trailing edge pipes, so the verbatim quote fails exact containment
  while **all table data is present** in the SP table chunk. Serialization
  artifact, not missing content; nothing silently dropped.

### Conclusion — single vs double parse

On this gold set the second parse pass earns **no measurable retrieval gain**:
recall saturates at 1.0 in both, single-pass MRR is nominally *higher*
(+0.002, well inside noise for n=100 with MRR quantized at 1/100 steps), and
the only remap imperfection is a table serialization difference with identical
data. The double-pass default stays (D-F04; robustness on unseen documents was
its original justification, and this 13-doc gold set cannot overturn that), but
the ablation shows parse-pass count is not the retrieval bottleneck here.

## 3. Verifier off — evaluation-only

[`verifier_off_isolation.md`](verifier_off_isolation.md),
[`ablation_runs/verifier_off/`](ablation_runs/verifier_off/). Eval row 29.
Isolation enforced: patched eval-only stub (`verifier_off_patched`, restored on
exit), stub-label audit passed on every record, zero production exposure,
`removed_claims.jsonl` empty (nothing was verified, so nothing was removed).

| | verifier on (row 24) | verifier off (row 29) |
|---|---|---|
| judged correctness | 0.9231 (65 judged) | 0.9638 (69 judged) |
| answers / refusals | 65 / 35 | 69 / 31 |
| total latency p95 | 14858 ms | 10431 ms (**−29.9%**) |
| verify stage p95 | 7156 ms | 0.125 ms (stub) |

**Unpaired-comparison caveat (required):** the two runs are independent
generations with different answer sets (65 vs 69 items judged; the extra 4
verifier-off answers correspond to items the verifier removed or the baseline
refused). The correctness delta (+0.041) is **not** a paired measurement and
must not be read as "the verifier makes answers worse". The verifier's earned
value is: latency p95 −30%, the removal/regeneration policy (unsupported claims
never displayed — P4-T05), and citation-precision protection. Turned off, a
wrongly-supported answer would reach the user with no guardrail; the judge
score edge is within what unpaired sampling noise on n≈65–70 can produce.

## 4. Stage-earnings summary

| Stage | Earned value (measured) |
|---|---|
| Rerank | +0.083 MRR (double) / +0.094 MRR (single) — largest ranking gain |
| Hybrid (dense+lexical) | 0 MRR delta at saturation; defensive redundancy only |
| Second parse pass | 0 measurable retrieval gain; 124/125 quotes exact, 1 serialization diff |
| Verifier | p95 −30% without it; with it: claim removal, precision guard — correctness delta unpaired, not evidence against |

No ablation failed or was dropped. Config differences: only the ablated stage
changed per config; everything else (config hash above, k=8, gold rev-3) held
fixed.

## Follow-ups

- None blocking. Optional cleanup: `citerag_gold_sp` database and
  `citerag_gold_sp_chunks` collection are isolated artifacts; drop them if disk
  matters, they are not referenced by production code.
- Per-language/table slices for the single-pass grid live in
  `ablation_runs/single_parse/metrics_sp_*.json` (`slices`); table slice MRR
  0.955 double-pass (row 24) — the single-pass table serialization difference
  (052) did not move the table slice.