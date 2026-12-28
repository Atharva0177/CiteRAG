# P5-T01 label-accuracy review

Date: 2026-12-22. Scope: the label-accuracy step of TASKS.md P5-T01 ("Review ambiguity,
alternate valid sources, answerability, and label accuracy"). One label was re-examined and
corrected, one item was removed as redundant, and one item was added to restore the
unanswerable floor (owner decision); all other draft labels stand as second-pass-approved.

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

## Composition impact and floor restoration (owner decision, 2026-12-22)

The relabel moved the set from 35/25/15/10/15 to 35 factoid / 26 table / 15 multi_passage
/ 10 cross_document / 14 unanswerable — table share (26% vs "~25%") within the approximate
band, but unanswerable 14% **missed** the "at least 15%" floor by one item. Two options
were recorded: (1) documented deviation (label accuracy outranks composition — keeping a
wrong `unanswerable` label would corrupt refusal accuracy at P5), or (2) curate one
additional genuinely-unanswerable question as `gold-final-v1-101`. **The owner chose
option 2.**

Option 2 cannot be a pure addition: 15/101 = 14.85% would still miss the floor, and 101
items would exceed the D-F11 60–100 size bound. The only way to reach the floor within
the bound is a **swap** — one redundant answerable item out, one verified unanswerable
item in → 15/100 = 15.0%.

### gold-draft-v1-050 — removed (redundant with 052)

**Question:** "What was Aetheris Systems' total consolidated revenue in Q3 2026 and how
did it change year over year?" (factoid, doc 13, narrative block 351)

052 asks the same fact — "According to the Q3 2026 income statement table, what is the
total revenue line and its year-over-year change?" — with the identical expected answer
($142.8M, +14.2% from $125.0M). The difference is anchoring quality: 052's quote is the
complete verbatim table row from block 354 (`Total Revenue & \$125.0 & \$136.4 & \$142.8 &
+14.2\%`), while 050's quote is a figure-free prefix fragment ("generating total
consolidated revenue of" — the figure sits between bold markers, as 050's own review note
concedes). The weaker duplicate is removed; the stronger-anchored item stays. 050 was not
in the reviewed-unchanged set, the owner sample, or the hi/mr items, and no P4/P5 evidence
contradicts the removal.

### gold-final-v1-101 — added (genuinely unanswerable, verified against stored text)

**Question:** "What home office equipment allowance does Northstar Analytics provide for
employees who work remotely?" (unanswerable, en, `document_scope: [1, 2]`)

Stored-document verification (2026-12-22, PG `citerag_gold`):

- **Doc 1** (Northstar employee handbook, 2 pages, 30 stored blocks): remote work covered
  at block 10 (up to three days per week with manager approval; company-managed device for
  restricted data), travel reimbursement at block 17, benefits listed only as a contact
  topic (blocks 27/28). **No home-office equipment allowance or stipend appears anywhere**
  (searched `home office`, `stipend`, `allowance`, `equipment`, `laptop` — no hits beyond
  the above).
- **Doc 2** (Northwind Technologies handbook): block 49 grants a one-time home-office
  setup allowance of INR 25,000 plus INR 1,200 monthly internet reimbursement — **a
  different company**. Answering this Northstar question from doc 2 would be a
  company-attribution error, the same failure mode behind the P4 live-smoke run-1 refusal
  (conflicting leave tables without company attribution). The adversarial cross-document
  trap is what makes the item valuable.

Verdict: `unanswerable` (page and chunk), `expected_answer: null`, `expected_sources: []`,
`review: first_pass` — it enters the owner review sample below. Non-circularity: the
verdict rests on stored block text alone; no model output was consulted.

Final composition after the swap: **34 factoid / 26 table / 15 multi_passage /
10 cross_document / 15 unanswerable** — all D-F11 targets met or within the approximate
band; the unanswerable floor is **met** (15/100 = 15.0%). Languages unchanged (en 88,
hi 7, mr 5 → 12 hi/mr; both swap items are English).

## Items reviewed and left unchanged

- **017** (caption block, `chunk_ids: null`, chunk `partially_answerable`): correct as-is;
  documented chunk-level gap in the draft README.
- **002 / 024 / 054 / 059** (answerable items the model abstained on in P4 run 2): labels
  are correct — the abstentions are model behavior (abstention gate uncalibrated, D-P5-01),
  not label errors. They are precisely the items P5-T03 calibration must handle.
- **056** (structural chip mismatches in run 2): labels correct; misses are the
  table-granularity class documented in `proof/P4/rerun-quote-fix/run2_analysis.md` (P5-T02).
- All other draft items: draft second-pass review stands; no P4/P5 evidence contradicts a label.

## Human review requirement

P5-T01 acceptance requires "sampled labels receive independent human review". The sample
presented for owner review: **058** (the relabeled item — highest risk), **017** (caption
edge case), **062/065** (one hi + one mr item), **091** (unanswerable floor sample),
**101** (the newly added unanswerable item — review the near-miss verdict), plus sign-off
on the **050 removal** (redundancy with 052).