# P3-T06 proof — versioned draft retrieval gold set

Task: TASKS.md P3-T06 (D-F11). Deliverables: `packages/eval/gold/{schema.json,
draft_v1.jsonl, validate_draft.py, README.md}`. Dataset version `draft_v1`, 60 items,
70 expected-source entries, IDs `gold-draft-v1-001..060`.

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
   items — 18 items received second-pass approval.

## 2. Distribution (verified by script over the committed jsonl)

| Category | n | Share | D-F11 target | Gap |
|---|---|---|---|---|
| factoid | 34 | 56.7% | ~35% | over |
| table | 15 | 25.0% | ~25% | on target |
| multi_passage | 4 | 6.7% | ~15% | under |
| cross_document | 2 | 3.3% | ~10% | under |
| unanswerable | 5 | 8.3% | ≥15% | under |

Language: 60 en, 0 hi, 0 mr (corpus is English-only — documented gap, README §gaps).
Review: 42 first_pass / 18 second_pass_approved. All 13 documents covered (3–8 items each).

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
- **Run 2 (final):** `OK: 60 item(s) valid; provenance resolved (13 documents in scope)` — exit 0.

No answer was copied into the dataset without the review pass: every `expected_answer` was
written from the quoted stored text, and the 18 multi-source/ambiguous items carry
`second_pass_approved` with per-item notes.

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

## 5. Scope honesty

- This is a **draft**, not the final 60–100 set: composition gaps (hi/mr = 0, unanswerable <
  15%, multi/cross under target) are documented in README §gaps; P5 expansion remains
  **unclaimed**.
- `citerag_gold` documents sit at status `chunking` — honest state: parsed and chunked, **not**
  embedded or indexed. Embedding/Qdrant work (P3-T07/T08) requires owner confirmation of hosted
  call quota before any spend.
- The parse service used for ingestion was a user-approved local WSL vLLM server; the old
  P0-era vLLM server was not restarted.

## 6. Reproduce

```bash
# validator (requires citerag_gold DB on 127.0.0.1:55440)
python packages/eval/gold/validate_draft.py
# expected: OK: 60 item(s) valid; provenance resolved (13 documents in scope)
```