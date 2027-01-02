## §4 target check — eval_runs row 35

Raw rows: `proof/P5/chunk_rework_2027-01-02/eval_run_rows.jsonl` · traces: `proof/P5/bundled_run/corpus.jsonl` · answers: `proof/P5/bundled_run/answers/`
Provenance: git `ede73080eec00ba85d61ef32f5f9b0ffae644bdf`, config hash `26b68d167157b054a91a9a7a39f6e28106df95f45e089b7ab2fb89747b275deb`

| Metric | Target | Value | Verdict |
|---|---|---|---|
| Recall@8 (chunk) (`recall_at_k_chunk`) | >= 0.9000 | 1.0000 | PASS |
| MRR (`mrr`) | >= 0.7500 | 0.6927 | **FAIL** |
| Citation precision (`citation_precision`) | >= 0.9500 | 0.5000 | **FAIL** |
| Citation recall (`citation_recall`) | >= 0.9800 | 1.0000 | PASS |
| Unsupported claim rate (`unsupported_claim_rate`) | <= 0.0300 | 0.0156 | PASS |
| Refusal accuracy (`refusal_accuracy`) | >= 0.9000 | 0.8667 | **FAIL** |
| Answer correctness (`answer_correctness`) | >= 0.8500 | 0.8924 | PASS |
| Latency p95 (answer total, ms) (`latency_answer_total_p95_ms`) | <= 30.00 s | 11.32 s | PASS |

Denominators: 100 records → 79 answers, 18 refusals, 3 failures.

Per-language answer correctness:

- combined: 0.8924 (n=79)
- en: 0.8897 (n=68)
- hi: 1.0000 (n=6)
- mr: 0.8000 (n=5)

**3 target(s) FAIL** — each miss must be dispositioned under D-P5-03 in `proof/P5/target_decisions.md` before the P5 gate.

---

## Miss dispositions (2027-01-02, chunk-rework re-proof)

Exit code 1 as expected (plan Task 11 Step 5). Three targets fail; each miss is a
known consequence of the fact-level re-ingest, measured against a frozen gold whose
chunk/citation pins predate the re-chunk. No target was edited to pass.

### 1. MRR 0.6927 < 0.75 — ID-namespace artifact, accepted

The retrieval matcher (`packages/eval/retrieval_metrics.py::reciprocal_rank`) matches
gold `expected_sources[].chunk_ids` **strings** against ranked chunk-id strings. The
frozen gold (sha256 `df68b75b…`) pins the **old** 56-chunk index; the new 102-chunk
fact-level index reuses the same id namespace (`chunk-0000`, `chunk-0001`, …) for
*different* content. Chunk-level recall@8 (1.0) and MRR (0.6927) therefore no longer
measure what they measured at baseline row 24 (MRR 0.9863): a gold `chunk-0000` hit
now means "some chunk with the colliding id landed in top-8", and rank shifts among
finer chunks move reciprocal rank without any evidence loss.

The chunk-invariant page-level check passes: **recall@8 (page) = 1.0** (page-span
overlap against gold pages). A valid chunk-level MRR re-proof would require re-pinning
the gold to the new chunk ids — a new gold revision, out of scope here (gold is frozen;
hashes recorded in `metrics.json` provenance).

### 2. Citation precision 0.5000 < 0.95 — stale gold pins, accepted; block-level audit is the valid check

`citation_metrics.citation_precision` compares cited `(document_id, chunk_id)` pairs
(chip labels resolved through trace context) against the same frozen old-index pins.
Probe over the 79 answered items: 26 exact-set matches, 18 partial, 33 zero — every
zero-match example is the same stale-pin pattern, correct document and correct fact,
different chunk id (e.g. `gold-final-v1-060`: gold expects doc 4 `chunk-0000`, answer
cites doc 4 `chunk-0002`; `gold-final-v1-013`: gold doc 3 `chunk-0000`, cited doc 3
`chunk-0003`). Citation **recall = 1.0** (113/113 claims cited) and unsupported rate
0.0156 (≤ 3% target, PASS) are unaffected by the pinning.

The chunk-invariant check is the block-level highlight audit
(`citation_audit.csv`, `citation_audit_records.jsonl`, command in
`citation_audit_summary.md`): **89/100 PASS**, 11 FAIL, all dispositioned:

