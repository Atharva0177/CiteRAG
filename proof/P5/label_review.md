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

---

## Appendix — 2026-12-24 citation-source revision (row-22 audit, D-P5-06)

**Trigger:** the confirmation live run (eval_runs row 22) failed the §4 citation-precision
gate (0.9362 = 88/94 vs ≥0.95). Every unmatched citation chip and every missing gold
identity was classified against the stored PG corpus before any label was touched
(evidence: `storage/gold_audit_out.txt`, `storage/block_full_dump.txt`,
`storage/mismatch_dump.txt` — audit artifacts of the row-22 corpus).

**Method (same non-circularity rule as the main review):** run evidence prompted the
re-examination; every verdict rests on stored block/chunk text. All 34 chunk-text-based
"quote failures" found in the audit are representation artifacts — `blocks.text` stores
LaTeX (`\begin{tabular}`, `\%`, `\$`), `chunks.text` stores the Markdown render, and gold
quotes are validated against **block** text per `validate_draft.py`. **Zero quote changes
were needed**; only source entries (block/chunk coverage) changed.

### Root causes

1. **Parser double-ingestion (8 duplicate chunk groups).** Identical tables/chunks stored
   twice: doc1 27↔28, doc3 64↔65, doc5 116↔117, doc6 148↔149, doc6 152↔153, doc7
   183↔184, doc8 211↔212, doc9 242↔243. 10 gold sources cite first occurrences; a model
   citation of the duplicate is the *same fact* and must match.
2. **Narrative sources carrying asked facts (065, 086).** 065: the timeline table row has
   no date; the answer summary uses "12 October 2026", carried by narrative block 119.
   086: unlike table-pinned 052, the question does not pin a table — narrative block 351
   states the asked figure verbatim.
3. **Chart/table representation duality (052).** doc13 stores the income-statement row
   twice: LaTeX table (block 354, `table-part-354-0`) and a Markdown-rendered chart chunk
   (block 353, `chart-353`) with the identical `Total Revenue` row.
4. **Compound gold entries conflating two facts (002, 059).** One source entry covered
   blocks [12,13] (leave-table fact + carry-forward narrative) under a single narrative
   quote, so a citation of either fact alone could never match. (Same pattern in the
   059/002 P4 refusal misattribution findings.)
5. **Model miss, not label error (025).** The question pins "According to the leave
   entitlement table"; the model cited narrative doc2/chunk-0000 (block 37) instead of
   the gold table. **Gold intentionally unchanged** — the precision miss is accepted as
   measured model behavior.

### Revisions applied (via `finalize_gold.py` REVIEWED_EDITS; quotes unchanged)

| Class | Items | Change |
|---|---|---|
| Twin expansion | 010, 029, 032, 033, 036, 062, 067, 068, 077 (src1), 086 (src0) | duplicate block + chunk added to the existing source entry |
| New equivalent-representation source | 052 | + doc13 block 353 / `chart-353` (Markdown Total Revenue row) |
| New narrative source | 065 | + doc5 block 119 / `chunk-0000` (incident-date sentence) |
| New narrative source | 086 | + doc13 block 351 / `chunk-0000` ($142.8M / +14.2% sentence) |
| Compound split | 002, 059 (doc1 side) | one entry per fact: block 12 table row + block 13 narrative |

Intentionally unchanged: **025** (strict table anchor; model miss), **075/030** (gold
correct — model cited a valid subset on table-pinned questions), all quotes.

Every added/changed quote was containment-checked verbatim against the stored block text
(16/16 real checks pass), and the regenerated set passes
`validate_draft.py --dataset final_v1.jsonl --dataset-tag final_v1` (PG provenance) and
the extended `tests/test_finalize_gold.py` (54 tests, RED-first).

**Expected effect on row-22-style precision:** 5 of the 6 unmatched chips (010, 033, 052,
065, 086) become gold matches; 025 remains a genuine miss → ~93/94 = 0.9894 (PASS ≥0.95)
if the row-22 corpus were re-scored. The authoritative number comes from the bundled live
re-evaluation (D-P5-02/D-P5-05 trigger), not from this offline projection.

**Owner review requirement (addendum):** the revised items enter the human sample —
**052** (chart equivalence), **065/086** (narrative additions), **002/059** (splits), and
one representative twin expansion (**062**, hi). The twin expansions are mechanical
(exact-duplicate verification); 025's strictness decision is flagged for sign-off.

### Owner review sign-off (2026-12-27 — delegated to Claude Code)

Per owner instruction ("verify it yourself"), the addendum sample was verified by
Claude Code against stored PG block text and the original PDFs in `Test_RAG/`
(PyMuPDF token checks; evidence table in `proof/P5/gold_sample_review.md`):

- **052** (chart equivalence) — covered by the 050-removal check: blocks 353/354
  carry the identical Total Revenue row with explicit period headers. **Approved.**
- **062** (twin expansion, hi) — both twin tables (blocks 27/28) carry the
  expense-reimbursement row verbatim; PDF p2 confirmed. **Approved.**
- **065** (narrative addition) — block 119 incident-date sentence present; 09:31
  SEV-2 declaration unique in doc 5. **Approved.**
- **002 / 059** (compound splits) — every cited quote verbatim; all expected-answer
  facts anchored by the cited blocks. 059 note: expected answer names doc
  identifiers HR-POL-001 (block 4) and v4.2 (block 32) that live outside the cited
  sources — incidental, facts anchored. **Approved.**
- **086** (narrative addition + twin) — doc6 blocks 148/149 twin table verbatim
  ("Revenue from operations & 4,820 & 3,950 & +22.0\%", INR-crore header, FY2025
  column, Helios Renewables Ltd.); Aetheris side verified under 050/052. **Approved.**
- **025** (strictness) — facts verified: table row verbatim, narrative block 37
  agrees with the table, no competing leave figures in doc 2. Strictness
  **supported by the facts**; the formal strictness sign-off remains an owner
  decision carried in the P5-T06 human-audit worksheet.

**Provenance caveat:** this is owner-delegated verification by Claude Code, not the
"independent human review" TASKS.md P5-T01 describes. The owner was informed and
may replace it with a human spot-check of `proof/P5/gold_sample_review.md`.