# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.9681** (91/94 displayed chips matched gold)
- Unsupported claim rate: **0.0000** (0/101 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 7)
- Citation coverage (recall prep): **0.8556** (77/90 gold chunks cited)
- Audit violations: **1**

Missing expected citations (item-level gold chunks not cited):

- gold-final-v1-084: document `1` / chunk `chunk-0000`
- gold-final-v1-086: document `6` / chunk `table-part-149-0`
- gold-final-v1-086: document `13` / chunk `table-part-354-0`
- gold-final-v1-075: document `4` / chunk `chunk-0000`
- gold-final-v1-077: document `6` / chunk `table-part-149-0`
- gold-final-v1-029: document `7` / chunk `table-part-184-0`
- gold-final-v1-033: document `8` / chunk `chunk-0000`
- gold-final-v1-033: document `8` / chunk `table-part-212-0`
- gold-final-v1-036: document `9` / chunk `table-part-243-0`
- gold-final-v1-052: document `13` / chunk `table-part-354-0`
- gold-final-v1-065: document `5` / chunk `chunk-0000`
- gold-final-v1-067: document `6` / chunk `table-part-149-0`
- gold-final-v1-068: document `6` / chunk `table-part-153-0`

## Audit violations

- {"claim_index": null, "detail": "Expense claims must be submitted within 15 calendar days of the transaction, and claims above ■10,000 require department-head approval.", "item_id": "gold-final-v1-034", "violation": "removed_claim_displayed"}

