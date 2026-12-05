# P0-T04 hosted model smoke

Generated: `2026-12-03T05:04:19.882Z`
Git SHA: `df3a87b529abc78e2c7dc8918dda7f4421357531`
Working tree dirty: `True`
Python: `3.12.15`; platform: `Windows 11`

## Commands

Offline checks:

```bash
set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/t04_offline_check.log
```

Offline replay:

```bash
set -o pipefail; conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/t04_replay.log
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
| embed | passed | 200 | 3961.123 | nvidia/nemotron-3.5-embed-8b | nvidia/nemotron-3.5-embed-8b | {"prompt_tokens":9,"total_tokens":9} | not supplied |
| rerank | passed | 200 | 866.612 | nvidia/nemotron-3.5-rerank-8b | not supplied | {"prompt_tokens":39,"total_tokens":39} | not supplied |
| rewrite | passed | 200 | 1230.204 | nvidia/nemotron-3.5-lightning-30b-a3b | nvidia/nemotron-3.5-lightning-30b-a3b | {"completion_tokens":128,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens":46,"prompt_tokens_details":{"cached_tokens":0},"total_tokens":174} | length |
| answer | passed | 200 | 674.554 | nvidia/nemotron-3.5-super-vl-120b-a12b | private/nvidia/nemotron-3.5-super-120b-a12b | {"completion_tokens":38,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens":56,"prompt_tokens_details":{"cached_tokens":0},"total_tokens":94} | stop |
| verify | failed | 200 | 3901.868 | nvidia/nemotron-3-ultra-550b-a55b | not supplied | not supplied | not supplied |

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
- Sanitized artifact: [embed.json](model_responses/embed.json).

### rerank

- Outcome: `passed`; validation: `passed`.
- Documented version: `Nemotron-3.5-Rerank-8B-BF16`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b
- API reference: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference
- Accessed: `2026-12-01`; overview update: `2026-10-20T23:06:40.172Z`; API update: `2026-11-18T15:18:52.303Z`.
- Method/route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.
- Available controls: `{}`.
- Reasoning observed: `{}`.
- Validation findings: `{"data": {"rankings": [{"index": 0, "logit": -1.5807113647460938}, {"index": 1, "logit": -3.43809175491333}]}, "finish_reason": null, "model_match": null, "observed_model": null, "reasoning": {}, "status": "passed", "usage": {"prompt_tokens": 39, "total_tokens": 39}, "warnings": ["response model not supplied"]}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [rerank.json](model_responses/rerank.json).

### rewrite

- Outcome: `passed`; validation: `passed`.
- Documented version: `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b
- API reference: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference
- Accessed: `2026-12-01`; overview update: `None`; API update: `2026-11-19T19:39:24.245Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_budget": {"default": 16384, "max": 32768, "min": -1}, "reasoning_field": "chat_template_kwargs.enable_thinking", "reasoning_values": [false, true], "structured_output": "overview_only_no_api_reference_field"}`.
- Reasoning observed: `{"message_fields_present": [], "usage_reasoning_tokens": 0}`.
- Validation findings: `{"data": {"text": "The short answer is **parallelism**.\n\nA CPU (Central Processing Unit) is designed to be a \"generalist.\" It is incredibly good at complex logic, branching (if/else statements), and managing the operating system. However, it typically has a small number of powerful cores (usually 4 to 16).\n\nA GPU (Graphics Processing Unit) is designed to be a \"specialist.\" It was built to perform the same simple math millions of times per second to render images. Because of this, a modern GPU has thousands of smaller, simpler cores.\n\nHere is the breakdown of why that matters for matrices:\n\n### 1"}, "finish_reason": "length", "model_match": true, "observed_model": "nvidia/nemotron-3.5-lightning-30b-a3b", "reasoning": {"message_fields_present": [], "usage_reasoning_tokens": 0}, "status": "passed", "usage": {"completion_tokens": 128, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens": 46, "prompt_tokens_details": {"cached_tokens": 0}, "total_tokens": 174}, "warnings": []}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [rewrite.json](model_responses/rewrite.json).

### answer

- Outcome: `passed`; validation: `passed`.
- Documented version: `NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4 (GA)`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b
- API reference: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference
- Accessed: `2026-12-01`; overview update: `2026-10-15T14:13:52.977Z`; API update: `2026-11-30T17:44:12.401Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_field": "reasoning_effort", "reasoning_values": ["none", "low", "high"], "structured_output": "json_schema"}`.
- Reasoning observed: `{"message_fields_present": [], "usage_reasoning_tokens": 0}`.
- Validation findings: `{"data": {"answer": {"abstain": false, "abstain_reason": null, "paragraphs": [], "summary": "A GPU accelerates parallel math."}}, "finish_reason": "stop", "model_match": false, "observed_model": "private/nvidia/nemotron-3.5-super-120b-a12b", "reasoning": {"message_fields_present": [], "usage_reasoning_tokens": 0}, "status": "passed", "usage": {"completion_tokens": 38, "completion_tokens_details": {"reasoning_tokens": 0}, "prompt_tokens": 56, "prompt_tokens_details": {"cached_tokens": 0}, "total_tokens": 94}, "warnings": ["response model differs from requested model"]}`.
- Error: `null`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [answer.json](model_responses/answer.json).

