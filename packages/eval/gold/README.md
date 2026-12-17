# Retrieval gold set — `draft_v1`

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
- **Items:** 60 questions, 70 expected-source entries. Every labeled source resolves to stored
  rows (documents/pages/blocks/chunks) and every `quote` is a **verbatim substring of stored
  block text**, machine-checked by `validate_draft.py` (exit 0 required, never by hand).
- **Stable IDs:** `gold-draft-v1-001` … `gold-draft-v1-060`; never reused or renumbered across
  dataset versions.

## Distribution (draft_v1)

| Category | Count | Share | D-F11 final target |
|---|---|---|---|
| factoid | 34 | 56.7% | ~35% |
| table | 15 | 25.0% | ~25% |
| multi_passage | 4 | 6.7% | ~15% |
| cross_document | 2 | 3.3% | ~10% |
| unanswerable | 5 | 8.3% | ≥15% |
| **Total** | **60** | 100% | 60–100 final |

| Language | Count | D-F11 final target |
|---|---|---|
| en | 60 | — |
| hi | 0 | ≥10 Hindi/Marathi total |
| mr | 0 | (same ≥10 bucket) |

Review: 42 `first_pass`, 18 `second_pass_approved` (ambiguous or multiple-valid-source items;
notes on each). Answerability labels: 54 answerable/answerable, 1 answerable/partially_answerable
(caption-block item `gold-draft-v1-017`, no text chunk covers it — `chunk_ids` null),
4 unanswerable/unanswerable, 1 partially_answerable/unanswerable (near-miss `gold-draft-v1-058`).

Document coverage: all 13 documents appear in at least 3 items (scope counts 3–8 per document).

## Known composition gaps vs D-F11 (why this is NOT the final set)

1. **No Hindi/Marathi questions (0 vs ≥10).** The owner corpus is entirely English. Adding
   hi/mr items requires either translated questions (with provenance still resolving to the
   English sources) or additional owner documents in those languages. Unclaimed here.
2. **factoid over-represented** (56.7% vs ~35% target); **multi_passage** (6.7% vs ~15%),
   **cross_document** (3.3% vs ~10%) and **unanswerable** (8.3% vs ≥15%) under-represented.
   The 13-document corpus limits how many genuine multi-passage and cross-document questions
   exist without contrivance.
3. **Size 60** sits at the bottom of the 60–100 final range; P5 expansion (per D-F11) is
   **unclaimed** by this draft — this task delivers the draft + validator + contract only.
4. **Chunk-level gold is partial:** one source (`gold-draft-v1-017`, a Caption block) has no
   covering text chunk and carries `chunk_ids: null` with `chunk: partially_answerable`.
   Once P3-T07/T08 embedding+indexing lands, chunk-level recall can be re-validated end to end.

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
Current result: `OK: 60 item(s) valid; provenance resolved (13 documents in scope)`.

## Dataset/config versioning

- Dataset version: `draft_v1` (const in schema; filename; ID prefix — three-way match).
- Config: none yet — retrieval config for eval runs arrives with P3-T07 (`run_retrieval.py`);
  this draft deliberately ships no config hash of its own.
- Any future revision is a **new** version (`draft_v2`, …) with new IDs; `draft_v1` items are
  immutable once published.