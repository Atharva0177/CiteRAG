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
  "generated_at": "2026-12-14T06:07:29.288Z",
  "git_dirty": true,
  "git_sha": "119812e43ee0b33903e9d37d3dc28180cbdec957",
  "hosted_delta": 1,
  "platform": "Windows 11",
  "procedure_error": "quality-passages-01: hosted token usage does not match sum(local_templated) + delta * input_count: hosted=117, expected=121, delta=1, inputs=4",
  "python": "3.12.15"
}
```

## Exact-byte artifact inventory

| Evidence | Exact-byte SHA-256 |
|---|---|
| [quality-passages-01](embed_rerank_responses/03-quality-passages-01.json) | `f72d7796f9a0f41973d0adcca54b53b3bc1b617949bccb6de6775095b5dac98d` |
| [rerank-capacity-30](embed_rerank_responses/01-rerank-capacity-30.json) | `8d19fa4e12ad2c410cb6da8a488ae9d5d620ca50933d6c79f130f3d7117766b3` |
| [rerank-capacity-31](embed_rerank_responses/02-rerank-capacity-31.json) | `93fe89267d24b650d6758c74651bc856f5e4619f160ef9a154d5775281d56a70` |
