# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.9362** (88/94 displayed chips matched gold)
- Unsupported claim rate: **0.0000** (0/103 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 8)
- Citation coverage (recall prep): **0.9231** (72/78 gold chunks cited)
- Audit violations: **0**

Missing expected citations (item-level gold chunks not cited):

- gold-final-v1-086: document `13` / chunk `table-part-354-0`
- gold-final-v1-075: document `4` / chunk `chunk-0000`
- gold-final-v1-030: document `7` / chunk `table-part-195-0`
- gold-final-v1-032: document `8` / chunk `chunk-0000`
- gold-final-v1-025: document `2` / chunk `table-part-42-0`
- gold-final-v1-052: document `13` / chunk `table-part-354-0`

