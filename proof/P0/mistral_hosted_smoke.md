# P0-T04 hosted model smoke

Generated: `2026-12-05T08:18:06.111Z`
Git SHA: `df3a87b529abc78e2c7dc8918dda7f4421357531`
Working tree dirty: `True`
Python: `3.12.15`; platform: `Windows 11`

## Commands

Offline checks:

```bash
set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/mistral_offline_check.log
```

Offline replay:

```bash
set -o pipefail; conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/mistral_replay.log
```

Authorized live smoke:

```bash
CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml
```

## Runtime identity

```json
{
  "PyYAML": "6.0.3",
  "anyio": "4.15.1",
  "certifi": "2026.10.23",
  "h11": "0.16.0",
  "httpcore": "1.0.9",
  "httpx": "0.28.1",
  "idna": "3.20",
  "typing_extensions": "4.16.0"
}
```

## Five-role outcomes

Attempted primary calls: **5**; retries: **0**; fallback calls: **0**.

| Role | Outcome | HTTP | Latency ms | Requested model | Observed model | Usage | Finish |
| --- | --- | ---: | ---: | --- | --- | --- | --- |
| embed | passed | 200 | 1097.055 | nvidia/nemotron-3.5-embed-8b | nvidia/nemotron-3.5-embed-8b | {"prompt_tokens":9,"total_tokens":9} | not supplied |
| rerank | passed | 200 | 6944.788 | nvidia/nemotron-3.5-rerank-8b | not supplied | {"prompt_tokens":39,"total_tokens":39} | not supplied |
| rewrite | passed | 200 | 1148.098 | nvidia/nemotron-3.5-lightning-30b-a3b | nvidia/nemotron-3.5-lightning-30b-a3b | {"completion_tokens":128,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens":46,"prompt_tokens_details":{"cached_tokens":0},"total_tokens":174} | length |
| answer | passed | 200 | 966.645 | nvidia/nemotron-3.5-super-vl-120b-a12b | private/nvidia/nemotron-3.5-super-120b-a12b | {"completion_tokens":41,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens":56,"prompt_tokens_details":{"cached_tokens":0},"total_tokens":97} | stop |
| verify | passed | 200 | 41965.384 | mistralai/mistral-large-4-1t-a52b | mistralai/mistral-large-4-1t-a52b | {"completion_tokens":995,"completion_tokens_details":{"reasoning_tokens":942},"prompt_tokens":139,"prompt_tokens_details":{"cached_tokens":0},"total_tokens":1134} | stop |

## Contracts, sources, and reasoning controls

### embed

- Outcome: `passed`; validation: `passed`.
- Documented version: `Nemotron-3.5-Embed-8B-BF16`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b
- API reference: https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference
- Accessed: `2026-12-01`; overview update: `None`; API update: `2026-11-24T21:49:39.466Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/embeddings`.
- Available controls: `{}`.
- Reasoning observed: `{}`.
- Validation findings: `{"data": {"dimensions": 4096, "indices": [0]}, "finish_reason": null, "model_match": true, "observed_model": "nvidia/nemotron-3.5-embed-8b", "reasoning": {}, "status": "passed", "usage": {"prompt_tokens": 9, "total_tokens": 9}, "warnings": []}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [embed.json](mistral_model_responses/embed.json).

### rerank

- Outcome: `passed`; validation: `passed`.
- Documented version: `Nemotron-3.5-Rerank-8B-BF16`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b
- API reference: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference
- Accessed: `2026-12-01`; overview update: `2026-10-20T23:06:40.172Z`; API update: `2026-11-18T15:18:52.303Z`.
- Method/route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.
- Available controls: `{}`.
- Reasoning observed: `{}`.
- Validation findings: `{"data": {"rankings": [{"index": 0, "logit": -1.5811094045639038}, {"index": 1, "logit": -3.439462900161743}]}, "finish_reason": null, "model_match": null, "observed_model": null, "reasoning": {}, "status": "passed", "usage": {"prompt_tokens": 39, "total_tokens": 39}, "warnings": ["response model not supplied"]}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [rerank.json](mistral_model_responses/rerank.json).

### rewrite

- Outcome: `passed`; validation: `passed`.
- Documented version: `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b
- API reference: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference
- Accessed: `2026-12-01`; overview update: `None`; API update: `2026-11-19T19:39:24.245Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_budget": {"default": 16384, "max": 32768, "min": -1}, "reasoning_field": "chat_template_kwargs.enable_thinking", "reasoning_values": [false, true], "structured_output": "overview_only_no_api_reference_field"}`.
- Reasoning observed: `{"message_fields_present": [], "usage_reasoning_tokens": 0}`.
- Validation findings: `{"data": {"text": "The short answer is **parallelism**.\n\nA CPU (Central Processing Unit) is designed to be a \"generalist.\" It is incredibly good at complex logic, branching (if/else statements), and managing the operating system. However, it typically has a few powerful cores (usually 4 to 16) that handle tasks one after another or in small groups.\n\nA GPU (Graphics Processing Unit), on the other hand, is designed to be a \"specialist.\" It was built to handle millions of simple, repetitive calculations simultaneously (like calculating the color of every pixel on a screen).\n\nHere is the breakdown of why that matters for"}, "finish_reason": "length", "model_match": true, "observed_model": "nvidia/nemotron-3.5-lightning-30b-a3b", "reasoning": {"message_fields_present": [], "usage_reasoning_tokens": 0}, "status": "passed", "usage": {"completion_tokens": 128, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens": 46, "prompt_tokens_details": {"cached_tokens": 0}, "total_tokens": 174}, "warnings": []}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [rewrite.json](mistral_model_responses/rewrite.json).

### answer

- Outcome: `passed`; validation: `passed`.
- Documented version: `NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4 (GA)`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b
- API reference: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference
- Accessed: `2026-12-01`; overview update: `2026-10-15T14:13:52.977Z`; API update: `2026-11-30T17:44:12.401Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_field": "reasoning_effort", "reasoning_values": ["none", "low", "high"], "structured_output": "json_schema"}`.
- Reasoning observed: `{"message_fields_present": [], "usage_reasoning_tokens": 0}`.
- Validation findings: `{"data": {"answer": {"abstain": false, "abstain_reason": null, "paragraphs": [], "summary": "A GPU accelerates parallel math."}}, "finish_reason": "stop", "model_match": false, "observed_model": "private/nvidia/nemotron-3.5-super-120b-a12b", "reasoning": {"message_fields_present": [], "usage_reasoning_tokens": 0}, "status": "passed", "usage": {"completion_tokens": 41, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens": 56, "prompt_tokens_details": {"cached_tokens": 0}, "total_tokens": 97}, "warnings": ["response model differs from requested model"]}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [answer.json](mistral_model_responses/answer.json).

### verify

- Outcome: `passed`; validation: `passed`.
- Documented version: `Mistral Large 4 (NVFP4)`.
- Overview: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b
- API reference: https://build.nvidia.com/mistralai/mistral-large-4-1t-a52b/apireference
- Accessed: `2026-12-03`; overview update: `None`; API update: `2026-11-30T17:44:10.879Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_field": "reasoning_effort", "reasoning_values": ["none", "high"], "structured_output": "overview_only_no_api_reference_field"}`.
- Reasoning observed: `{"message_fields_present": ["reasoning_content"], "usage_reasoning_tokens": 942}`.
- Validation findings: `{"data": {"results": [{"claim_index": 0, "reason": "The context directly states that a GPU accelerates parallel math.", "verdict": "supported"}, {"claim_index": 1, "reason": "The context explicitly states it says nothing about document storage.", "verdict": "unsupported"}]}, "finish_reason": "stop", "model_match": true, "observed_model": "mistralai/mistral-large-4-1t-a52b", "reasoning": {"message_fields_present": ["reasoning_content"], "usage_reasoning_tokens": 942}, "status": "passed", "usage": {"completion_tokens": 995, "completion_tokens_details": {"reasoning_tokens": 942}, "prompt_tokens": 139, "prompt_tokens_details": {"cached_tokens": 0}, "total_tokens": 1134}, "warnings": []}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [verify.json](mistral_model_responses/verify.json).

## Answer JSON and source discrepancies

Super VL answer used `response_format.type=json_schema`, `reasoning_effort=none`, and the strict PRD-shaped smoke schema. Its role outcome above states whether returned content parsed and validated. This is one shape sample, not production citation-quality evidence.

Lightning API-reference descriptive text mentions Nano while the exact request schema/example identifies Lightning; the request retained `nvidia/nemotron-3.5-lightning-30b-a3b`. Its overview version is `1.0-preview (08/11/2026)`.

Super VL overview text still says early access while Model Version says GA. This label discrepancy is not treated as withdrawal or an automatic fallback.

Mistral Large 4 overview labels structured output supported, but its API reference declares neither `response_format` nor `json_schema`. Verifier JSON was prompted and manually validated without Markdown-fence stripping, array-to-object conversion, or repair. The schema declares `reasoning_effort` default `high` while descriptive text says omission is served as `none`; this procedure explicitly sent `high`. The documented context window is 262,144 tokens. `max_tokens=2048` includes reasoning and final answer tokens and is a smoke-only overall cap, not a dedicated reasoning budget.

## Offline check output

```text
warning: in the working copy of 'DECISION.md', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'TASKS.md', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'pyproject.toml', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'requirements-dev.lock', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'tests/test_bootstrap_scripts.py', LF will be replaced by CRLF the next time Git touches it

+ 'C:\Users\manda\miniconda3\envs\cv\python.exe' -m ruff check .
All checks passed!
+ 'C:\Users\manda\miniconda3\envs\cv\python.exe' -m pytest -q
........................................................................ [ 66%]
....................................                                     [100%]
108 passed in 5.22s
+ git diff --check
Offline checks passed; no hosted model procedure was invoked.


```

## Offline replay output

```text
embed: passed
rerank: passed
rewrite: passed
answer: passed
verify: passed
Offline replay passed; five roles; zero hosted calls.


```

## SHA-256 inventory

| Artifact | SHA-256 |
| --- | --- |
| `mistral_model_responses/embed.json` | `ccce64c049a874e0ae37f68e86396a1d6185deb96679e57f747d43590beadb98` |
| `mistral_model_responses/rerank.json` | `b103456eadf9320554ba8b946b8d35b819e8e6e96f69b650c5882b03cf32a652` |
| `mistral_model_responses/rewrite.json` | `2ea2b8f0c2cab307afe53e11aefc470d29fa0f1bac894bfe787e69406ef01eec` |
| `mistral_model_responses/answer.json` | `d7d4a1f42b05add873a2a6afabd53be52e90d1c5a3d629428eff31dec71c8447` |
| `mistral_model_responses/verify.json` | `81c7c358bf9c4deab8e65ec30e7646c67ef35a5b393d3dd1d3617cfeb295f3e9` |

## Secret/header review and limitations

Artifacts were reloaded and checked for configured secrets after recursive redaction. Only transport-allowlisted response headers were eligible for persistence; request headers and environment were never included.

Smoke numeric values are not production configuration or PRD-derived latency SLOs. Tiny fixture vectors do not establish native dimensions. One live sample does not establish quality, score calibration, capacity, token limits, production concurrency, endpoint terms, privacy terms, or D-P0-02 resolution. Failed and not-attempted roles block P0-T04 completion pending primary evidence or separately authorized fallback evidence.
