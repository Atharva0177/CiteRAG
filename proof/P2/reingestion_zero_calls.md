# P2-T06 — Reingestion zero embedding calls

Generated 2026-12-15T12:00:00+00:00 by `scripts/generate_embedding_cache_proof.py`.
Decisions: D-F09 (data model), D-P0-03 (dimension from response), D-P0-04 (measured limits).
Offline and deterministic: real `HostedCallGateway` controls from `config/models.yaml`,
a deterministic sender, fixed clocks. No network, zero hosted quota.

## Pipeline

- Migration `0004_embedding_cache.sql`: `chunks` (PRD §8 columns + additive audit fields),
  `chunk_blocks` (ordered many-to-many provenance), `embed_cache` (PK `(text_sha256, model)`).
- `apps/api/repositories/chunks.py`: idempotent upserts keyed `(document_id, chunk_id)`;
  cache puts refuse collisions instead of overwriting another vector.
- `apps/worker/tasks/embed.py`: normalized-text-hash + model cache identity, measured
  batches, dimension read from the first real response, auditable per-chunk failures.

## Two identical ingestions of 40 chunks

| Run | Chunks | Embedded | Cache hits | Failed | Hosted sends (cumulative) |
| --- | --- | --- | --- | --- | --- |
| 1 (first ingestion) | 40 | 40 | 0 | 0 | 2 |
| 2 (identical reingestion) | 40 | 40 | 40 | 0 | 2 |

- Batch shape on run 1: `[32, 8]` — the measured embed batch limit (32, D-P0-04).
- Run 2 spent **0 embedding API calls**: the persistent
  `embed_cache` (not the per-process gateway cache) absorbed all 40 chunks.
- No duplicates: 40 chunk rows, 40 distinct chunk_ids,
  40 cache entries after both runs.
- Dimension: all 40 chunk rows and all cache rows record vector_dim=8, read from
  the sender's responses; no dimension is configured or guessed (D-P0-03).
- Cache identity: `sha256(NFKC-collapsed embed_text)` AND model, per chunk row and cache PK.

## Ledger

`embedding_call_ledger.csv` carries all 2 ledger entries
(outcomes: passed, passed); the reingestion contributed none.

## Offline test run

```
....................s                                                    [100%]
20 passed, 1 skipped in 0.43s
```

## Verdict

PASS — all chunk/provenance/cache rows complete; dimension comes from the response;
identical reingestion spends zero embedding calls and produces no duplicates.
