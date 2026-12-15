# P1-T08 — Parse Concurrency and VRAM Benchmark

**Date:** 2026-12-15 11:03 UTC
**Host:** Desktop-5070 / Linux 6.6.87.2-microsoft-standard-WSL2
**Python:** 3.12.3
**GPU:** RTX 5070 12 GB (nvidia-smi sampling)

## Concurrency results (single-pass full-page requests)

| Conc | Reqs | OK | Fail | Wall (s) | Mean | Med | P95 | Thru | VRAM avg | VRAM peak |
|------|------|----|------|----------|------|-----|-----|------|----------|-----------|
| 1 | 30 | 30 | 0 | 16.8 | 554 | 559 | 717 | 107.4 | 10768 | 10768 |
| 2 | 30 | 30 | 0 | 12.9 | 850 | 877 | 987 | 139.2 | 10768 | 10768 |
| 4 | 30 | 30 | 0 | 12.2 | 1504 | 1556 | 2232 | 147.8 | 11331 | 11418 |
| 8 | 30 | 30 | 0 | 10.7 | 2287 | 2202 | 3400 | 168.1 | 11418 | 11418 |

## Double-pass vs single-pass (serial, per page)

| Page | Single (ms) | OK | Raw chars | Double (ms) | OK | Blocks |
|------|-------------|----|-----------|-------------|----|--------|
| chart_bar | 534 | True | 527 | 432 | True | 5 |
| chart_line | 274 | True | 487 | 436 | True | 5 |
| columns_2 | 602 | True | 751 | 275 | True | 7 |
| columns_3 | 535 | True | 417 | 217 | True | 4 |
| digital | 572 | True | 542 | 238 | True | 5 |
| headers_footers | 559 | True | 544 | 218 | True | 5 |
| mixed_dense | 649 | True | 984 | 505 | True | 8 |
| multilingual_en_hi | 557 | True | 530 | 284 | True | 5 |
| scanned | 512 | True | 444 | 216 | True | 4 |
| table | 556 | True | 375 | 540 | True | 2 |

## Analysis

- Zero failures at all levels (120/120 requests OK).
- Throughput plateaus: conc 4 reaches 147.8 p/min (89% of conc-8's 168.1) while server `--max-num-seqs 4` means conc 8 only queues (p95 3400 ms).
- VRAM: baseline 10768 MiB; peak 11418 MiB at conc 4/8 (+650 MiB); headroom ~809 MiB (6.6%) of 12227 MiB. No OOM.
- Latency grows with concurrency: 554 → 2287 ms mean (queueing), expected under fixed server batch cap.
- **Selection: concurrency 4, double-pass mode.** Full rationale in [`parse_mode_comparison.md`](parse_mode_comparison.md); pinned in `config/parser.yaml`.

**Limitation:** fixtures are small synthetic pages; absolute latencies not representative of real documents. Relative scaling and VRAM behavior are valid evidence.
