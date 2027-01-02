# Gold re-pin to the fact-level index (D-P5-08, 2027-01-02)

Owner decision 2027-01-02 ("fix all the listed issues" → "Re-pin gold now").

## What

The chunk-granularity re-ingest replaced the 56-chunk index with 102 fact-level chunks
reusing the per-document chunk-id namespace for different content. Gold
`expected_sources` pin block ids (preserved exactly by the re-ingest, parse diff
363/363) but their `chunk_ids` strings pointed at the superseded index. This re-pin
remaps every source's `chunk_ids` to the chunks carrying its expected blocks.

## Artifacts

- `packages/eval/gold/block_chunk_map.json` — committed block → [[document_id,
  chunk_id], …] snapshot (215 blocks, sha256 `b26e63189d121bbaadc62a6e0f3b046c9bf47a0af91b4b5dc613f301b37b6810`),
  extracted 2027-01-02 via
  `SELECT cb.block_id, c.document_id, c.chunk_id FROM chunk_blocks cb JOIN chunks c ON c.id = cb.chunk_id`
  on the landed index (commit `02cf1bc`, 102 chunks / 265 chunk_blocks rows).
- `packages/eval/gold/final_v1.jsonl` — rev-4 bytes, sha256
  `ff67d68b8094c29d1653c29f434d22f44b13bb83af35905c91218084d668489d` (supersedes
  rev-3 `af5fdfbe…` for forward evaluation).
- `rescore_repinned_preview.json` — LLM-free offline re-score of the row-35 gate-off
  corpus against rev-4 gold (`run_full`, no `--dsn`; corpus copied to scratch so the
  committed corpus artifact stays untouched). Headline: MRR 0.9569 (was 0.6927),
  citation precision 0.9483 = 110/116 (was 0.50), coverage 0.6642, recall@8 chunk
  0.9882 / page 1.0. Preview only — authoritative numbers come from the owner-approved
  gated live re-evaluation (pending).
- Derivation + validation record: [final_gold_set.md rev-4 section](../final_gold_set.md).

## Invariants

- Change surface verified by field diff: `expected_sources.chunk_ids` only; 72/125
  sources changed, 53 already correct. Quotes, answers, categories, answerability,
  review notes byte-identical.
- Fail-closed re-pin: unmapped block or document mismatch raises.
- `finalize_gold.py --check` matches; `validate_draft.py` resolves against live PG
  (100 items, 13 documents); `tests/test_finalize_gold.py` 63 passed (re-pin tests
  RED-first, incl. full re-derivation invariant).
- Abstention rev-3 selection unaffected (consumes labels + scores, never
  expected_sources). Quote-calibration scope disposition recorded in D-P5-08 and the
  rev-4 section — no fresh quote recalibration; the production quote path consumes
  answer quotes vs retrieved chunk text, neither of which the re-pin touches.