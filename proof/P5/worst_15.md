# P5-T07 — Worst-15 end-to-end error analysis

**Source run:** bundled live 100-question re-evaluation (eval_runs row 23,
generation git `30a67d3`, corpus sha `0eb3b570…`), judged at row 24
(judge qwen4-35b-a3b per D-P5-07). Per-item traces:
`proof/P5/bundled_run/corpus.jsonl` + `proof/P5/bundled_run/answers/<item_id>.json`.
Judge rationales: `proof/P5/judge/raw_judgments.jsonl`.

## Selection criteria (frozen)

1. **All 10 items judged 0.5** by the P5-T06 judge (scores 0.5 or below;
   there are none below 0.5): 001, 007, 015, 019, 051, 060, 061, 069, 075, 084.
2. **5 over-refusals with gold retrieved** (the worst failure mode — the
   system refused an answerable question despite having the gold chunk in
   the final 8). Pool: 20 of 35 refusals are over-refusals; ranked by
   `(gold not in final 8, item_id)`; first five taken: 002, 020, 024, 026, 028.

Extraction script (gitignored, kept as evidence): `storage/tmp_worst15.py`
→ `storage/tmp_worst15_dump.json`. Gold matching uses `(document_id,
chunk_id)` pairs because `chunk-0000` repeats across documents.

## Headline finding

**Retrieval is not the failure mode for any of the 15 items.** In all 15,
the gold chunk(s) are in the final 8 — rank 1 in 14 of 15 (075 has both gold
chunks at ranks 1–2). Parsing, chunking, rerank and context assembly are
clean for this set. The losses are concentrated in two stages:

- **Answer completeness (10/10 judged-0.5):** the answer is correct and
  grounded but drops adjacent detail present in the gold answer.
- **Refusal (5/5 over-refusals):** 3 marginal abstention-threshold misses
  (margin 0.03–0.13 below the −2.423404 pin), 1 model-caused conflict
  refusal, 1 verifier removal.

---

## Group A — judged 0.5 (answer-stage completeness)

Common profile: abstention passes with margin (top_score −1.50…−2.24 vs
threshold −2.423404), all citations `supported`, quote gate passed, latency
within budget. Failure is at the **answer** stage only.

### 001 — en, factoid — "standard working hours + meal break"

- Gold `(1, chunk-0000)` retrieved rank 1. top_score −1.500 (passes by 0.92).
- Answer: 1 claim, exact quote, `supported`, single-block bbox (p1).
- **Miss:** omits the shifted-schedule option and core collaboration hours
  (11:00–15:00) that the gold answer includes.
- Note: item is on the 13-item human-audit worksheet (audit item 001); the
  worksheet records a visible sentence duplication in the displayed answer —
  pending owner audit.
- Latency: total 6.03 s (answering 2.50 s, verifying 1.75 s). Normal.

### 007 — en, factoid — "hybrid in-office requirements + remote approval"

- Gold `(2, chunk-0000)` rank 1. top_score −2.016 (passes).
- Answer: 2 claims, both `supported`. **Claim-text compression:** claim 1's
  text drops the "remote-eligible in the job description" qualifier even
  though the quote contains it in full. Entailment still passes (the
  truncated claim remains true).
- Judge: omission of the remote-eligible condition → 0.5.
- Latency: total 10.66 s (answering 4.50 s, verifying 3.32 s). Within budget.

### 015 — en, factoid — "buffer retention + behaviour at 100%"

- Gold `(4, chunk-0000)` rank 1. top_score −1.778 (passes).
- Answer: 2 claims, both `supported`, answering exactly what was asked
  (30 days; drop-oldest-acknowledged at 100%).
- **Miss:** gold answer contains a third sentence (95% storage-pressure
  warning) that the question does not ask for. The judge scores against the
  gold answer, so the omission costs 0.5.
- **Classification: gold scope > question scope.** Not a system defect;
  judge-rubric strictness on gold granularity. Disposition under D-P5-03.

### 019 — en, multi_passage — "root cause of INC-2026-071"

- Gold `(5, chunk-0000)` rank 1. top_score −1.897 (passes).
- Answer: 1 claim, `supported`. **Quote truncation:** the quote ends
  mid-sentence ("…The database proxy enforced a") because the source block
  boundary falls there; the claim text completes the thought (720 max vs 600
  limit, queueing, timeouts) and is still `supported`.
- **Miss:** omits that automatic retries amplified demand during peak
  ingestion (part of the gold root-cause explanation).
- Latency: total 6.81 s. Normal.

### 051 — en, factoid — "Q4 2026 revenue guidance (Aetheris)"

- Gold `(13, chunk-0000)` rank 1. top_score −1.695 (passes).
- Answer: 1 claim, `supported`, quote-match **92.21** — barely above the
  92 quote gate (D-P5-02 recalibration; run label `p5-t04-v2`). Quote is a
  fragment without terminal punctuation.
