# P4-T08 draft metrics (draft_v1 questions, recorded corpus)

Measured on the recorded corpus above; gold labels from draft_v1
``expected_sources``. Citations match exactly on
``(document_id, chunk_id)`` via the trace label map — no heuristics.

- Citation precision: **0.8205** (32/39 displayed chips matched gold)
- Unsupported claim rate: **0.0000** (0/37 initial claims; P4 gate ceiling 3%; fail-closed unavailable/failed counted separately: 1)
- Citation coverage (recall prep): **1.0000** (28/28 gold chunks cited)
- Audit violations: **0**

