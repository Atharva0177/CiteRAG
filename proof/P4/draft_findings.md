# P4-T08 draft corpus findings — live run 2026-12-19

Hand-written analysis of the recorded corpus (`corpus.jsonl`, `answers/`,
`removed_claims.jsonl`, `refusals.md`, `draft_metrics.md/.json`). The tables
and metrics are machine-generated (`run_answer_draft.py`, re-renderable with
`--re-render` at zero hosted calls); this document is the interpretation.

## 1. Provenance

- Git SHA: `0c231ad10bb7cbc71fd9e3050ed0dcdb966fccd3` (branch `p4-t08-answer-corpus`)
- Config hash: `c48abeec4303bb7f94c40857299b8638c5be74b9774b9cdcba931b71fc557dc9`
- Models: answer `nvidia/nemotron-3.5-super-vl-120b-a12b`, embed
  `nvidia/nemotron-3.5-embed-8b`, rerank `nvidia/nemotron-3.5-rerank-8b`,
  verify `qwen/qwen4-35b-a3b` (post D-P4-02 swap); rewrite never triggered
  (standalone single-turn questions)
- Pipeline: production `stream_chat` (same code path as POST /chat), full
  collection scope, 36 fresh conversations in `citerag_gold`
- Hosted calls spent: **143** (estimated ~216 at selection time; within the
  approved ~220 budget)
- Per-turn latency: min 2.93 s, median 11.4 s, max 44.4 s

## 2. Outcome distribution (36 runs)

| outcome | count | notes |
|---|---|---|
| answer | 20 | all 20 passed structural+quote+entailment verification on the first attempt (repair `not_needed`) |
| refusal | 7 | 6 model abstentions + 1 all-claims-removed (section 4) |
| failure | 9 | all 9: invalid initial answer output, single repair call spent, still invalid (section 3) |

Audit violations: **0** — no displayed claim lacks a citation/quote, no
failed- or unsupported-verdict claim is displayed, no removed claim's text
appears in any final output.

## 3. Failure analysis — the repair-prompt contradiction (9/36 runs, 25%)

All 9 failures share one shape: the initial answer output was invalid, the
bounded repair call (FR-GEN-2 / D-F07, exactly one attempt) was spent, and
the repaired output was invalid again (`repair_status: repair_invalid`).

- **8 schema failures** — `quote has N words (max 25)` (FR-GEN-3 /
  `MAX_QUOTE_WORDS`): quotes of 26–45 words in `paragraphs[0][0]`. Items:
  084, 013, 020, 006, 019, 024, 072, 056.
- **1 syntax failure** — 083: `Unterminated string starting at ... char
  1946` (output truncated mid-string). The raw output is not persisted (audit
  records are redacted and never rendered) and `finish_reason` is not in the
  trace, so the truncation cause (max_tokens vs. provider) is not
  determinable from the corpus alone.

Root cause of the 8 schema failures: the repair prompt instructs
"Fix only the JSON syntax; do not add, remove, or reword factual content"
(`json_repair.py`), but fixing a quote-length violation **requires**
shortening the quote. The repair call is therefore forbidden from making the
edit that would fix the violation — a 0/9 repair success rate on schema
violations is the predictable result. The answer model's initial-output
schema compliance rate was 27/36 (75%).

This is a product decision point, not an eval fix: options include allowing
quote shortening (prefix truncation preserves verbatimness) in the repair
prompt/schema, regenerating with the strict prompt on schema violation, or
stronger quote-length instruction in the answer prompt. Each changes
production behavior and needs its own task with tests.

## 4. Refusals (7 recorded; ≥5 required)

- **6 model abstentions** (059, 002, 100, 053, 055, 057): the answerer
  returned `abstain=true` with an honest context-insufficiency reason; zero
  claims ever reached the verifier (`total_claims: 0`, `all_removed: false`).
  002 is notable: the model refused because context chunks C1–C4 gave
  *conflicting* leave entitlements — no single authoritative value.
- **1 all-claims-removed** (054, model insufficiency): 1 claim, quote match
  91.4 below the 92 threshold → removed → all removed → refusal. The claim is
  listed in `removed_claims.jsonl` with verdict/reason/regeneration result
  and `appears_in_final: false`.
- **Retrieval abstention: 0 examples, mechanism not exercisable.** The
  abstention gate is disabled in the dev configuration for every run
  (`gate_enabled: false`, `reason: gate_disabled_uninitialized`, frozen NULL
  threshold per D-P5-01). The spec's "as applicable" qualifier covers this;
  calibration is prerequisite work (P5).
- 058 (gold `partially_answerable`, empty `expected_sources`) produced a
  legitimate answer and is recorded as one — not forced into a refusal.

## 5. Metrics vs. P4 gate

| metric | value | gate | verdict |
|---|---|---|---|
| citation precision | 0.7879 (26/33 chips) | ≥ 0.95 | **not met** |
| unsupported claim rate | 0.0000 (0/29 claims; 1 unavailable counted separately) | ≤ 3% | met |
| citation coverage (recall prep) | 0.9200 (23/25 gold chunks) | — | reported |
| audit violations | 0 | 0 | met |

Precision-miss attribution (7 of 33 displayed chips):

- **3 from 058** — the model answered a `partially_answerable` item with
  grounded tenure-band claims citing document 11 (C1/C4); gold has empty
  `expected_sources`, so every chip misses by construction. Excluding 058,
  precision is 26/30 = 0.867 — still below the gate.
- **4 from adjacent table parts** — 010 cited `table-part-65-0` (gold
  `table-part-64-0`); 062 cited `table-part-28-0` (gold `table-part-27-0`);
  066 cited `table-part-116-0` + `chunk-0000` (gold `table-part-137-0`).
  Tables split into many small parts; the model cites a neighboring part of
  the same table. Related to the open parser-granularity follow-up.

Coverage misses: 032 and 033 each cite the table part but not the prose
chunk `(8, chunk-0000)` the gold expects alongside it.

The unsupported rate of 0.0 (29 initial claims, qwen verifier) is the
D-P4-02 deferred quality-evaluation evidence: no displayed claim was
verdict-unsupported, and the single unavailable claim (054, quote-stage
failure) was removed and refused rather than displayed.

## 6. Removals and regeneration

- `removed_claims.jsonl`: exactly 1 entry (054, claim 0, quote-stage
  failure at 91.4 < 92), `appears_in_final: false`.
- Regeneration (P4-T05 strict path): **0 firings** across the whole corpus —
  every answer verified on the first attempt; the only removal path led
  straight to refusal. The regeneration branch is unexercised by this corpus
  (it is covered by offline tests).

## 7. Follow-ups (decision points — none taken here)

1. **Repair/schema contradiction** (section 3): fix the repair contract so
   quote-length violations are repairable, or regenerate on schema violation.
   ~9 failed runs would then be re-runnable.
2. **083 truncation**: capture `finish_reason` (and output length) in the
   answer-path audit record to make truncation diagnosable.
3. **058 answerability**: gold labeling (`partially_answerable`, no expected
   sources) vs. the model's grounded partial answer — labeling or policy
   decision.
4. **Table citation misses**: adjacent-part citations (010/062/066) — table
   chunk granularity or gold annotation of acceptable neighboring parts.
5. **Abstention gate calibration** (P5 prerequisite) before retrieval
   abstention can be exemplified in refusals.
6. **Re-run economics**: the 9 failed items cost ~4 calls each to re-run;
   any re-run needs explicit quota approval.