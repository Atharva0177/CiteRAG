# P4-T08 recorded answer corpus (draft v1 questions)

Generated: 2026-12-21T08:06:14+00:00

- Runs: 36 (28 answers, 8 refusals, 0 failures)
- Pipeline: production ``stream_chat`` (rewrite → retrieval → rerank → abstention → verified-answer pipeline → citation resolution)
- Retrieval scope: full collection (production-realistic; gold ``document_scope`` not imposed)

| item | category | language | outcome | claims | removed | regen | gateway | total ms |
|---|---|---|---|---|---|---|---|---|
| gold-draft-v1-059 | cross_document | en | refusal | - | - | 0 | 3 | 4340.283 |
| gold-draft-v1-060 | cross_document | en | answer | 2 | - | 0 | 4 | 8872.616 |
| gold-draft-v1-083 | cross_document | en | answer | 3 | - | 0 | 4 | 16758.094 |
| gold-draft-v1-084 | cross_document | en | answer | 4 | 2 | 1 | 6 | 21315.155 |
| gold-draft-v1-002 | factoid | en | refusal | - | - | 0 | 3 | 3275.935 |
| gold-draft-v1-013 | factoid | en | answer | 2 | - | 0 | 5 | 7548.234 |
| gold-draft-v1-017 | factoid | en | answer | 1 | - | 0 | 5 | 7912.101 |
| gold-draft-v1-020 | factoid | en | answer | 1 | - | 0 | 4 | 9894.719 |
| gold-draft-v1-042 | factoid | en | answer | 1 | - | 0 | 5 | 10321.307 |
| gold-draft-v1-043 | factoid | en | answer | 1 | - | 0 | 4 | 6729.309 |
| gold-draft-v1-001 | factoid | en | answer | 1 | - | 0 | 4 | 6940.132 |
| gold-draft-v1-003 | factoid | en | answer | 2 | - | 0 | 4 | 11017.168 |
| gold-draft-v1-004 | factoid | en | answer | 1 | - | 0 | 4 | 9435.876 |
| gold-draft-v1-005 | factoid | en | answer | 1 | - | 0 | 4 | 7022.549 |
| gold-draft-v1-006 | factoid | en | answer | 2 | - | 0 | 4 | 10954.485 |
| gold-draft-v1-007 | factoid | en | answer | 2 | - | 0 | 4 | 8249.278 |
| gold-draft-v1-019 | multi_passage | en | answer | 1 | - | 0 | 4 | 10268.109 |
| gold-draft-v1-024 | multi_passage | en | refusal | 1 | 1 | 0 | 3 | 7789.365 |
| gold-draft-v1-054 | multi_passage | en | refusal | 1 | 1 | 0 | 3 | 3205.482 |
| gold-draft-v1-072 | multi_passage | en | answer | 1 | - | 0 | 4 | 8126.224 |
| gold-draft-v1-073 | multi_passage | en | answer | 2 | - | 0 | 4 | 13880.362 |
| gold-draft-v1-010 | table | en | answer | 3 | - | 0 | 4 | 10664.171 |
| gold-draft-v1-011 | table | en | answer | 1 | - | 0 | 4 | 15100.814 |
| gold-draft-v1-030 | table | en | answer | 1 | - | 0 | 4 | 4576.641 |
| gold-draft-v1-032 | table | en | answer | 1 | - | 0 | 4 | 5464.387 |
| gold-draft-v1-033 | table | en | answer | 1 | - | 0 | 4 | 5691.576 |
| gold-draft-v1-062 | table | hi | answer | 2 | - | 0 | 5 | 7525.337 |
| gold-draft-v1-066 | table | en | answer | 1 | - | 0 | 5 | 11849.557 |
| gold-draft-v1-067 | table | hi | answer | 1 | - | 0 | 5 | 8417.043 |
| gold-draft-v1-068 | table | en | answer | 1 | - | 0 | 4 | 7292.217 |
| gold-draft-v1-056 | unanswerable | en | answer | 2 | - | 0 | 4 | 7657.842 |
| gold-draft-v1-058 | unanswerable | en | answer | 2 | - | 0 | 4 | 8965.341 |
| gold-draft-v1-100 | unanswerable | en | refusal | - | - | 0 | 3 | 3263.091 |
| gold-draft-v1-053 | unanswerable | en | refusal | - | - | 0 | 3 | 2704.55 |
| gold-draft-v1-055 | unanswerable | en | refusal | - | - | 0 | 3 | 5157.295 |
| gold-draft-v1-057 | unanswerable | en | refusal | - | - | 0 | 3 | 3290.395 |
