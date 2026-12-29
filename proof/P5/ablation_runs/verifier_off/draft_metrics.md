# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.9600** (96/100 displayed chips matched gold)
- Unsupported claim rate: **0.0000** (0/95 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 0)
- Citation coverage (recall prep): **0.8511** (80/94 gold chunks cited)
- Audit violations: **0**

Missing expected citations (item-level gold chunks not cited):

- gold-final-v1-086: document `6` / chunk `table-part-149-0`
- gold-final-v1-086: document `13` / chunk `table-part-354-0`
- gold-final-v1-077: document `6` / chunk `table-part-149-0`
- gold-final-v1-029: document `7` / chunk `table-part-184-0`
- gold-final-v1-032: document `8` / chunk `chunk-0000`
- gold-final-v1-032: document `8` / chunk `table-part-212-0`
- gold-final-v1-033: document `8` / chunk `chunk-0000`
- gold-final-v1-033: document `8` / chunk `table-part-212-0`
- gold-final-v1-036: document `9` / chunk `table-part-243-0`
- gold-final-v1-052: document `13` / chunk `table-part-354-0`
- gold-final-v1-067: document `6` / chunk `table-part-149-0`
- gold-final-v1-068: document `6` / chunk `table-part-153-0`
- gold-final-v1-025: document `2` / chunk `table-part-42-0`
- gold-final-v1-064: document `4` / chunk `table-part-109-0`