### verify

- Outcome: `failed`; validation: `failed`.
- Documented version: `NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4`.
- Overview: https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b
- API reference: https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference
- Accessed: `2026-12-01`; overview update: `2026-06-04T11:22:41.002Z`; API update: `2026-11-24T11:13:40.560Z`.
- Method/route: `POST https://integrate.api.nvidia.com/v1/chat/completions`.
- Available controls: `{"reasoning_field": "reasoning_effort", "reasoning_values": ["none", "medium", "high"], "structured_output": null}`.
- Reasoning observed: `{}`.
- Validation findings: `{"model_match": null, "observed_model": null, "status": "failed", "warnings": []}`.
- Error: `{"kind": "schema_mismatch", "message": "verifier root must be an object"}`.
- Fallback: `{"executed": false, "fallback_model": null, "reason": null, "triggered": false}`.
- Sanitized artifact: [verify.json](model_responses/verify.json).

## Answer JSON and source discrepancies

Super VL answer used `response_format.type=json_schema`, `reasoning_effort=none`, and the strict PRD-shaped smoke schema. Its role outcome above states whether returned content parsed and validated. This is one shape sample, not production citation-quality evidence.

Lightning API-reference descriptive text mentions Nano while the exact request schema/example identifies Lightning; the request retained `nvidia/nemotron-3.5-lightning-30b-a3b`. Its overview version is `1.0-preview (08/11/2026)`.

Super VL overview text still says early access while Model Version says GA. This label discrepancy is not treated as withdrawal or an automatic fallback.

Ultra structured output is documented unsupported; verifier JSON was prompted and manually parsed without Markdown-fence stripping or repair. `max_tokens=2048` is an overall completion cap, not a dedicated reasoning-budget field.

## Offline check output

```text
warning: in the working copy of 'TASKS.md', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'pyproject.toml', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'requirements-dev.lock', LF will be replaced by CRLF the next time Git touches it
warning: in the working copy of 'tests/test_bootstrap_scripts.py', LF will be replaced by CRLF the next time Git touches it

+ 'C:\Users\manda\miniconda3\envs\cv\python.exe' -m ruff check .
All checks passed!
+ 'C:\Users\manda\miniconda3\envs\cv\python.exe' -m pytest -q
........................................................................ [ 72%]
...........................                                              [100%]
99 passed in 3.05s
+ git diff --check
Offline checks passed; no hosted model procedure was invoked.


Supplemental Conda pip check; known unrelated framequery-api conflicts preserved:
ERROR conda.cli.main_run:execute(127): `conda run python -m pip check` failed. (See above for error)
framequery-api 0.1.0 has requirement fastapi==0.143.5, but you have fastapi 0.115.14.
framequery-api 0.1.0 has requirement uvicorn[standard]==0.54.0, but you have uvicorn 0.27.1.

Supplemental pip check exit code: 1; no HTTPX/AnyIO conflict reported.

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
| `model_responses/embed.json` | `e4202e7f7314d32696be76e8dae537830e7a90c12e9966cfe4e965c6232f4967` |
| `model_responses/rerank.json` | `fb44d57a03453e7d1c2912f9213750c234b27e74a0db5723dec2b623ad7f8481` |
| `model_responses/rewrite.json` | `c758c1b034e617eef02f8e8fc3ba7da35be226fe3dbe6b5238482fce9fbee982` |
| `model_responses/answer.json` | `f7f242b4e31496903e685e3eb5acf28394196f89386a5dd4a8dcd8939903ca58` |
| `model_responses/verify.json` | `365e2601e69105d4e3d7d27535ab9529da4dd79b2568439df15079e8f0ccd679` |

## Secret/header review and limitations

Artifacts were reloaded and checked for configured secrets after recursive redaction. Only transport-allowlisted response headers were eligible for persistence; request headers and environment were never included.

Smoke numeric values are not production configuration or PRD-derived latency SLOs. Tiny fixture vectors do not establish native dimensions. One live sample does not establish quality, score calibration, capacity, token limits, production concurrency, endpoint terms, privacy terms, or D-P0-02 resolution. Failed and not-attempted roles block P0-T04 completion pending primary evidence or separately authorized fallback evidence.