| Failure | Items | Disposition |
|---|---|---|
| transient source failures (no citations) | 083, 086, 088 | the three documented transient NIM JSON failures of the gate-off run (rev-3 report, `source_run_notes`); outcome=failure, audit fails them honestly |
| gate-off answerable refusals (0 citations) | 002, 038, 054, 058, 064 | pipeline-level refusals of the gate-off calibration corpus — exactly the rev-3 selection's 5 over-refusals at gate level; the production gate at -2.471866 does not produce these (see battery) |
| gate-off false acceptance | 056, 098 | the two known gate-off false-acceptances (056 = rev-3 `false_acceptances`; 098 = next harmful flip at -2.529984, the selected threshold's margin) |
| answered, citation misses expected block | 019 | block-selection shift under fact-level chunks (gold expects doc 5 block 130; answer cited one citation on doc 5 that does not carry it); kept visible, not excused |

### 3. Refusal accuracy 0.8667 < 0.90 — gate-off corpus by design; gated number passes

This corpus is the **gate-off** calibration run (Task 10): abstention gate disabled so
every item carries a gate-free top score for threshold selection. Its corpus-level
refusal accuracy (13/15 = 0.8667) measures gate-off behavior, which the §4 target was
never meant to describe. The production-gated number at the selected rev-3 threshold
(-2.471866, `recal-2027-01-02-v1`) is **14/15 = 0.9333 ≥ 0.90**, rule-enforced at
selection (`abstention_recalibration_selection_rev3.json`). Live post-fix behavior is
verified by the scenario battery (Step 6, `battery_results.json`).

### Provenance note — eval_runs row 34 deleted

The first `run_full.py` invocation passed `--config` as a file
(`config/retrieval.yaml`); the provenance hash function hashes a **directory**
(`run_retrieval.config_hash` rglobs its argument), so row 34 stored the empty-input
sha256 `e3b0c442…`. Row 34 (created this session, identical metrics otherwise) was
deleted; row 35 re-stored with `--config config` and correct config hash
`26b68d16…`. No hosted quota was consumed by either run (LLM-free harness).

---

## Rev-4 addendum (2027-01-02, D-P5-08) — dispositions superseded by owner decision

Owner approved the gold re-pin ("fix all the listed issues" → "Re-pin gold now"). The
instrument misses above (MRR, citation precision) are fixed at the instrument level:
`final_v1.jsonl` rev-4 (sha256 `ff67d68b…`) remaps every source's `chunk_ids` through
the preserved block layer — quotes, answers, labels byte-identical; 72/125 sources
changed. Record: [final_gold_set.md rev-4](../final_gold_set.md),
[proof/P5/gold_repin_2027-01-02/](../gold_repin_2027-01-02/), D-P5-08 in
[DECISION.md](../../../DECISION.md).

**Offline re-score preview** (LLM-free, this row-35 gate-off corpus vs rev-4 gold,
`rescore_repinned_preview.json`):

| Metric | Row-35 (old gold) | Re-score (rev-4 gold) | Target | Preview verdict |
|---|---|---|---|---|
| MRR | 0.6927 FAIL | **0.9569** | ≥ 0.75 | PASS |
| Citation precision | 0.5000 FAIL | **0.9483** (110/116) | ≥ 0.95 | FAIL by 0.0017 |
| Citation coverage | 0.4815 | 0.6642 | — | diagnostic |
| recall@8 chunk / page | 1.0 / 1.0 | 0.9882 / 1.0 | ≥ 0.90 | PASS |
| Refusal accuracy | 0.8667 FAIL | 0.8667 (unchanged) | ≥ 0.90 | pending gated run |

The 6 unmatched precision chips include the gate-off false acceptances **056/098**
(unanswerable items have empty `expected_sources` — any citation from them is unmatched
by construction) and 019. The owner-approved **gated confirmation run** (same question,
"Run gated confirmation") refuses 056/098 by construction, removing their chips; it is
the authoritative measurement for refusal accuracy and final precision. Until that row
exists, the preview is diagnostic only — row 35 above stays the recorded baseline and
was not edited.
