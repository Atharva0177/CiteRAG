# P1-T08 — Parse Mode Comparison and Selection

**Date:** 2026-12-15
**Corpus:** 10 fixture pages (tests/fixtures/parse/) — digital, scanned, table, chart_bar, chart_line, columns_2, columns_3, headers_footers, mixed_dense, multilingual_en_hi
**Server:** vLLM nemotron-parse (0.631B, bf16), `--max-num-seqs 4`, `--gpu-memory-utilization 0.85`, RTX 5070 12 GB (WSL2)
**Harness:** `packages/eval/benchmark_parse.py`, log `/tmp/benchmark_p1_t08.log`

## Concurrency results (single-pass, 3 reps × 10 pages per level)

| Conc | Reqs | OK | Fail | Wall (s) | Mean (ms) | Med (ms) | P95 (ms) | Thru (p/min) | VRAM avg (MiB) | VRAM peak (MiB) |
|------|------|----|------|----------|-----------|----------|----------|--------------|----------------|-----------------|
| 1 | 30 | 30 | 0 | 16.8 | 554 | 559 | 717 | 107.4 | 10768 | 10768 |
| 2 | 30 | 30 | 0 | 12.9 | 850 | 877 | 987 | 139.2 | 10768 | 10768 |
| 4 | 30 | 30 | 0 | 12.2 | 1504 | 1556 | 2232 | 147.8 | 11331 | 11418 |
| 8 | 30 | 30 | 0 | 10.7 | 2287 | 2202 | 3400 | 168.1 | 11418 | 11418 |

Raw data: `proof/P1/benchmark_results.csv` (120 rows, zero failures).

## Double-pass vs single-pass (serial, per page)

| Page | Single (ms) | Double (ms) | Double blocks | P1-T07 reviewed blocks | Match |
|------|-------------|-------------|---------------|------------------------|-------|
| chart_bar | 534 | 432 | 5 | 5 | ✓ |
| chart_line | 274 | 436 | 5 | 5 | ✓ |
| columns_2 | 602 | 275 | 7 | 7 | ✓ |
| columns_3 | 535 | 217 | 4 | 4 | ✓ |
| digital | 572 | 238 | 5 | 5 | ✓ |
| headers_footers | 559 | 218 | 5 | 5 | ✓ |
| mixed_dense | 649 | 505 | 8 | 8 | ✓ |
| multilingual_en_hi | 557 | 284 | 5 | 5 | ✓ |
| scanned | 512 | 216 | 4 | 4 | ✓ |
| table | 556 | 540 | 2 | 2 | ✓ |

Double-pass block counts match the P1-T07 manually reviewed inventory on all 10 pages (49 blocks total). No duplicate table hypotheses observed: mixed_dense produced exactly 1 Table block, no overlaps.

## Analysis

**Concurrency scaling.** Throughput: 107.4 → 139.2 → 147.8 → 168.1 p/min at conc 1/2/4/8. Gains diminish: +30% (1→2), +6% (2→4), +14% (4→8). Latency degrades: 554 → 850 → 1504 → 2287 ms mean. The server's `--max-num-seqs 4` caps real parallelism at 4; concurrency 8 only deepens the queue (p95 3400 ms) without extra compute parallelism.

**VRAM.** Baseline 10768 MiB (weights + KV cache at 0.85 utilization of 12227 MiB). Peak rises to 11418 MiB at conc 4 and stays there at conc 8 (+650 MiB from concurrent activations/queue). Headroom at peak: ~809 MiB (6.6%). No OOM at any level.

**Parse mode.** Double-pass (fullpage + crop + merge, `merge_policy=alternatives`) produced identical block counts to the manually reviewed P1-T07 inventory on all 10 pages. Latency comparable to single-pass on this corpus (double is not consistently slower; crop stage overlaps with generation). Double-pass is the P0-T03 baseline and the PRD default.

**Guarded merge.** Not needed on this evidence: zero duplicate table hypotheses across 10 pages. Single-pass fast-fallback criteria recorded: activate single-pass if (a) double-pass latency exceeds 2× single-pass on the production corpus, or (b) VRAM peak exceeds 11.5 GB during concurrent ingestion, or (c) duplicate table pollution appears in chunked output (activates `guarded` instead).

## Limitations

- Fixtures are small synthetic pages (1.4–1.7 KB PDFs, short generations). Absolute latencies are NOT representative of real documents; relative concurrency scaling and VRAM behavior remain valid evidence.
- Double-pass comparison ran serially, not under concurrent load.
- VRAM sampled via nvidia-smi at request-completion granularity, not per-token.
- Single corpus, single server config (`--max-num-seqs 4`). Changing server flags requires re-benchmark.

## Selection (D-P1-02)

- **Production concurrency: 4.** Matches server `--max-num-seqs 4`; captures 147.8 p/min (89% of conc-8 throughput) at 1504 ms mean latency vs 2287 ms; VRAM peak 11418 MiB identical to conc 8. Concurrency 8 adds queueing, not parallelism.
- **Parse mode: double-pass** (`merge_policy=alternatives`). Quality matches reviewed inventory 10/10; latency comparable on this corpus; PRD baseline retained.
- **Guarded merge: deferred.** No duplicate pollution observed; activation criteria recorded above.
- Pinned in `config/parser.yaml` → `production.concurrency: 4`, `production.parse_mode: double`.

**Reversal trigger:** runtime/GPU/model/server-flag changes require a new benchmark before replacing these values (per D-P1-02 fallback).