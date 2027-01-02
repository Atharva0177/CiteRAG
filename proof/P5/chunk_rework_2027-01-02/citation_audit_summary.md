# Citation audit — chunk-rework re-proof (2027-01-02)

## Inputs

- Gold: `packages/eval/gold/final_v1.jsonl` (frozen, sha256 `df68b75b1079f364c6a3667209a94cf6a172b7f79e9c14f8b752e5cef0d350b3`)
- Actual: `citation_audit_records.jsonl` — converted from the gate-off corpus
  (`corpus.jsonl`, sha256 `ccafee1edf5807b5155d2d984e9121ddcb758b52aa9448c333b5671f23c14794`)
  into the audit record contract: `gold_id` = `item_id`, `outcome` from the corpus
  record, `citations` = `answer_json.citations` (wire CitationResolution rows with
  resolved `blocks[].block_id/page_no/bbox_pdf`, as streamed in the answer event).
- Command:

```bash
python -m packages.eval.audit_highlights \
  --gold packages/eval/gold/final_v1.jsonl \
  --actual proof/P5/chunk_rework_2027-01-02/citation_audit_records.jsonl \
  --out proof/P5/chunk_rework_2027-01-02/citation_audit.csv \
  --sample 0 --population all
```

`--sample 0 --population all` audits **every** row (no 20-sample, no gate filter):
population = 100/100 gold items, including all 18 refusals, 3 failures, and the 15
gold-unanswerable rows. Exit code 1 (gate_20_of_20 false) — expected, failures
dispositioned in `target_report.md`.

## Result

| verdict | count |
|---|---|
| PASS | 89 |
| FAIL | 11 |

Full per-row verdicts, expected vs actual pages/blocks, bbox/quote flags and reasons:
`citation_audit.csv`.

### The 11 FAILs

| items | reason | disposition |
|---|---|---|
| 083, 086, 088 | no citation carries any expected source | transient NIM JSON failures of the gate-off run (outcome=failure); documented in the rev-3 report `source_run_notes` |
| 002, 038, 054, 058, 064 | no citation carries any expected source | gate-off pipeline refusals of answerable items — the rev-3 selection's 5 over-refusals; production gate at -2.471866 does not produce these (battery verifies live) |
| 056, 098 | expected a refusal; the run answered | gate-off false acceptances (056 = rev-3 `false_acceptances`; 098 = next harmful flip at -2.529984, the selected threshold's margin) |
| 019 | no citation carries any expected source | answered; block-selection shift under fact-level chunks (gold doc 5 block 130; cited block on doc 5 does not carry it); kept visible |

## §4 metric population numbers (from `metrics.json`, eval_runs row 35)

- Citation precision: 58 matched / 116 displayed chips = **0.5** — stale old-index
  gold chunk pins (see `target_report.md` disposition 2; probe: 26 exact / 18 partial /
  33 zero-match answered items, all zero-match examples are same-document fact-correct
  citations under new chunk ids).
- Citation coverage: 52 covered / 108 expected = **0.4815** — same stale-pin artifact.
- Citation recall: 113 / 113 claims = **1.0**.
- Unsupported claim rate: 2 / 128 claims = **0.015625** (10 claims unavailable, excluded).
- Refusal accuracy (gate-off corpus): 13 / 15 = **0.8667**; production-gated at rev-3
  threshold: 14 / 15 = **0.9333** (`abstention_recalibration_selection_rev3.json`).