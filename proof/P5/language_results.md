# P5 — per-language results (T06 step 4 / T07 gate requirement)

Source: row 24 judged re-score (`proof/P5/judge/language_summary.json`,
`full_metrics_judged.json`) + audit adjudication overlay
(`disagreement_review.md`).

## Answer correctness by language

| Language | Judge mean | n | Adjudicated mean | Audit sample | Audit agreement |
|---|---|---|---|---|---|
| en | 0.9224 | 58 | **0.9397** | 12 | 10/12 (2 adjudicated to human 1.0) |
| hi | 1.0000 | 4 | 1.0000 | 1 | 1/1 |
| mr | 0.8333 | 3 | 0.8333 | 0 | — (no mr item in sample; largest-remainder gave mr 0 slots) |
| **combined** | **0.9231** | **65** | **0.9385** | 13 | 11/13 = 0.846 |

Gate: combined ≥ 0.85 — **PASS** as judged and as adjudicated.

## Limitations

- **hi (n=4) and mr (n=3) slices are small** — indicative only. The mr mean
  (0.8333) sits below the combined gate on a 3-item slice; one mr contributor
  is worst-15 item 069 (date correct, exit-evidence detail omitted, answered
  in English to a Marathi question).
- **No mr item in the audit sample** — the mr slice is judge-only. A future
  audit round should force ≥1 mr item if the mr population grows.
- **Language consistency observation:** hi item 077 and mr item 069 were
  answered in English. Content was scored correct by both judge and audit;
  answering-language policy (match question language) is a product
  observation for P6+, not a P5 gate item.

## Other per-language metrics

Retrieval (Recall@8/MRR), citation and refusal metrics are computed over the
combined population in row 24 (`full_metrics.json` → `latency.by_language`
holds per-language latency slices). Per-language retrieval was separately
established in P0-T05 (frozen 12-query EN/HI/MR probe, Recall@1/MRR 1.0) and
P3-T08; the gold set's 12 hi/mr items keep per-language retrieval visible in
the traces (`proof/P5/bundled_run/corpus.jsonl` → `language` field).