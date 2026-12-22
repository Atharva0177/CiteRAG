# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.7879** (26/33 displayed chips matched gold)
- Unsupported claim rate: **0.0000** (0/29 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 1)
- Citation coverage (recall prep): **0.9200** (23/25 gold chunks cited)
- Audit violations: **0**

Missing expected citations (item-level gold chunks not cited):

- gold-draft-v1-032: document `8` / chunk `chunk-0000`
- gold-draft-v1-033: document `8` / chunk `chunk-0000`

