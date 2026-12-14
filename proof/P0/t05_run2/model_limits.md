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

Measured per-input hosted/template delta: `None`.
Attempted calls: **8**.
The largest observed successful batch is **32**; this is not an exact hard maximum.
Observed rerank logit range: **unavailable**.

### Batch outcomes

```json
{
  "embed-batch-01": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 9,
      "total_tokens": 9
    }
  },
  "embed-batch-02": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 18,
      "total_tokens": 18
    }
  },
  "embed-batch-04": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 36,
      "total_tokens": 36
    }
  },
  "embed-batch-08": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 72,
      "total_tokens": 72
    }
  },
  "embed-batch-16": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 144,
      "total_tokens": 144
    }
  },
  "embed-batch-32": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 288,
      "total_tokens": 288
    }
  }
}
```

### Token boundaries

```json
{
  "embed-token-10240-none": {
    "dimensions": 4096,
    "in_input_order": true,
    "outcome": "passed",
    "status_code": 200,
    "usage": {
      "prompt_tokens": 10240,
      "total_tokens": 10240
    }
  },
  "embed-token-10241-none": {
    "dimensions": null,
    "in_input_order": null,
    "outcome": "failed",
    "status_code": 200,
    "usage": null
  }
}
```

### Rerank route, capacity, and ordering

Route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.
Capacity 30/31 outcomes and raw response validation follow; no numeric logit bound is inferred.

```json
{
  "30": null,
  "31": null
}
```

### Failures and incomplete observations

Procedure error: `embed-token-10241-none: failed`.

```json
[
  {
    "error": {
      "kind": "contract_contradiction",
      "message": "Successful 10,241-token NONE response contradicts the measured hypothesis"
    },
    "outcome": "failed",
    "probe_id": "embed-token-10241-none"
  }
]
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
| [tokenizer_preflight](tokenizer_preflight.json) | `d5eb953765b46d1d9aa4d6770e238c847c3877289694c18d90c65d2daacf7262` |
