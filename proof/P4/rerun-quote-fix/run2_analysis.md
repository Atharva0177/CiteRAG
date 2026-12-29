# Run 2 analysis — precision misses, coverage variance, abstention pre-study

Run: `proof/P4/rerun-quote-fix/` (2026-12-21, git `c78d344`, config hash
`5c3f1c0e…`). 36 items: 28 answers / 8 refusals / 0 failures. This document
closes the three analysis follow-ups listed in `draft_findings.md` §7 with
run-2 evidence: the citation-precision misses, the coverage variance vs the
prior run, and whether the P4 traces can calibrate the abstention gate.

## 1. Citation precision 0.80 (36 displayed / 36+9) — every miss classified

Nine unmatched chips across six items, in exactly two classes:

| Class | Items | Chips | Detail |
|---|---|---|---|
| Structural (empty gold) | 056, 058 | 4 | Answered items whose gold `expected_sources` is empty — they can never match by construction. |
| Neighboring chunk of the same table/document | 010, 062, 066, 006 | 5 | The model cites a neighboring part of the same source instead of the exact gold part. |

Per-miss detail:

- **056** (refusal candidate, `unanswerable/en`, answered in both live runs):
  2 chips, both `(doc 2, chunk-0001)`; gold empty.
- **058** (`partially_answerable` page / `unanswerable` chunk, empty gold):
  2 chips `(doc 11, chunk-0000)` + `(doc 11, table-part-317-0)`. The answer is
  a grounded tenure-band partial answer (PTO accrual table, document 11) whose
  claims all passed the verifier gate; the gold carries no expected sources
  because the handbook never states a single annual-leave figure. The review
  note ("near-miss unanswerable") already anticipated this. Label/policy
  resolution belongs to the P5-T01 gold freeze, where label accuracy review is
  a required step — relabeling now to match model output would be circular.
- **010**: cited `(doc 3, table-part-65-0)`; gold `(doc 3, table-part-64-0)`.
- **062**: cited `(doc 1, table-part-28-0)`; gold `(doc 1, table-part-27-0)`.
- **066**: cited `(doc 5, chunk-0000)` + `(doc 5, table-part-116-0)`; gold
  `(doc 5, table-part-137-0)` — two misses.
- **006** (former quote-length failure, now answered): cited
  `(doc 2, table-part-42-0)`; gold `(doc 2, chunk-0000)`.

The neighboring-chunk class is the same root cause as run 1's four table
misses (010/062/066 appear in both): tables are split into many small parts
and the answer model cites the part adjacent to the gold one. Related to the
open parser-granularity follow-up.

Arithmetic:

- Overall: 36/45 = **0.8000**.
- Excluding the 4 structural chips: 36/41 = **0.8780**.
- If gold annotated neighboring table parts of the same table as acceptable:
  36/36 = **1.0000** — i.e. the entire gap to the PRD 0.95 target is the
  table-granularity class, not random mis-citation. Reaching the target is a
  P5-T02 tuning job (table chunk granularity and/or gold annotation of
  acceptable neighbors), exactly as scoped in the traceability table.

## 2. Coverage 0.9118 (31/34) — variance vs run 1's 1.0, explained

Missing identities: `(084, doc 1, chunk-0000)`, `(032, doc 8, chunk-0000)`,
`(033, doc 8, chunk-0000)`.

- **032/033** (doc 8 table items) were fully covered in run 1 and each miss
  exactly one gold identity in run 2. Retrieval is local and deterministic —
  the same question returns the same chunks — so the variance is in the
  hosted answer model's citation selection, not in retrieval.
- **084** was a *failure* in run 1 and therefore not counted in its coverage
  denominator; in run 2 it is answered, but without citing its gold
  `chunk-0000`. Run 2's coverage is the first honest measurement for 084.

## 3. Abstention gate pre-study (D-P5-01) — P4 traces cannot calibrate it

`trace.abstention.top_score` distributions in run 2:

| Outcome | n | min | median | max |
|---|---|---|---|---|
| answers | 28 | -2.625 | -2.088 | -1.325 |
| refusals | 8 | -2.601 | -1.936 | -1.439 |

The distributions **overlap completely** (max refusal -1.439 ≥ min answer
-2.625); no retrieval-score threshold separates them. Expected, not a defect:
all 8 run-2 refusals are content-driven model abstentions (conflicting
entitlements, verifier removing all claims, context absent) — retrieval
returned relevant context for every one of them, so the retrieval score
carries no abstention signal in this corpus slice.

Conclusion recorded for D-P5-01: threshold calibration requires (a) the
P5-T01 labeled gold set, (b) items where retrieval genuinely fails to surface
relevant content, and (c) gate-enabled runs. The P4 gate checklist item
"retrieval abstention not exercisable — gate disabled per D-P5-01" now has
quantified support.

## Reproducibility

All numbers above derive from `corpus.jsonl` + `draft_metrics.json` in this
directory via `packages/eval/citation_metrics.py` functions
(`gold_identities`, `cited_identities`) — offline, zero hosted calls.