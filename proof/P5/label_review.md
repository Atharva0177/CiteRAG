# P5-T01 label-accuracy review

Date: 2026-12-22. Scope: the label-accuracy step of TASKS.md P5-T01 ("Review ambiguity,
alternate valid sources, answerability, and label accuracy"). One label was re-examined and
corrected; all other draft labels stand as second-pass-approved.

## Method

Labels are re-judged **from the stored document text**, not from model output. Run evidence
(P4 corpus runs) is used only to *prompt* re-examination; the verdict must be one a careful
human reviewer reading the same stored blocks would reach. Relabeling an item to match what
the model happened to answer would be circular and is rejected.

## gold-draft-v1-058 — relabeled unanswerable → answerable (category: table)

**Question:** "What is the annual leave allowance in days for Aetheris Systems employees?"

**Draft label:** category `unanswerable`, `expected_answer: null`, `expected_sources: []`,
answerability page `partially_answerable` / chunk `unanswerable`. Draft review note:
"The Aetheris handbook states PTO accrual in days by tenure tier (table block 317) but
never a single annual leave allowance figure; the question asks for a number the document
does not give."

**Stored document evidence (document 11, Aetheris Systems handbook, page 1):**

- Block 316 (Text): "Full-time employees accrue Paid Time Off on a bi-weekly basis starting
  on their first day of employment."
- Block 317 (Table): tenure-tier PTO accrual — "0 to 2 Years | 18 Days (144 hrs) | …
  3 to 5 Years | 22 Days (176 …" — annual accrual 18 days (0–2 yrs), 22 days (3–5 yrs),
  26 days (6+ yrs).

**Re-review verdict:** the draft applied an over-literal "single figure" reading. The
question asks for the annual leave allowance *in days*; the stored table states exactly
that, by tenure tier. A human reviewer reading block 317 would label this **answerable**
with the tiered figures as the expected answer. The draft's own review note concedes the
table "states PTO accrual in days by tenure tier" — the document does give the allowance;
it gives it as a tiered schedule, which is the complete answer.

**Non-circularity check:** the P4 run-2 answer (two claims, both `supported` by the
verifier, tenure tiers 18/22/26) matches the corrected label. The re-review was triggered
by that answer, but the verdict rests on the stored table text alone; the same verdict
follows for a reviewer who never saw the model output.

**New labels (applied by `finalize_gold.py` in `final_v1`):**

- category: `table` (the answer is read from a table)
- expected_answer: tiered accrual — 18 days (0–2 yrs), 22 days (3–5 yrs), 26 days (6+ yrs),
  bi-weekly accrual from first day
- expected_sources: block 317 (chunk `table-part-317-0`, table quote) + block 316
  (chunk `chunk-0000`, accrual-sentence quote); document 11, page 1
- answerability: page `answerable`, chunk `answerable`
- review: `second_pass_approved` with the re-review note

## Composition impact

Relabeling moves the set from 35/25/15/10/15 to **35 factoid / 26 table / 15 multi_passage
/ 10 cross_document / 14 unanswerable**. Consequences:

- table share 26% vs "~25%" — within the approximate band.
- unanswerable 14% vs the "at least 15%" floor — **missed by one item**. Two options:
  1. **Documented deviation** (taken here): label accuracy outranks composition. Keeping a
     wrong `unanswerable` label to satisfy the floor would corrupt refusal accuracy at P5
     (the question is answerable; refusing it would be scored as correct).
  2. Curate one additional genuinely-unanswerable question from the owner corpus and add
     it as `gold-final-v1-101`. Requires PG block/quote validation; doable, owner decision.

The deviation is recorded in the gold README and TASKS.md P5-T01 closure notes either way.

## Items reviewed and left unchanged

- **017** (caption block, `chunk_ids: null`, chunk `partially_answerable`): correct as-is;
  documented chunk-level gap in the draft README.
- **002 / 024 / 054 / 059** (answerable items the model abstained on in P4 run 2): labels
  are correct — the abstentions are model behavior (abstention gate uncalibrated, D-P5-01),
  not label errors. They are precisely the items P5-T03 calibration must handle.
- **056** (structural chip mismatches in run 2): labels correct; misses are the
  table-granularity class documented in `proof/P4/rerun-quote-fix/run2_analysis.md` (P5-T02).
- All other 95 items: draft second-pass review stands; no P4/P5 evidence contradicts a label.

## Human review requirement

P5-T01 acceptance requires "sampled labels receive independent human review". The sample
presented for owner review: **058** (the relabeled item — highest risk), **017** (caption
edge case), **062/065** (one hi + one mr item), **091** (unanswerable floor sample).