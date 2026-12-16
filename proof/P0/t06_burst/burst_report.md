# P0-T06 burst report

- reason: `P0-T06 quota/credit measurement and gateway resilience burst`
- generated: 2026-12-14T08:33:31.308Z
- calls requested: 60 (max 60)
- breaker final state: closed
- attempted: 60
- outcomes: {"passed": 60}
- total retries: 0
- usage tokens total: 28522
- measured RPM: 6.949 over 518.035s window
- ledger: `E:\RAG\proof\P0\t06_burst\quota_ledger.csv`

Credit mapping (credits per token/call) is unmeasured until live usage headers are
correlated; `x-ratelimit-*` headers are captured per call in the ledger.