- **Miss:** omits the operating-margin target (20.5%–21.5%) included in the
  gold answer. The question asks only for revenue guidance — same
  gold-scope>question-scope pattern as 015.
- Latency: total 4.79 s. Normal.

### 060 — en, cross_document — "API 3.2 in ASH spec vs Northstar migration plan"

- Both gold chunks `(10, chunk-0000)` and `(4, chunk-0000)` retrieved at
  ranks 1–2. top_score −2.238 (passes by 0.19 — narrowest margin in Group A).
- Answer: 2 claims, one per document, both `supported`. Cross-document
  synthesis is nearly complete.
- **Miss:** omits that the Northstar scope explicitly includes Atlas Sensor
  Hub devices on cloud API 3.2 (the linking fact).
- Latency: total 11.86 s (verifying 4.76 s). Within budget.

### 061 — en, factoid — "distance for Permanent Remote Status"

- Gold `(11, chunk-0000)` rank 1. top_score −1.925 (passes).
- Answer: 1 claim, `supported` — states 65 km, exactly what was asked.
- **Miss:** gold adds the written-approval requirement (Department VP +
  Chief People Officer). Gold scope > question scope, as in 015/051.
- Latency: total 6.18 s. Normal.

### 069 — mr, table — "M3 final date (Project Northstar)"

- Gold `(10, table-part-284-0)` rank 1. top_score −2.244 (passes by 0.18).
- Answer: 1 claim, `supported`. Quote is a pipe-joined table row
  ("M3 — Data replication validated | 31 Mar 2027") — the quote stage
  serializes table rows; correct but visually raw.
- **Miss:** omits the exit-evidence requirement (24-hour replication test,
  lag < 60 s). Date itself correct.
- **Language note:** question is Marathi; the answer text is English. The
  judge scores content only, so this did not affect the score, but it is a
  language-consistency observation for the record.
- Latency: total 5.11 s. Normal.

### 075 — en, multi_passage — "acceptance test for local buffering"

- Both gold chunks `(4, table-part-109-0)` and `(4, chunk-0000)` retrieved
  (ranks 1–2). top_score −2.244 (passes by 0.18).
- Rewrite fired (`under_specified` trigger, Lightning, 1 gateway call).
- Answer: 1 claim, `supported`. **Claim-text compression:** the quote
  contains the full table row ("ASH-T02 | Disconnect WAN for 2 hours | …")
  but the claim text drops the "disconnect WAN for 2 hours" procedure step,
  keeping only test ID + pass criterion.
- Latency: total 5.27 s. Normal.

### 084 — en, cross_document — "handbook vs policy: same meal cap / taxi threshold"

- Both gold chunks `(8, chunk-0000)` and `(1, chunk-0000)` retrieved at
  ranks 1–2. top_score −2.180 (passes).
- Answer: **two verifier rounds** (2 records × 2 claims) — the strict
  regeneration path fired; final claim is `supported`. Quote renders the
  rupee sign as the ■ glyph (U+25A0) — known corpus glyph issue, already
  noted in the gold answer itself.
- **Miss:** attributes the values to the Finance & Procurement Policy only;
  omits the Employee Handbook attribution and the explicit "Yes — both
  state the same values" comparison the yes/no question asks for.
- Latency: **22.37 s — slowest item in the run** (answering 12.49 s,
  verifying 7.97 s), driven by the regeneration path. Still under the 30 s
  target, but the latency contribution of regeneration is visible here.

### Group A synthesis

| Sub-cause | Items |
|---|---|
| Answer drops adjacent gold detail (correct + grounded, incomplete) | 001, 019, 051, 060, 069 |
| Gold scope exceeds question scope (judge rubric = gold fidelity) | 015, 061, (051 partially) |
| Claim-text compression (quote full, claim truncated; entailment still passes) | 007, 075, (084) |
| Cross-doc comparison not made explicit (yes/no question) | 084 |

Zero misses at parsing, chunking, retrieval, rerank, context, entailment or
citation-region stages for Group A.

---

## Group B — over-refusals with gold retrieved (5)

All five: gold chunk(s) in final 8, item labeled answerable, system refused.
These are the items that drag answerable coverage to 65/85 = 0.765.

### 002 — en, factoid — "annual leave days + carry-forward"

- Gate passed (top_score −1.912). Both gold chunks `(1, chunk-0000)` and
  `(1, table-part-12-0)` retrieved.
- **Refusal cause: model-caused conflict policy.** Refusal reason:
  "Conflicting annual leave and carry-forward figures across Northstar
  Analytics documents (C1, C2, C3, C4) prevent a single definitive answer."
  The retrieved set contains leave figures from multiple documents that
  disagree; the answer model chose to refuse rather than pick the
  authoritative Northstar source.
- User impact: an answerable, gold-retrieved question refused.
- Follow-up: D-P5-03 — either prompt-level conflict-resolution guidance
  (prefer the document the question names) or accept as conservative
  tradeoff. Note the parallel case 058 (not in worst-15) refused for the
  same reason with Aetheris figures.

