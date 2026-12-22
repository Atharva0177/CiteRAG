# P5-T01 — Final gold set freeze record

Date: 2026-12-22 (rev 2, same day). Task: [TASKS.md P5-T01](../../TASKS.md#p5-t01). Decision: D-F11.

Rev 1 froze sha `96838850…` with the unanswerable floor missed by one item (documented
deviation, owner decision pending). The owner then chose **"add item 101"**; this rev 2
implements that decision and re-freezes. Rev 1 is superseded — the file below is the only
frozen artifact.

## Frozen dataset

- **File:** [`packages/eval/gold/final_v1.jsonl`](../../packages/eval/gold/final_v1.jsonl)
- **SHA-256:** `eb744eb51fbfb1956aa5a3161cc2f653b67f24bfcdfd1cbdf28c85ca7809d895`
- **Items:** 100 — 99 derived from `draft_v1` (100 minus reviewed removal `050`) plus one
  reviewed addition (`gold-final-v1-101`)
- **Derivation:** `packages/eval/gold/finalize_gold.py` from immutable `draft_v1.jsonl` —
  IDs renumbered `gold-final-v1-NNN`, tag `final_v1`, one reviewed label edit (058), one
  reviewed removal (050), one reviewed addition (101). `--check` re-derivation matches the
  frozen bytes exactly (deterministic, byte-compare).
- **ID note:** draft-derived IDs keep their draft number (no compaction after the 050
  removal), so `gold-final-v1-050` is intentionally absent and `101` is the reviewed
  addition. Gaps document the review history; IDs are never reused or renumbered.

## Composition (D-F11 targets)

| Category | Count | Share | Target | Status |
|---|---|---|---|---|
| factoid | 34 | 34% | ~35% | met (approximate) |
| table | 26 | 26% | ~25% | met (approximate) |
| multi_passage | 15 | 15% | ~15% | met |
| cross_document | 10 | 10% | ~10% | met |
| unanswerable | 15 | **15%** | ≥15% | **met** |

Languages: en 88, hi 7, mr 5 → **12 Hindi/Marathi** (≥10 met, question-language reading).
Both review changes (050 out, 101 in) are English items, so language counts are unchanged.

## Review changes since rev 1

1. **`gold-final-v1-050` removed** (factoid). It asks for the same fact as `052` — Aetheris
   Q3 2026 total revenue $142.8M, +14.2% YoY from $125.0M — but anchors it to narrative
   block 351 with a figure-free prefix quote, while `052` anchors the identical answer to
   the income-statement table row (block 354) with a complete verbatim quote. The weaker
   duplicate goes; the stronger-anchored item stays.
2. **`gold-final-v1-101` added** (unanswerable, en). "What home office equipment allowance
   does Northstar Analytics provide for employees who work remotely?" — a verified genuine
   near-miss: doc 1 (Northstar handbook, 2 pages, 30 stored blocks) covers remote work
   (block 10) and travel reimbursement (block 17) but states **no** home-office allowance;
   the INR 25,000 allowance + INR 1,200 internet reimbursement exist only in the
   **Northwind** handbook (doc 2, block 49) — answering from doc 2 would be a
   company-attribution error, the same failure mode as the P4 live-smoke run-1 refusal.
   `document_scope: [1, 2]` (both checked); `review: first_pass` — included in the owner
   review sample below.

The owner's "add item 101" decision could not be implemented as a pure addition: 15/101 =
14.85% would still miss the floor **and** 101 items would exceed the D-F11 60–100 size
bound. The swap (one redundant answerable out, one verified unanswerable in) is the only
way to reach 15/100 = 15.0% within the bound. Rationale recorded in
[`label_review.md`](label_review.md) §floor restoration.

## Deviations

1. ~~Unanswerable 14% < 15% floor~~ — **resolved in rev 2** (swap above; floor met at
   15/100). The 058 label correction stands: label accuracy outranked composition, and the
   floor was restored without keeping a wrong label.
2. **Hindi/Marathi *documents* (strictest D-F11 reading).** Carried over from the draft:
   all 12 hi/mr questions target English sources because the owner corpus contains no
   Hindi/Marathi documents. Met under the schema reading (question language); cannot be met
   otherwise without fabricating documents (rejected). See draft README Known gaps §1.

## Label-accuracy review

[`proof/P5/label_review.md`](label_review.md): one relabel (`gold-draft-v1-058`
`unanswerable` → `table`/answerable, from stored doc-11 block-317 text), one removal (050,
redundant with 052), one addition (101, verified near-miss). Non-circularity argued in the
review doc — all verdicts rest on stored document text, not model output. P4 run evidence
checked against labels (abstentions 002/024/054/059 = model behavior, not label errors;
056 = table-granularity class, P5-T02 scope).

## Validation (all machine-checked, [`gold_validation.log`](gold_validation.log))

- `finalize_gold.py --check`: frozen bytes match re-derivation (byte compare) — OK
- `validate_draft.py --dataset final_v1.jsonl --dataset-tag final_v1`: 100 items valid,
  provenance resolved against PostgreSQL (13 documents; pages, blocks, chunks, verbatim
  quotes) — OK
- `validate_draft.py` (draft): still OK — derivation changes are backward-compatible
- `tests/test_finalize_gold.py`: 10 passed (removal, addition, collision and unknown-id
  guards added); full suite re-run recorded in the validation log

## Remaining for task acceptance

Independent human review of the sampled labels — **owner side**: **058** (relabeled),
**017** (caption edge case), **062/065** (one hi + one mr), **091** (unanswerable sample),
**101** (newly added — review the near-miss verdict), and sign-off on the **050 removal**.
Task stays `in_progress` until that review completes.