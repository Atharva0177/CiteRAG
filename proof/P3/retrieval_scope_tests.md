# P3-T02 Proof — Scoped dense and lexical top-40 retrieval

**Task:** [TASKS.md §P3-T02](../../TASKS.md) — dense and lexical each return at most 40
eligible candidates with stable ranks and complete provenance; query embedding flows only
through the gateway.
**Decisions:** D-F06 (top 40 + 40, `simple` FTS, identical scope), D-P0-03 (frozen 4096-dim,
Qdrant), D-P0-04 (query-input flags `input_type: query`, `truncate: NONE`).
**Hosted calls:** zero. Every embedding in these tests is served by an in-memory fake
gateway or the local PostgreSQL fixture; the offline suite runs with sockets blocked by
`tests/conftest.py`.

## What was built

| File | Role |
|------|------|
| `apps/api/services/retrieval/__init__.py` | Shared contracts: `DENSE_TOP_K = LEXICAL_TOP_K = 40`, `RetrievalError`, `RetrievalCandidate`, `RetrievalResult` |
| `apps/api/services/retrieval/dense.py` | Query embed via gateway with frozen `config/models.yaml` `embed.request` flags; scoped Qdrant top-40; deterministic sort `(-score, chunk_id)` |
| `apps/api/services/retrieval/lexical.py` | PostgreSQL `simple` full-text top-40 (`plainto_tsquery('simple', …)`, tsvector trigger from migration 0005); identical collection/doc restrictions + `d.status = 'indexed'`; deterministic sort `(-rank, document_id, chunk_id)` |
| `apps/api/services/retrieval/service.py` | Orchestration: eligibility from `documents.status = 'indexed'`, `doc_ids` intersected with eligible **before** either retriever runs; empty scope spends zero gateway calls (query never embedded); trace fields |
| `apps/api/repositories/vector_store.py` | Additive: public `scope_filter(collection_id, doc_ids=None)` and `QdrantStore.search_scoped(...)`; P2-T07 doc-scoped API untouched |

Score separation: dense candidates carry `dense_rank`/`dense_score` only; lexical candidates
carry `lexical_rank`/`lexical_score` only — incomparable raw scores are never mixed (RRF
fusion is P3-T03).

## Scope-safety argument (structural, not opportunistic)

1. **Eligibility** — only documents with `status = 'indexed'` are eligible; `failed`,
   in-progress, and queued documents never surface, and deletion removes rows by cascade
   (migration 0001 FK). The lexical SQL itself enforces `d.status = 'indexed'`, so even a
   caller that skips the service-level intersection cannot see failed documents.
2. **Collection isolation** — every dense query carries a mandatory
   `{"key": "collection_id", "match": {...}}` clause; `scope_filter` cannot be built
   without it. Every lexical query filters `d.collection_id = %s` through a JOIN.
3. **doc_ids subsets** — the requested subset is intersected with the eligible set before
   retrieval; dense passes it as a mandatory `must` doc-id `match any` clause,
   lexical as `document_id = ANY(%s::bigint[])`.
4. **Empty scope** — zero gateway calls, zero store calls, empty result lists.

## Test matrix — `tests/test_retrieval_scope.py` (22 tests)

