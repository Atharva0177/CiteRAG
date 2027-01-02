# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.5000** (58/116 displayed chips matched gold)
- Unsupported claim rate: **0.0156** (2/128 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 10)
- Citation coverage (recall prep): **0.4815** (52/108 gold chunks cited)
- Audit violations: **1**

Missing expected citations (item-level gold chunks not cited):

- gold-final-v1-059: document `1` / chunk `chunk-0000`
- gold-final-v1-059: document `1` / chunk `table-part-12-0`
- gold-final-v1-060: document `4` / chunk `chunk-0000`
- gold-final-v1-060: document `10` / chunk `chunk-0000`
- gold-final-v1-084: document `1` / chunk `chunk-0000`
- gold-final-v1-084: document `8` / chunk `chunk-0000`
- gold-final-v1-085: document `2` / chunk `chunk-0000`
- gold-final-v1-085: document `11` / chunk `chunk-0000`
- gold-final-v1-090: document `2` / chunk `chunk-0000`
- gold-final-v1-090: document `11` / chunk `chunk-0000`
- gold-final-v1-013: document `3` / chunk `chunk-0000`
- gold-final-v1-017: document `4` / chunk `chunk-0000`
- gold-final-v1-020: document `5` / chunk `chunk-0000`
- gold-final-v1-042: document `10` / chunk `chunk-0000`
- gold-final-v1-043: document `10` / chunk `chunk-0000`
- gold-final-v1-003: document `1` / chunk `chunk-0000`
- gold-final-v1-004: document `1` / chunk `chunk-0000`
- gold-final-v1-005: document `1` / chunk `chunk-0000`
- gold-final-v1-007: document `2` / chunk `chunk-0000`
- gold-final-v1-008: document `2` / chunk `chunk-0000`
- gold-final-v1-009: document `2` / chunk `chunk-0000`
- gold-final-v1-012: document `3` / chunk `chunk-0000`
- gold-final-v1-015: document `4` / chunk `chunk-0000`
- gold-final-v1-023: document `6` / chunk `chunk-0000`
- gold-final-v1-027: document `7` / chunk `chunk-0000`
- gold-final-v1-028: document `7` / chunk `chunk-0000`
- gold-final-v1-031: document `7` / chunk `chunk-0001`
- gold-final-v1-034: document `8` / chunk `chunk-0000`
- gold-final-v1-039: document `10` / chunk `chunk-0000`
- gold-final-v1-040: document `10` / chunk `chunk-0000`
- gold-final-v1-045: document `11` / chunk `chunk-0000`
- gold-final-v1-046: document `11` / chunk `chunk-0000`
- gold-final-v1-051: document `13` / chunk `chunk-0000`
- gold-final-v1-019: document `5` / chunk `chunk-0000`
- gold-final-v1-024: document `6` / chunk `chunk-0000`
- gold-final-v1-072: document `1` / chunk `chunk-0000`
- gold-final-v1-073: document `2` / chunk `chunk-0000`
- gold-final-v1-074: document `3` / chunk `chunk-0000`
- gold-final-v1-075: document `4` / chunk `chunk-0000`
- gold-final-v1-077: document `6` / chunk `table-part-149-0`
- gold-final-v1-078: document `7` / chunk `chunk-0001`
- gold-final-v1-079: document `8` / chunk `chunk-0000`
- gold-final-v1-080: document `9` / chunk `chunk-0000`
- gold-final-v1-081: document `11` / chunk `chunk-0000`
- gold-final-v1-041: document `10` / chunk `chunk-0000`
- gold-final-v1-010: document `3` / chunk `table-part-65-0`
- gold-final-v1-029: document `7` / chunk `table-part-184-0`
- gold-final-v1-030: document `7` / chunk `table-part-195-0`
- gold-final-v1-032: document `8` / chunk `chunk-0000`
- gold-final-v1-033: document `8` / chunk `chunk-0000`
- gold-final-v1-033: document `8` / chunk `table-part-212-0`
- gold-final-v1-036: document `9` / chunk `table-part-243-0`
- gold-final-v1-052: document `13` / chunk `table-part-354-0`
- gold-final-v1-062: document `1` / chunk `table-part-28-0`
- gold-final-v1-067: document `6` / chunk `table-part-149-0`
- gold-final-v1-068: document `6` / chunk `table-part-153-0`

## Audit violations

- {"claim_index": null, "detail": "Expense claims must be submitted within 15 calendar days of the transaction, and claims above ■10,000 require department-head approval.", "item_id": "gold-final-v1-034", "violation": "removed_claim_displayed"}