### 020 — en, factoid — "how INC-2026-071 was resolved / backlog drained"

- **Refusal cause: marginal abstention miss.** Gold `(5, chunk-0000)` at
  rank 1; top_score −2.4521 vs threshold −2.423404 → **below by 0.0287**.
- Retrieval perfect; the rerank top score simply landed just under the
  calibrated pin (D-P5-01, `p5-t03-v1`).
- User impact: refused despite rank-1 gold.

### 024 — en, multi_passage — "FY2026 capacity / capex / long-term goals"

- Gate passed (top_score −1.748). Gold `(6, chunk-0000)` rank 1.
- **Refusal cause: verifier removal.** The model emitted 1 factual claim
  for a three-part question; verification removed all claims
  ("verification removed all 1 factual claims"), forcing refusal.
- Likely mechanism: the multi-part gold compressed into a single claim
  whose quote/entailment did not survive the gate.
- User impact: refused despite rank-1 gold.
- Follow-up: D-P5-03 — answer-prompt guidance to emit one claim per asked
  sub-part for multi-part questions.

### 026 — en, table — "sick leave allowance in Northwind leave table"

- **Refusal cause: marginal abstention miss.** Gold `(2, table-part-42-0)`
  at rank 1; top_score −2.5181 → **below by 0.0947**.
- Rewrite fired (`under_specified` — "Northwind leave table"), 1 gateway
  call; rewrite did not lift the score above threshold.
- User impact: refused despite rank-1 gold.

### 028 — en, factoid — "crop study dataset split + rationale"

- **Refusal cause: marginal abstention miss.** Gold `(7, chunk-0000)` at
  rank 1; top_score −2.5569 → **below by 0.1335**.
- User impact: refused despite rank-1 gold.

### Group B synthesis

| Sub-cause | Items | Margin |
|---|---|---|
| Abstention threshold miss (gold rank 1, score 0.03–0.13 below pin) | 020, 026, 028 | −0.029 / −0.095 / −0.134 |
| Model-caused conflict refusal (gold retrieved, documents disagree) | 002 | gate passed |
| Verifier removal (single claim for multi-part question) | 024 | gate passed |

All five map to the documented over-refusal/coverage tradeoff (D-P5-01) and
are the evidence base for any D-P5-03 threshold discussion. Lowering the
threshold would recover 020/026/028 but risks the refusal-accuracy gate
(15/15 = 1.0 on unanswerables); this tradeoff is recorded, not acted on.

---

## Stage-by-stage verdict (required coverage)

| Stage | Verdict for worst-15 | Evidence |
|---|---|---|
| Parsing | Clean | gold blocks present and quotable in all 15 |
| Chunking | Clean | gold chunk ids resolve in all 15 (table chunks included: 026, 069, 075) |
| Retrieval | Clean | gold in final 8 in 15/15; rank 1 in 14/15 |
| Rerank | Clean for retrieval; **score calibration** implicated in 3 refusals | 020/026/028 top scores 0.03–0.13 below pin |
| Context | Clean | cited chunks carry the gold text in all answered items |
| Answer | **Failure stage** — completeness (10) ; conflict policy (002) ; multi-part compression (024) | Group A/B above |
| Quote | Minor artifacts only: mid-sentence block truncation (019), pipe-joined table rows (069/075), ■ glyph (084), fragment w/o terminal punctuation (051); all passed the 92 gate | citations[].quote |
| Entailment | Clean — every displayed claim `supported`; no unsupported claims in worst-15 | citations[].verdict |
| Refusal | 5 over-refusals analyzed above; 0 wrong refusals of unanswerables in this set | refusal_reason + abstention |
| Citation region | Clean — single-block bboxes resolve on the cited pages in all answered items | citations[].blocks |
| Latency | All within budget; slowest 084 at 22.37 s (regeneration path); run p95 14.86 s | latency_ms |

## Disposition (feeds target_decisions.md / D-P5-03)

1. **No retrieval-side misses** in the worst-15 — no rerank/chunking
   remediation indicated by this analysis.
2. **Answer-completeness pattern (Group A):** candidate answers are
   correct, grounded and cited; losses come from omitting adjacent gold
   detail, and in 3 items (015/051/061) the omitted detail was not asked
   for. Two candidate follow-ups, both owner decisions under D-P5-03:
   (a) prompt-level exhaustiveness guidance (answer all clauses of the
   source passage), (b) accept gold-fidelity strictness as-is and treat
   0.5 scores as rubric artifacts. No metric gate is violated either way
   (correctness 0.9231 ≥ 0.85).
3. **Abstention marginal misses (020/026/028):** recorded as calibration
   evidence for D-P5-03; threshold change requires new evidence + Atharva
   approval + eval re-run (change control). Not acted on.
4. **002 conflict refusal / 024 verifier removal:** individual follow-ups
   recorded above; both are answer/verify-stage policy questions, owner
   decision.