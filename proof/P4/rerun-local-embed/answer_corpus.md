# P4-T08 recorded answer corpus (draft v1 questions)

Generated: 2026-12-21T06:56:30+00:00

- Runs: 36 (23 answers, 8 refusals, 5 failures)
- Pipeline: production ``stream_chat`` (rewrite → retrieval → rerank → abstention → verified-answer pipeline → citation resolution)
- Retrieval scope: full collection (production-realistic; gold ``document_scope`` not imposed)

| item | category | language | outcome | claims | removed | regen | gateway | total ms |
|---|---|---|---|---|---|---|---|---|
| gold-draft-v1-059 | cross_document | en | refusal | - | - | 0 | 3 | 3258.098 |
| gold-draft-v1-060 | cross_document | en | answer | 2 | - | 0 | 4 | 8920.082 |
| gold-draft-v1-083 | cross_document | en | failure | - | - | 0 | 4 | 14734.177 |
| gold-draft-v1-084 | cross_document | en | failure | - | - | 0 | 4 | 8697.804 |
| gold-draft-v1-002 | factoid | en | refusal | - | - | 0 | 3 | 4124.64 |
| gold-draft-v1-013 | factoid | en | answer | 2 | - | 0 | 5 | 8723.216 |
| gold-draft-v1-017 | factoid | en | answer | 1 | - | 0 | 5 | 10016.058 |
| gold-draft-v1-020 | factoid | en | answer | 1 | - | 0 | 5 | 9206.18 |
| gold-draft-v1-042 | factoid | en | answer | 1 | - | 0 | 5 | 10482.693 |
| gold-draft-v1-043 | factoid | en | answer | 1 | - | 0 | 4 | 11720.903 |
| gold-draft-v1-001 | factoid | en | answer | 1 | - | 0 | 4 | 11293.528 |
| gold-draft-v1-003 | factoid | en | answer | 2 | - | 0 | 4 | 12750.914 |
| gold-draft-v1-004 | factoid | en | answer | 1 | - | 0 | 4 | 8846.7 |
| gold-draft-v1-005 | factoid | en | answer | 1 | - | 0 | 4 | 9697.084 |
| gold-draft-v1-006 | factoid | en | failure | - | - | 0 | 4 | 7329.703 |
| gold-draft-v1-007 | factoid | en | failure | - | - | 0 | 4 | 6354.362 |
| gold-draft-v1-019 | multi_passage | en | answer | 1 | - | 0 | 5 | 13498.787 |
| gold-draft-v1-024 | multi_passage | en | answer | 1 | - | 0 | 5 | 10347.632 |
| gold-draft-v1-054 | multi_passage | en | refusal | 1 | 1 | 0 | 3 | 3897.928 |
| gold-draft-v1-072 | multi_passage | en | failure | - | - | 0 | 4 | 7832.984 |
| gold-draft-v1-073 | multi_passage | en | answer | 4 | - | 0 | 4 | 15343.757 |
| gold-draft-v1-010 | table | en | answer | 3 | - | 0 | 4 | 7847.262 |
| gold-draft-v1-011 | table | en | answer | 1 | - | 0 | 4 | 5632.132 |
| gold-draft-v1-030 | table | en | answer | 1 | - | 0 | 4 | 6002.97 |
| gold-draft-v1-032 | table | en | answer | 3 | - | 0 | 4 | 11425.456 |
| gold-draft-v1-033 | table | en | answer | 3 | - | 0 | 4 | 11716.732 |
| gold-draft-v1-062 | table | hi | answer | 2 | - | 0 | 5 | 6797.693 |
| gold-draft-v1-066 | table | en | answer | 1 | - | 0 | 5 | 7231.099 |
| gold-draft-v1-067 | table | hi | answer | 1 | - | 0 | 5 | 6120.615 |
| gold-draft-v1-068 | table | en | answer | 1 | - | 0 | 4 | 12228.654 |
| gold-draft-v1-056 | unanswerable | en | answer | 1 | - | 0 | 4 | 5473.856 |
| gold-draft-v1-058 | unanswerable | en | refusal | - | - | 0 | 3 | 3380.267 |
| gold-draft-v1-100 | unanswerable | en | refusal | - | - | 0 | 3 | 6315.351 |
| gold-draft-v1-053 | unanswerable | en | refusal | - | - | 0 | 3 | 3013.199 |
| gold-draft-v1-055 | unanswerable | en | refusal | - | - | 0 | 3 | 2964.861 |
| gold-draft-v1-057 | unanswerable | en | refusal | - | - | 0 | 3 | 3315.964 |
