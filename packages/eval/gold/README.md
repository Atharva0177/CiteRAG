# Retrieval gold set — `draft_v1` / `final_v1`

## `final_v1` (P5-T01)

The final set is **derived, never hand-edited**: `finalize_gold.py` copies every `draft_v1`
item (IDs renumbered `gold-final-v1-NNN`, tag `final_v1`) and applies the label-accuracy
review corrections from [`proof/P5/label_review.md`](../../../proof/P5/label_review.md):
one relabel (`gold-draft-v1-058` `unanswerable` → `table`/answerable — the stored
tenure-tier PTO table, doc 11 block 317, states the annual accrual in days, which answers
the question; the draft's "single figure" reading was over-literal), one removal
(`gold-final-v1-050` — redundant with `052`: same Aetheris Q3 2026 revenue fact, weaker
figure-free quote anchor), and one addition (`gold-final-v1-101` — verified genuinely
unanswerable Northstar home-office-allowance near-miss; the INR 25,000 allowance exists
only in the Northwind handbook, doc 2, so answering from it would be a
company-attribution error).

Composition after review: 34 factoid / 26 table / 15 multi_passage / 10 cross_document /
**15 unanswerable** — the D-F11 ≥15% floor is **met** (15/100). The floor restoration is a
swap, not a pure addition, because 15/101 = 14.85% would still miss the floor and 101
items would exceed the 60–100 size bound. Frozen SHA-256 and the full record:
[`proof/P5/final_gold_set.md`](../../../proof/P5/final_gold_set.md). The hi/mr
document-language gap (draft README, Known gaps §1) carries over unchanged.

**2026-12-24 citation-source revision (rev 3, D-P5-06):** the row-22 corpus audit
(citation-precision gate FAIL, 88/94) classified every unmatched chip and missing gold
identity against stored PG block/chunk text; 14 items' `expected_sources` were revised via
`REVIEWED_EDITS` — ten twin expansions (parser double-ingested duplicate tables), three
new equivalent-representation/narrative sources (052 chart-353, 065/086 narrative blocks),
and the 002/059 compound-entry splits. No quote, answer, category, or answerability
changes; `025` intentionally stays table-strict (its narrative citation is a model miss).
Classification, evidence, and the owner-review addendum:
[`proof/P5/label_review.md`](../../../proof/P5/label_review.md) appendix. Categories and
composition are unchanged, so the D-F11 mix above still holds.

Validate with:

```bash
python packages/eval/gold/finalize_gold.py            # write final_v1.jsonl, print sha256
python packages/eval/gold/finalize_gold.py --check    # verify bytes match derivation
python packages/eval/gold/validate_draft.py --dataset packages/eval/gold/final_v1.jsonl --dataset-tag final_v1
```

Version tag: `draft_v1` (matches `draft_v1.jsonl` and item id prefix `gold-draft-v1-NNN`).
Item contract: [`schema.json`](schema.json). Validator: [`validate_draft.py`](validate_draft.py).
Proof of authoring: [`proof/P3/gold_set_draft.md`](../../../proof/P3/gold_set_draft.md).

## What this is

A **draft** retrieval gold set for CiteRAG (D-F11, TASKS.md P3-T06), authored strictly from
owner documents ingested into the local `citerag_gold` PostgreSQL database:

- **Corpus:** 13 owner PDFs (`E:\RAG\Test_RAG`), rendered → parsed (local Nemotron parse
  service) → chunked (packages/chunking, pinned tokenizer). 27 pages, 56 chunks, all stored
  with block-level provenance. **Zero hosted calls** were made; embedding/Qdrant indexing is
  deferred to P3-T07/P3-T08 pending quota confirmation, so `draft_v1` is validated against
  **block + chunk provenance only** — no embeddings exist for these documents yet.
- **Items:** 100 questions, 119 expected-source entries. Every labeled source resolves to stored
  rows (documents/pages/blocks/chunks) and every `quote` is a **verbatim substring of stored
  block text**, machine-checked by `validate_draft.py` (exit 0 required, never by hand).
- **Stable IDs:** `gold-draft-v1-001` … `gold-draft-v1-100`; never reused or renumbered across
  dataset versions. Items 001–060 were published first (commit `03603bb`); items 061–100 were
  added in the same PR before merge to close the D-F11 composition gaps (see proof file §4).

## Distribution (draft_v1)

| Category | Count | Share | D-F11 final target |
|---|---|---|---|
| factoid | 35 | 35% | ~35% |
| table | 25 | 25% | ~25% |
| multi_passage | 15 | 15% | ~15% |
| cross_document | 10 | 10% | ~10% |
| unanswerable | 15 | 15% | ≥15% |
| **Total** | **100** | 100% | 60–100 final |

| Language | Count | D-F11 final target |
|---|---|---|
| en | 88 | — |
| hi | 7 | ≥10 Hindi/Marathi total |
| mr | 5 | (same ≥10 bucket) |

Hindi/Marathi: **12 questions** (7 hi + 5 mr, ids 062/063/067/071/077/085/096 and
065/069/074/079/089). Caveat in [Known gaps](#known-gaps--what-remains-open): all 12 target
**English** sources, because the owner corpus contains no Hindi/Marathi documents.

Review: 58 `first_pass`, 42 `second_pass_approved` (ambiguous, multi-source, duplicated-table,
or distractor-boundary items; notes on each). Answerability labels — page level: 85 answerable,
1 partially_answerable (near-miss `gold-draft-v1-058`), 14 unanswerable; chunk level: 84
answerable, 1 partially_answerable (caption-block item `gold-draft-v1-017`, no text chunk covers
it — `chunk_ids` null), 15 unanswerable. The 15 unanswerable-category items are 053, 055–058 and
091–100.

Document coverage: all 13 documents appear in at least 4 items (scope counts 4–13 per document).

## Known gaps — what remains open (why this is still a draft, not a final-coverage claim)

The expansion to 100 items (061–100) closed the composition gaps that the original 60-item
draft documented: category shares now hit the D-F11 targets exactly (35/25/15/10/15), size sits
at the top of the 60–100 range, and 12 questions are in Hindi/Marathi. What remains open:

1. **Hindi/Marathi *documents* (strictest reading of D-F11).** D-F11 line 419 asks for "at
   least 10 questions on Hindi or Marathi **documents**". The 12 hi/mr questions added here are
   written in those languages but all target **English** sources, because the owner corpus
   contains no Hindi/Marathi documents. Under the schema reading (question language) the ≥10
   target is met; under the strictest document-language reading it is **not met and cannot be
   met from this corpus**. Fabricating hi/mr "owner documents" was rejected; closing this gap
   requires the owner to supply documents in those languages. Documented, not claimed.
2. **Block reuse under a small corpus.** Several blocks support multiple items (e.g. the doc-3
   filter table block 69 appears in 3 items; the doc-6 financial table block 148 in 3). Each
   question is distinct and asks for different rows/links, and every item's review notes state
   the overlap — but a 13-document corpus inevitably concentrates table-heavy coverage.
3. **Chunk-level gold is partial:** one source (`gold-draft-v1-017`, a Caption block) has no
   covering text chunk and carries `chunk_ids: null` with `chunk: partially_answerable`.
   Once P3-T07/T08 embedding+indexing lands, chunk-level recall can be re-validated end to end.
4. **Final coverage is unclaimed.** Per D-F11, composition gaps are documented in the draft
   rather than claimed as final. Whether `draft_v1` becomes the final set is an owner decision
   after P3-T07 retrieval metrics; P5 expansion remains unclaimed by this task.

## Quote conventions (stored-text fidelity)

Stored block text preserves parser line wraps, markup, and glyphs. Quotes must match stored
text **exactly**, so:

- Quotes never span a stored line break inside a paragraph (several draft quotes are
  single-line fragments by necessity; e.g. `gold-draft-v1-021`).
- Table quotes are verbatim substrings of stored LaTeX `\begin{tabular}` rows, including
  `\%` and `\$` escapes as stored.
- The rupee glyph parsed as `■` (U+25A0) is quoted as-is (`gold-draft-v1-032/033`).
- Bold markers (`**…**`) and curly quotes (U+2019) appear in quotes exactly as stored.

## Validator usage

```bash
python packages/eval/gold/validate_draft.py \
    [--dsn postgresql://postgres@127.0.0.1:55440/citerag_gold] \
    [--dataset packages/eval/gold/draft_v1.jsonl]
```

Enforces `schema.json` field-by-field **without a jsonschema dependency** (frozen toolchain),
plus: unique IDs, collection/document resolution, page existence, block existence on page,
chunk_id membership per document, and verbatim quote containment. Exit 0 = all valid.
Current result: `OK: 100 item(s) valid; provenance resolved (13 documents in scope)`.

## Dataset/config versioning

- Dataset version: `draft_v1` (const in schema; filename; ID prefix — three-way match).
- Config: none yet — retrieval config for eval runs arrives with P3-T07 (`run_retrieval.py`);
  this draft deliberately ships no config hash of its own.
- Any future revision is a **new** version (`draft_v2`, …) with new IDs; `draft_v1` items are
  immutable once the PR containing them is merged. Items 061–100 were appended before that
  merge (same PR #25, same version) because an unmerged draft branch is still revisable;
  items 001–060 were not modified at any point.