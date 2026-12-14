# P0-T05 bounded multilingual dense/rerank probe

Status: **complete**

Synthetic English/Hindi/Marathi inputs measure preliminary dense-only and conditional rerank
behavior on hosted responses. Gold is never injected into dense top-six candidates.

## Frozen inputs

Passages: **18**; queries: **12**.Corpus SHA-256: `f4691f0714a1ca28ed9ff93f88039fc5a3b84b8d29a0ce4ad3d28bf5ece2d649`.
Queries SHA-256: `d7391d3219921f623c9ba8fb0f79a12ab098d5130b9f5c2801ac07c904ea2f85`.
Sources: `tests/fixtures/nim/embed_rerank/corpus.jsonl` and `queries.jsonl`.
The dataset is synthetic; hosted model responses, when present, are not fixture replay outputs.

## Per-language metrics

```json
{
  "en": {
    "conditional_rerank_mrr": 1.0,
    "conditional_rerank_n": 4,
    "conditional_rerank_top1_accuracy": 1.0,
    "dense_mrr": 1.0,
    "dense_recall_at_1": 1.0,
    "dense_recall_at_3": 1.0,
    "dense_recall_at_6": 1.0,
    "end_to_end_mrr": 1.0,
    "end_to_end_recall_at_1": 1.0,
    "gold_candidate_coverage": 1.0,
    "n": 4
  },
  "hi": {
    "conditional_rerank_mrr": 1.0,
    "conditional_rerank_n": 4,
    "conditional_rerank_top1_accuracy": 1.0,
    "dense_mrr": 1.0,
    "dense_recall_at_1": 1.0,
    "dense_recall_at_3": 1.0,
    "dense_recall_at_6": 1.0,
    "end_to_end_mrr": 1.0,
    "end_to_end_recall_at_1": 1.0,
    "gold_candidate_coverage": 1.0,
    "n": 4
  },
  "mr": {
    "conditional_rerank_mrr": 1.0,
    "conditional_rerank_n": 4,
    "conditional_rerank_top1_accuracy": 1.0,
    "dense_mrr": 1.0,
    "dense_recall_at_1": 1.0,
    "dense_recall_at_3": 1.0,
    "dense_recall_at_6": 1.0,
    "end_to_end_mrr": 1.0,
    "end_to_end_recall_at_1": 1.0,
    "gold_candidate_coverage": 1.0,
    "n": 4
  }
}
```

Conditional rerank metrics include only queries whose gold entered dense top six. End-to-end
metrics include all queries. Zero conditional denominators remain null, never zero or one.
No single cross-language quality score is reported; per-language denominators remain visible.

## Per-query outcomes

