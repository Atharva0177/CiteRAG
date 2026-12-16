# P0-T05 bounded multilingual dense/rerank probe

Status: **incomplete**

Synthetic English/Hindi/Marathi inputs measure preliminary dense-only and conditional rerank
behavior on hosted responses. Gold is never injected into dense top-six candidates.

## Frozen inputs

Passages: **18**; queries: **12**.Corpus SHA-256: `f4691f0714a1ca28ed9ff93f88039fc5a3b84b8d29a0ce4ad3d28bf5ece2d649`.
Queries SHA-256: `d7391d3219921f623c9ba8fb0f79a12ab098d5130b9f5c2801ac07c904ea2f85`.
Sources: `tests/fixtures/nim/embed_rerank/corpus.jsonl` and `queries.jsonl`.
The dataset is synthetic; hosted model responses, when present, are not fixture replay outputs.

## Per-language metrics

Per-language metrics unavailable until all 12 hosted query outcomes exist.

Conditional rerank metrics include only queries whose gold entered dense top six. End-to-end
metrics include all queries. Zero conditional denominators remain null, never zero or one.
No single cross-language quality score is reported; per-language denominators remain visible.

## Per-query outcomes

| Query | Dense full rank | Dense top-six rank | Gold candidate | Rerank rank | Outcome |
|---|---:|---:|---|---:|---|
| unavailable | unavailable | unavailable | unavailable | unavailable | incomplete |

## Limitations

These 12 synthetic queries are not statistically significant and do not calibrate abstention.
The probe is dense-only at retrieval: no BM25, RRF, production chunking, or hybrid retrieval
is evaluated. Conditional rerank metrics cannot hide absent-gold dense failures. Results do
not select final models, stores, thresholds, or production configuration; P0-T08 retains them.
The manual Hindi/Marathi translation review remains required before broader quality claims.
Incomplete reports contain no inferred per-language metrics or successful query outcomes.

## Runtime

```json
{
  "dependencies": {
    "PyYAML": "6.0.3",
    "anyio": "4.15.1",
    "certifi": "2026.10.23",
    "h11": "0.16.0",
    "httpcore": "1.0.9",
    "httpx": "0.28.1",
    "idna": "3.20",
    "typing_extensions": "4.16.0"
  },
  "generated_at": "2026-12-13T11:06:54.914Z",
  "git_dirty": true,
  "git_sha": "119812e43ee0b33903e9d37d3dc28180cbdec957",
  "hosted_delta": null,
  "platform": "Windows 11",
  "procedure_error": "embed-token-10241-none: failed",
  "python": "3.12.15"
}
```

## Exact-byte artifact inventory

| Evidence | Exact-byte SHA-256 |
|---|---|
| [embed-batch-01](embed_rerank_responses/01-embed-batch-01.json) | `8cff1c948eb92da1da52ec214edf943b3bae0f49a2f48029d89640d12420a034` |
| [embed-batch-02](embed_rerank_responses/02-embed-batch-02.json) | `efc8697c758837058fd8dbd2157d2c8622b1bd642c44e59618484cad8869f1d8` |
| [embed-batch-04](embed_rerank_responses/03-embed-batch-04.json) | `951199c2d411f7c5eb6aee8e4a29003fb8538ae4f66f09c47cf2c0780ebd4b2e` |
| [embed-batch-08](embed_rerank_responses/04-embed-batch-08.json) | `eea9be450259ee0e92e89fe62a504d50cba1b559c1fb088cf5dd24f3081f9520` |
| [embed-batch-16](embed_rerank_responses/05-embed-batch-16.json) | `fc76a2d8ea95e7a300bdc151a0fb99ea32836f950806adcd2e899b93cfb9199e` |
| [embed-batch-32](embed_rerank_responses/06-embed-batch-32.json) | `dbf471353803bc29ae8d08f7b36d0060fcc5d0d8c0abd5266e571a092b9889bd` |
| [embed-token-10240-none](embed_rerank_responses/07-embed-token-10240-none.json) | `1d5fbbae02a9264bc919c33b008d33b36c10d8eada6562e8528717fe0723cafe` |
| [embed-token-10241-none](embed_rerank_responses/08-embed-token-10241-none.json) | `0062ba0fab49ff2534c3eac7ea5ca55bf6311c7bb31cd08c1db8bdf3efd742ce` |