| Test | Covers |
|------|--------|
| `test_embed_query_sends_measured_query_input_flags` | Gateway body carries measured flags (`input_type: query`, `modality`, `encoding_format`, `truncate: NONE`); input is the standalone query |
| `test_embed_query_empty_question_raises_without_a_gateway_call` | Empty query → `ValueError`, zero gateway calls |
| `test_embed_query_gateway_failure_raises_retrieval_error` | Transport failure → `RetrievalError` |
| `test_embed_query_malformed_response_raises` (parametrized ×5) | Wrong model, missing data, bad index, empty embedding, non-list |
| `test_dense_multilingual_query_embedded_verbatim` | Devanagari query passed through verbatim |
| `test_dense_candidates_sort_by_score_with_deterministic_tie_break` | Ties (0.90/0.90/0.50) broken by `chunk_id`; ranks 1..n |
| `test_dense_candidates_carry_full_provenance` | Page/section/type/lang metadata passthrough |
| `test_dense_candidates_cap_at_top40_and_pass_scope_to_store` | 50 hits capped at 40; `doc_ids`/`limit` reach the store call |
| `test_scope_filter_requires_collection_and_supports_doc_subset` | Collection clause mandatory; doc subset adds a `must` doc-id `match any` clause |
| `test_lexical_candidates_sort_cap_and_carry_provenance` | 45 all-tie hits capped at 40; deterministic `(document_id, chunk_id)` order |
| `test_lexical_candidates_pass_scope_and_limit_to_repo` | Collection/doc/limit passthrough |
| `test_lexical_empty_query_makes_zero_repo_calls` | Blank query → `[]`, zero repo calls |
| `test_retrieve_restricts_to_indexed_documents_of_the_collection` | `doc_ids [2,3,4]` ∩ indexed `[1,3]` → effective `[3]` for both retrievers; exactly one embed call |
| `test_retrieve_empty_eligible_scope_spends_zero_hosted_calls` | No eligible docs → empty result, no embed, no store/lexical calls, trace `gateway_calls: 0` |
| `test_retrieve_empty_query_raises` | Blank query → `RetrievalError` |
| `test_retrieve_never_mixes_dense_and_lexical_scores` | Dense candidates have `lexical_* = None` and vice versa |
| `test_retrieve_trace_records_scope_and_model` | collection_id, effective doc_ids, embed model, gateway_calls, top-k values |
| `test_pg_lexical_collection_scope_ties_multilingual_and_cascade` (PG-gated) | Real PostgreSQL lifecycle: cross-collection isolation; `doc_ids` subset; Devanagari `मैट्रिक्स` matched under `simple`; failed document excluded; blank query → `[]`; tie order stable across runs; `DELETE` cascades chunks away; `list_indexed_document_ids` returns exactly the indexed docs |

## Results

Offline (sockets blocked, fakes only):

```
$ CITTERAG_PG_DSN unset
$ python -m pytest tests/test_retrieval_scope.py -q
21 passed, 1 skipped in 0.17s        (the 1 skip is the PG-gated test)
```

Full offline suite + repo check:

```
$ python -m pytest tests/ -q
598 passed, 8 skipped, 1 warning
$ python scripts/check.py
(ruff + mypy + contract checks — clean)
```

PG-gated (local PostgreSQL 18 on port 55440, database `citerag_p2_test`):

```
$ CITTERAG_PG_DSN=postgresql://postgres@127.0.0.1:55440/citerag_p2_test \
    python -m pytest tests/test_retrieval_scope.py -q
22 passed in 1.21s
```

Concrete candidate lists (ties, provenance, trace) generated by running the real modules
with the offline fakes: [`candidate_examples.json`](candidate_examples.json).

## Bugs found and fixed

1. **Failed-document leak (caught by the PG-gated test):** the lexical SQL joined
   `documents` but did not filter `status`, so a `failed` document's chunk matched a
   collection-scoped query. Fixed by adding `AND d.status = 'indexed'` to the base SQL —
   eligibility is now enforced in the store, not only in the service.
2. **Connection leak:** `PsycopgLexicalRepository.search_scoped` and
   `PsycopgDocumentScopeRepository.list_indexed_document_ids` opened connections without
   closing them, leaving `idle in transaction` sessions that blocked `migrate.down` DDL.
   Fixed with `try/finally: conn.close()` in both.
3. **Scoped dense filter rejected by live Qdrant (caught by the P3-T08 live run):** the
   `doc_ids` subset was passed as `should` + `min_should_match: 1`. `min_should_match` is
   the Elasticsearch field name — Qdrant 1.20 rejects it (`unknown field min_should_match`),
   and Qdrant's own `min_should` expects a struct, not an integer. Any scoped dense search
   (non-`None` `doc_ids`) therefore returned HTTP 400 against a real server; the offline
   fake store and the single-document P2-T08 live proof (which used `search`, not
   `search_scoped`) never exercised this path. Fixed by making the doc-id restriction a
   `must` doc-id `match any` clause — verified to scope correctly against live Qdrant 1.20
   (a `[2,5,9]` subset returned only docs 2/5/9; collection-only spans the collection).