| Query | Dense full rank | Dense top-six rank | Gold candidate | Rerank rank | Outcome |
|---|---:|---:|---|---:|---|
| en-q01 | 1 | 1 | True | 1 | correct |
| en-q02 | 1 | 1 | True | 1 | correct |
| en-q03 | 1 | 1 | True | 1 | correct |
| en-q04 | 1 | 1 | True | 1 | correct |
| hi-q01 | 1 | 1 | True | 1 | correct |
| hi-q02 | 1 | 1 | True | 1 | correct |
| hi-q03 | 1 | 1 | True | 1 | correct |
| hi-q04 | 1 | 1 | True | 1 | correct |
| mr-q01 | 1 | 1 | True | 1 | correct |
| mr-q02 | 1 | 1 | True | 1 | correct |
| mr-q03 | 1 | 1 | True | 1 | correct |
| mr-q04 | 1 | 1 | True | 1 | correct |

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
  "generated_at": "2026-12-14T06:16:53.589Z",
  "git_dirty": true,
  "git_sha": "119812e43ee0b33903e9d37d3dc28180cbdec957",
  "hosted_delta": 0,
  "platform": "Windows 11",
  "procedure_error": null,
  "python": "3.12.15"
}
```

## Exact-byte artifact inventory

| Evidence | Exact-byte SHA-256 |
|---|---|
| [multilingual_samples](multilingual_samples.jsonl) | `47a72782092961823ac41368a9652ae772102a9ed49d2bcc2e31253ae5d4aa25` |
| [quality-passages-01](embed_rerank_responses/03-quality-passages-01.json) | `95772fd245aa890608da1810e670b990121031e05d75458d39033e81e02154c8` |
| [quality-passages-02](embed_rerank_responses/04-quality-passages-02.json) | `8c387957d73f19f105cd32cb383c7d9d1c1b76a0605597f5d03777e03e951993` |
| [quality-passages-03](embed_rerank_responses/05-quality-passages-03.json) | `18966b372c00ceedfcc9d5f4380f500544ab22615d606bbc59ff8b5d7cd49360` |
| [quality-passages-04](embed_rerank_responses/06-quality-passages-04.json) | `667a2d6a4534b64f6fcb3d773dc00851f9b90318ce7f526a85bbda9fabbf3619` |
| [quality-passages-05](embed_rerank_responses/07-quality-passages-05.json) | `a3f0416eea39c1df6c7e54613163314973330f717d15a4da17c7c3beaeecdffe` |
| [quality-queries-01](embed_rerank_responses/08-quality-queries-01.json) | `3d9e8e56b15001912687adad2b0ca7d004ba8e2bc795cc04aa23828c8b0e8dac` |
| [quality-queries-02](embed_rerank_responses/09-quality-queries-02.json) | `fca8748f21bc8cd2b6af18a067c3deee8dc40ed8da83438c1135cb97964884a0` |
| [quality-queries-03](embed_rerank_responses/10-quality-queries-03.json) | `46e597d18e9e9153372ae72f509a92b025699bec5ca20562928184ef75435ca1` |
| [quality-rerank-en-q01](embed_rerank_responses/11-quality-rerank-en-q01.json) | `6d094fa28b50234cc357a8c43a4e00bc759788de132c4398e512546c1f2e2ec8` |
| [quality-rerank-en-q02](embed_rerank_responses/12-quality-rerank-en-q02.json) | `4a24bc8bc3123224b22c8b847e1326b3cb595491820d464b334c5f8570f9a928` |
| [quality-rerank-en-q03](embed_rerank_responses/13-quality-rerank-en-q03.json) | `3fe81157edbcd4eb294720e12fdb54c4bda3cb6a35411b92891b2f4ec541de63` |
| [quality-rerank-en-q04](embed_rerank_responses/14-quality-rerank-en-q04.json) | `788586290a63bc212a62b8a3777ebab476a162d294137006853b37c8082cd9a7` |
| [quality-rerank-hi-q01](embed_rerank_responses/15-quality-rerank-hi-q01.json) | `de1569542515dd4326a773a122264c5a3fae20af1ff889622f10288ed31e4a6b` |
| [quality-rerank-hi-q02](embed_rerank_responses/16-quality-rerank-hi-q02.json) | `0c8320448c61ccac3ecf81df06308ecf018d00621a4acebd4151472f8adcd830` |
| [quality-rerank-hi-q03](embed_rerank_responses/17-quality-rerank-hi-q03.json) | `9bb1435e2494bc3e86f349421b59d855e0fc0d927396e1fd766e07cfff7427bd` |
| [quality-rerank-hi-q04](embed_rerank_responses/18-quality-rerank-hi-q04.json) | `b1b612bf94f05eba8c05fcd217bbc8251a36fcc4c08f09b36573286ff43890f7` |
| [quality-rerank-mr-q01](embed_rerank_responses/19-quality-rerank-mr-q01.json) | `df19b5483dfa4741fc3d9b78ae27932b7b424fd2de2dfef89fd40e448a05c92e` |
| [quality-rerank-mr-q02](embed_rerank_responses/20-quality-rerank-mr-q02.json) | `d7923507a33d828ad0f50378a4133278cdb9d2bed5e7ddf996c47ddf70459613` |
| [quality-rerank-mr-q03](embed_rerank_responses/21-quality-rerank-mr-q03.json) | `a902bc23d8dfdbce659903f4905bc8b830c66ea243a7b3c5a954063f8a41f433` |
| [quality-rerank-mr-q04](embed_rerank_responses/22-quality-rerank-mr-q04.json) | `ec866c3096128e399c879994e6ee6e5f43082e6d98cd013889980e5d6ea190aa` |
| [rerank-capacity-30](embed_rerank_responses/01-rerank-capacity-30.json) | `0f051d14043518da432b9a92e69f3f8469ab8b39d84b7604453e3acd8547b154` |
| [rerank-capacity-31](embed_rerank_responses/02-rerank-capacity-31.json) | `d7f0d1864b90dd0820ad7ca76e1bbc2b438af4f75e539fed0a6c25d86eb1a5dd` |
