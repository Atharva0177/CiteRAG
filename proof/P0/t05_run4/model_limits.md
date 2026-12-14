# P0-T05 embedding/rerank model limits

Status: **incomplete**

This is bounded hosted-contract evidence, not an exhaustive undocumented-limit search.
No production chunking, hybrid retrieval, migration, or threshold calibration is selected here.

## Sources

- [Embed model overview](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b), accessed 2026-12-06.
- [Embed inference reference](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference), accessed 2026-12-06.
- [Rerank model overview](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b), accessed 2026-12-06.
- [Rerank inference reference](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference), accessed 2026-12-06.
- [Pinned tokenizer model card](https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16), accessed 2026-12-06.
- [pgvector HNSW limits](https://github.com/pgvector/pgvector#hnsw), accessed 2026-12-06.
- [pgvector IVFFlat limits](https://github.com/pgvector/pgvector#ivfflat), accessed 2026-12-06.

The overview documents 32,768 model-context tokens; the hosted embed API hypothesis measured
here is 10,240 tokens. Native embedding output is 4096 dimensions. Rerank scores are raw
relevance logits ordered from larger to smaller; numeric score bounds remain undocumented.

## Immutable P0-T04 dimension evidence

- P0-T04 `model_responses/embed`: [embed.json](model_responses/embed.json); SHA-256 `e4202e7f7314d32696be76e8dae537830e7a90c12e9966cfe4e965c6232f4967`.
- P0-T04 `model_responses/rerank`: [rerank.json](model_responses/rerank.json); SHA-256 `fb44d57a03453e7d1c2912f9213750c234b27e74a0db5723dec2b623ad7f8481`.
- P0-T04 `mistral_model_responses/embed`: [embed.json](mistral_model_responses/embed.json); SHA-256 `ccce64c049a874e0ae37f68e86396a1d6185deb96679e57f747d43590beadb98`.
- P0-T04 `mistral_model_responses/rerank`: [rerank.json](mistral_model_responses/rerank.json); SHA-256 `b103456eadf9320554ba8b946b8d35b819e8e6e96f69b650c5882b03cf32a652`.

## Hosted measurements

Measured per-input hosted/template delta: `0`.
Attempted calls: **22**.
The largest observed successful batch is **unavailable**; this is not an exact hard maximum.
Observed rerank logit range: **-4.125360012054443 through -0.6472457647323608**.

### Batch outcomes

```json
{}
```

### Token boundaries

```json
{}
```

### Rerank route, capacity, and ordering

Route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.
Capacity 30/31 outcomes and raw response validation follow; no numeric logit bound is inferred.

```json
{
  "30": {
    "dimensions": null,
    "in_input_order": null,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 480,
      "total_tokens": 480
    }
  },
  "31": {
    "dimensions": null,
    "in_input_order": null,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 496,
      "total_tokens": 496
    }
  }
}
```

### Failures and incomplete observations

Procedure error: `none`.

```json
[]
```

## Pinned tokenizer preflight

```json
{
  "add_special_tokens": false,
  "asset_sha256": {
    "chat_template.jinja": "7fb10981445a4370aa951758f066ddbd1846fe26da85110f940b1433440d6c55",
    "config.json": "03b3e791b5c4e1f2d880394ad82d617c0406ff6b84fe134c33b0dd63efb4ab1d",
    "processor_config.json": "a06f54b1cdc97ba9f114b9fa304c554ebfd2385ddbc3ffe5247d8e3782642c34",
    "source.json": "74f76797d76df21e9104b9b8cb17b3611561daddfa90eb5bd4e7af9f26e25be8",
    "tokenizer.json": "b78fc125e4896d169ab6683914ba1e9515eed36a65faffa2421d4cdb3061de02",
    "tokenizer_config.json": "384291712b80958e8c039a8c8afc318a11b0a7d7231f082381050f9a0ea6cad0"
  },
  "boundary_preflight_hosted_delta_zero": [
    {
      "raw_count": 10237,
      "sha256": "d3a3d785daa9c79609cd051c23eedebcc95fc0947cae2bfa0e8e764ef7b7d4a9",
      "target_local": 10240,
      "templated_count": 10240
    },
    {
      "raw_count": 10238,
      "sha256": "fbd78d294478fa21b2862529126e77bd407e8026ae9ddf933e28bfaec82f07b2",
      "target_local": 10241,
      "templated_count": 10241
    }
  ],
  "conversation": {
    "system_content": "query: or passage:",
    "user_content": [
      {
        "text": "input text",
        "type": "text"
      }
    ]
  },
  "dependencies": {
    "huggingface_hub": "2.3.0",
    "tokenizers": "0.23.3",
    "transformers": "5.22.1"
  },
  "local_files_only": true,
  "repeat_unit": "document",
  "repeat_unit_raw_count": 1,
  "repo_id": "nvidia/Nemotron-3.5-Embed-8B-BF16",
  "revision": "bb53a521a740a113625b1d24794af5aefd2dfea7",
  "template_counts": {
    "passage": {
      "empty": 4,
      "one_unit": 4
    },
    "query": {
      "empty": 3,
      "one_unit": 3
    }
  },
  "trust_remote_code": false
}
```

## Storage compatibility and downstream ownership

Unchanged 4096-wide full-precision vectors fit neither pgvector HNSW/IVFFlat `vector`
(2,000 dimensions) nor `halfvec` (4,000 dimensions). This is compatibility evidence only.
P0-T08 retains Qdrant-versus-pgvector and final configuration decisions. Its starting chunk
recommendation remains 1,200 final embedded-input tokens including section path.

## Limitations

Batch success establishes support at least through the largest passing rung, not an exact hard
maximum. Token and rerank boundaries apply to this hosted route and procedure only. Observed
logits are not probabilities and do not establish numeric score bounds. Incomplete observations
remain absent; no limit, range, or successful outcome is inferred from missing artifacts.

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
| [tokenizer_preflight](tokenizer_preflight.json) | `d5eb953765b46d1d9aa4d6770e238c847c3877289694c18d90c65d2daacf7262` |
