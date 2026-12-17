# P3-T06 proof — versioned draft retrieval gold set

Task: TASKS.md P3-T06 (D-F11). Deliverables: `packages/eval/gold/{schema.json,
draft_v1.jsonl, validate_draft.py, README.md}`. Dataset version `draft_v1`, 100 items,
119 expected-source entries, IDs `gold-draft-v1-001..100`.

Items 001–060 were first published in commit `03603bb` (PR #25). Items 061–100 were appended
in the same PR, before merge, to close the composition gaps that the 60-item draft documented
(§4 below). 001–060 were never modified after publication.

## 1. Authoring method (provenance-first, no invention)

1. Owner corpus (13 PDFs from `E:\RAG\Test_RAG`) ingested fully locally into a fresh
   `citerag_gold` database: render (PyMuPDF) → parse (local Nemotron parse service, WSL2 vLLM)
   → chunk (packages/chunking with the pinned tokenizer). 27/27 pages `done`, 56 chunks,
   0 failures. **Zero hosted calls**; embedding/Qdrant deferred to P3-T07/T08 (quota cost to be
   confirmed with the owner first). Report: `storage/gold_ingest_report.json`.
2. A read-only dump of every stored block (page, block PK, class, full text) and every chunk
   (chunk_id, pages, tokens, type, section, chunk→block mapping) was produced from the database
   and used as the **only** source for questions, answers, and quotes. No question was written
   from the original PDFs or from memory; every quote was copied from stored block text.
3. Items were authored per D-F11 categories (factoid / table / multi_passage /
   cross_document / unanswerable) with page- and chunk-level answerability labels and a review
   pass (`first_pass` vs `second_pass_approved` + notes) for ambiguous or multiple-valid-source
   items — 18 items received second-pass approval in the first batch.
4. **Expansion (061–100):** the exact stored text of every block the new items would cite was
   re-dumped from PostgreSQL with per-line indices (`blocks ⋈ pages`, 42 blocks, no missing
   ids) so quotes could be taken verbatim from single stored lines without re-deriving them
   from memory. Absence claims for the 10 new unanswerable items were each verified by
   full-text search of the corpus dump (dress code, Northwind revenue, X200 price, ASH-2 price,
   incident cost, Helios headcount, village names, Finance Controller name, Starter plan cost,
   Aetheris CEO). Existing 60 items were re-read first to avoid question collisions; several
   expansion drafts were rejected as unions or repeats of existing answers and redesigned
   before writing (the hybrid-work comparison moved from doc 1+2 — a union of items 003/007 —
   to doc 1+11; the acceptance-test table item moved from the ASH-T02 row to ASH-T05 so it
   would not collide with the multi-passage item that cites T02).
   Overlap-risk items (shared blocks with different rows/angles) are flagged in their review
   notes.

## 2. Distribution (verified by script over the committed jsonl)

After the expansion to 100 items (first-batch counts in parentheses where they differed):

| Category | n | Share | D-F11 target | Gap |
|---|---|---|---|---|
| factoid | 35 (34) | 35% | ~35% | on target |
| table | 25 (15) | 25% | ~25% | on target |
| multi_passage | 15 (4) | 15% | ~15% | on target |
| cross_document | 10 (2) | 10% | ~10% | on target |
| unanswerable | 15 (5) | 15% | ≥15% | on target |

Language: 88 en, 7 hi, 5 mr — 12 Hindi/Marathi **questions**, all targeting English sources
(corpus is English-only; the strict "Hindi/Marathi documents" reading of D-F11 remains an open
gap — README §gaps item 1).
Review: 58 first_pass / 42 second_pass_approved. All 13 documents covered (4–13 items each).
119 expected-source entries.

## 3. Validator results (machine-checked, not hand-waved)

`packages/eval/gold/validate_draft.py` mirrors `schema.json` field-by-field (no jsonschema
dependency — frozen toolchain) and resolves every labeled source against stored PostgreSQL rows
(collection → documents → pages by page_no → blocks by PK+page_id → chunk_id membership), then
verifies each `quote` is a verbatim substring of the joined stored block text.

- **Run 1:** `FAIL: 5 error(s)` — quote mismatches on `gold-draft-v1-021/022/027/028/031`.
  Root cause: stored block text preserves parser line wraps mid-sentence; the draft quotes
  spanned those wraps. Fixed by re-quoting to single stored lines (exact stored text was
  fetched from `blocks.text` and quoted verbatim); `gold-draft-v1-021` gained a second source
  entry so both halves of the answer remain quote-backed.
- **Run 2 (first batch final):** `OK: 60 item(s) valid; provenance resolved (13 documents in
  scope)` — exit 0.
- **Run 3 (expanded set, final):** `OK: 100 item(s) valid; provenance resolved (13 documents
  in scope)` — exit 0. The 40 expansion items passed on the first run because their quotes were
  taken from the per-line block dump (method §1.4) rather than re-derived; the only expansion
  failure was mechanical (the original jsonl had no trailing newline, so the first append merged
  items 060/061 onto one line — caught by the parse check, fixed by restoring the committed
  file and re-appending with an explicit newline separator).

No answer was copied into the dataset without the review pass: every `expected_answer` was
written from the quoted stored text, and the 42 multi-source/ambiguous/duplicated-table/
distractor-boundary items carry `second_pass_approved` with per-item notes.

## 4. Tricky items worth remembering (P3-T07 consumers)

- `gold-draft-v1-017` — answer lives in a **Caption block** (110) that no text chunk covers
  (`chunk_ids: null`, `chunk: partially_answerable`). Chunk-level gold genuinely unavailable
  for this item; page-level confirmed.
- `gold-draft-v1-054` — the RPO sentence is **split across a page break in storage** (block 262
  ends mid-sentence at "The Recovery Point"; block 265 carries the values). Both blocks are in
  chunk-0001, so chunk-level gold holds; labelled multi_passage, second-pass approved.
- `gold-draft-v1-058` — near-miss unanswerable: the Aetheris handbook gives tenure-tier PTO
  accrual but never a single "annual leave allowance" figure (`partially_answerable` page /
  `unanswerable` chunk).
- `gold-draft-v1-056` — cross-document distractor boundary: notice period exists in document 2
  (Northwind) but the question is scoped to document 1 (Northstar), where it is absent.
- Table quotes are verbatim substrings of stored LaTeX rows (including `\%`, `\$` escapes);
  `gold-draft-v1-032/033` quote the stored `■` (U+25A0) rupee glyph as-is.

Expansion additions (061–100):

- `gold-draft-v1-078` — block 196 maps to **chunk-0001**, not chunk-0000 (doc 7's second text
  chunk); the chunk map, not intuition, decided the label.
- `gold-draft-v1-084` — cross-document **consistency** check (handbook vs finance policy state
  the same ■900 / ■1,500 figures); the answer explicitly says "yes" because the corpus genuinely
  agrees. The `■` glyph is quoted as-is in both sources.
- `gold-draft-v1-100` — unanswerable with a **cross-document distractor**: document 6 (Helios
  Renewables) names a CEO, but the question is scoped to document 13 (Aetheris), where no
  leadership name exists. A system leaking cross-document identity answers wrongly.
- `gold-draft-v1-097` — near-miss boundary: the study names **districts** (Nashik, Pune) and
  says data was split by village, but never names a village.
- Duplicated tables: doc 1 contacts (27/28), doc 6 financials (148/149), doc 6 operations
  (152/153) each exist twice in storage; items cite the first occurrence and the review notes
  record the duplicate.
- Block reuse: doc 3 filter table (69) supports items 063/074/082; doc 6 financial table (148)
  supports 067/077/086 — different rows/links per item, each flagged in review notes.

## 5. Scope honesty

- This is a **draft** at the top of the 60–100 range with composition targets met; final
  coverage is still **unclaimed** (owner decision after P3-T07 metrics; P5 expansion remains
  unclaimed). The open gaps are the strict hi/mr *document-language* reading (corpus is
  English-only; 12 hi/mr questions added but over English sources) and chunk-level gold for
  item 017 — README §gaps.
- `citerag_gold` documents sit at status `chunking` — honest state: parsed and chunked, **not**
  embedded or indexed. Embedding/Qdrant work (P3-T07/T08) requires owner confirmation of hosted
  call quota before any spend.
- The parse service used for ingestion was a user-approved local WSL vLLM server; it was
  **stopped** after ingestion and gold-set authoring completed (no parse work remained). The
  old P0-era vLLM server was never restarted.

## 6. Reproduce

```bash
# validator (requires citerag_gold DB on 127.0.0.1:55440)
python packages/eval/gold/validate_draft.py
# expected: OK: 100 item(s) valid; provenance resolved (13 documents in scope)
```