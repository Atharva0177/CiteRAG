# P4-T08 recorded answer corpus (draft v1 questions)

Generated: 2026-12-19T14:38:15+00:00

- Runs: 36 (20 answers, 7 refusals, 9 failures)
- Pipeline: production ``stream_chat`` (rewrite → retrieval → rerank → abstention → verified-answer pipeline → citation resolution)
- Retrieval scope: full collection (production-realistic; gold ``document_scope`` not imposed)

| item | category | language | outcome | claims | removed | regen | gateway | total ms |
|---|---|---|---|---|---|---|---|---|
| gold-draft-v1-059 | cross_document | en | refusal | - | - | 0 | 3 | 8166.889 |
| gold-draft-v1-060 | cross_document | en | answer | 2 | - | 0 | 4 | 15480.822 |
| gold-draft-v1-083 | cross_document | en | failure | - | - | 0 | 4 | 15195.156 |
| gold-draft-v1-084 | cross_document | en | failure | - | - | 0 | 4 | 15176.616 |
| gold-draft-v1-002 | factoid | en | refusal | - | - | 0 | 3 | 7996.081 |
| gold-draft-v1-013 | factoid | en | failure | - | - | 0 | 5 | 19905.266 |
| gold-draft-v1-017 | factoid | en | answer | 1 | - | 0 | 5 | 44352.433 |
| gold-draft-v1-020 | factoid | en | failure | - | - | 0 | 4 | 6094.268 |
| gold-draft-v1-042 | factoid | en | answer | 1 | - | 0 | 5 | 8339.159 |
| gold-draft-v1-043 | factoid | en | answer | 1 | - | 0 | 4 | 9509.626 |
| gold-draft-v1-001 | factoid | en | answer | 1 | - | 0 | 4 | 7033.921 |
| gold-draft-v1-003 | factoid | en | answer | 2 | - | 0 | 4 | 6952.414 |
| gold-draft-v1-004 | factoid | en | answer | 1 | - | 0 | 4 | 17288.802 |
| gold-draft-v1-005 | factoid | en | answer | 1 | - | 0 | 4 | 9375.528 |
| gold-draft-v1-006 | factoid | en | failure | - | - | 0 | 4 | 7519.22 |
| gold-draft-v1-007 | factoid | en | answer | 2 | - | 0 | 4 | 11322.148 |
| gold-draft-v1-019 | multi_passage | en | failure | - | - | 0 | 4 | 19443.012 |
| gold-draft-v1-024 | multi_passage | en | failure | - | - | 0 | 4 | 7834.661 |
| gold-draft-v1-054 | multi_passage | en | refusal | 1 | 1 | 0 | 3 | 27841.473 |
| gold-draft-v1-072 | multi_passage | en | failure | - | - | 0 | 4 | 10285.283 |
| gold-draft-v1-073 | multi_passage | en | answer | 2 | - | 0 | 4 | 17126.584 |
| gold-draft-v1-010 | table | en | answer | 3 | - | 0 | 4 | 21858.612 |
| gold-draft-v1-011 | table | en | answer | 1 | - | 0 | 4 | 14526.637 |
| gold-draft-v1-030 | table | en | answer | 1 | - | 0 | 4 | 11054.738 |
| gold-draft-v1-032 | table | en | answer | 1 | - | 0 | 4 | 11586.829 |
| gold-draft-v1-033 | table | en | answer | 1 | - | 0 | 4 | 11431.775 |
| gold-draft-v1-062 | table | hi | answer | 2 | - | 0 | 5 | 9438.546 |
| gold-draft-v1-066 | table | en | answer | 1 | - | 0 | 5 | 11495.417 |
| gold-draft-v1-067 | table | hi | answer | 1 | - | 0 | 5 | 12352.355 |
| gold-draft-v1-068 | table | en | answer | 1 | - | 0 | 4 | 13870.41 |
| gold-draft-v1-056 | unanswerable | en | failure | - | - | 0 | 4 | 16542.252 |
| gold-draft-v1-058 | unanswerable | en | answer | 2 | - | 0 | 4 | 17161.384 |
| gold-draft-v1-100 | unanswerable | en | refusal | - | - | 0 | 3 | 4247.293 |
| gold-draft-v1-053 | unanswerable | en | refusal | - | - | 0 | 3 | 2928.519 |
| gold-draft-v1-055 | unanswerable | en | refusal | - | - | 0 | 3 | 2945.723 |
| gold-draft-v1-057 | unanswerable | en | refusal | - | - | 0 | 3 | 4434.714 |
