# P5-T01 — Final gold set freeze record

Date: 2026-12-22. Task: [TASKS.md P5-T01](../../TASKS.md#p5-t01). Decision: D-F11.

## Frozen dataset

- **File:** [`packages/eval/gold/final_v1.jsonl`](../../packages/eval/gold/final_v1.jsonl)
- **SHA-256:** `968388505fd8374c72706f2dc72b6f292d91d4523acaacf53e40c47c98e78ec9`
- **Items:** 100 (top of the D-F11 60–100 range)
- **Derivation:** `packages/eval/gold/finalize_gold.py` from immutable `draft_v1.jsonl` —
  IDs renumbered `gold-final-v1-NNN`, tag `final_v1`, one reviewed label edit.
  `--check` re-derivation matches the frozen bytes exactly (deterministic).

## Composition (D-F11 targets)

| Category | Count | Share | Target | Status |
|---|---|---|---|---|
| factoid | 35 | 35% | ~35% | met |
| table | 26 | 26% | ~25% | met (approximate) |
| multi_passage | 15 | 15% | ~15% | met |
| cross_document | 10 | 10% | ~10% | met |
| unanswerable | 14 | 14% | ≥15% | **missed by 1 — deviation below** |

Languages: en 88, hi 7, mr 5 → **12 Hindi/Marathi** (≥10 met, question-language reading).

## Deviations (documented, per TASKS.md P5-T01 step 4)

1. **Unanswerable 14% < 15% floor.** Caused by the 058 label correction (below): the item
   was mislabeled and label accuracy outranks composition. Keeping a wrong label to satisfy
   the floor would corrupt refusal accuracy at P5-T03 (an answerable question scored as a
   correct refusal). Owner option: add one genuinely-unanswerable question as
   `gold-final-v1-101` to restore the floor — decision pending, deviation valid meanwhile.
2. **Hindi/Marathi *documents* (strictest D-F11 reading).** Carried over from the draft:
   all 12 hi/mr questions target English sources because the owner corpus contains no
   Hindi/Marathi documents. Met under the schema reading (question language); cannot be met
   otherwise without fabricating documents (rejected). See draft README Known gaps §1.

## Label-accuracy review

[`proof/P5/label_review.md`](label_review.md): one correction — `gold-draft-v1-058`
relabeled `unanswerable` → `table`/answerable from the stored document text (doc 11,
block 317 tenure-tier PTO table states the annual accrual in days). Non-circularity
argued in the review doc. All other labels stand; P4 run evidence checked against them
(abstentions 002/024/054/059 = model behavior, not label errors; 056 = table-granularity
class, P5-T02 scope).

## Validation (all machine-checked, [`gold_validation.log`](gold_validation.log))

- `finalize_gold.py --check`: frozen bytes match re-derivation — OK
- `validate_draft.py --dataset final_v1.jsonl --dataset-tag final_v1`: 100 items valid,
  provenance resolved against PostgreSQL (13 documents; pages, blocks, chunks, verbatim
  quotes) — OK. The 058 table quote is the **verbatim stored LaTeX row**
  (`0 to 2 Years & 18 Days (144 hrs) & …`); an earlier pipe-rendered form failed
  validation and was corrected before the freeze (the pipeline-rendered pipe form is not
  stored text).
- `validate_draft.py` (draft): still OK — the `--dataset-tag` generalization is
  backward-compatible.
- `tests/test_finalize_gold.py`: 6 passed; full suite 987 passed / 8 skipped.

## Remaining for task acceptance

Independent human review of the sampled labels (058, 017, 062, 065, 091 — sample listed in
the label-review doc) — **owner side**. Task stays `in_progress` until that review and any
owner decision on deviation option 1 (add item 101) or acceptance of the documented
deviation.