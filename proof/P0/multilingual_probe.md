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
  "generated_at": "2026-12-13T09:51:27.813Z",
  "git_dirty": true,
  "git_sha": "119812e43ee0b33903e9d37d3dc28180cbdec957",
  "hosted_delta": null,
  "platform": "Windows 11",
  "procedure_error": "embed-token-10240-none: failed",
  "python": "3.12.15"
}
```

## Exact-byte artifact inventory

| Evidence | Exact-byte SHA-256 |
|---|---|
| [embed-batch-01](embed_rerank_responses/01-embed-batch-01.json) | `5825997e100e0eb3f5de837def820bae2c43f7fc73b40616ca5733c5cc0794d2` |
| [embed-batch-02](embed_rerank_responses/02-embed-batch-02.json) | `be9d35e889a5ce31d6d74af9ec50b16e18b676940c54caaa8c862c579d22b7f8` |
| [embed-batch-04](embed_rerank_responses/03-embed-batch-04.json) | `b788d125622dde9d7bf6d89a7533848426c76c5200cbb2738ca23337d1a2ad50` |
| [embed-batch-08](embed_rerank_responses/04-embed-batch-08.json) | `37506a067fd6c9a2c8664eaedb891384f9292c92bb2ea3b94e8cdaba4b7b69e7` |
| [embed-batch-16](embed_rerank_responses/05-embed-batch-16.json) | `077638ed4e2bafd4812d2c195bce3d1e2e8ca7f08ec9b4b6274508328fa3045a` |
| [embed-batch-32](embed_rerank_responses/06-embed-batch-32.json) | `2bf8687475b78e5aa5e3e72350e1633710d525ef9b26d60255b1e17abfb8798b` |
| [embed-token-10240-none](embed_rerank_responses/07-embed-token-10240-none.json) | `d68f833ce02b7dd4b740043ec7da5f4aedc5f88865a46f60ac441a8d2a177165` |
