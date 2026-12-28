# Frozen P0 configuration (P0-T08, 2026-12-14)

All values trace to committed proof or an accepted PRD requirement. Loaders:
`apps/api/model_config.py` (`load_models`, `load_retrieval`) strictly validate
`config/models.yaml` / `config/retrieval.yaml` and cross-check them against the
measured constants in `apps/api/nim_gateway/capabilities.py`.

## Vector store

- **Qdrant** (default per PRD §5). Measured embed dimension **4096** (14/14 live
  responses, P0-T05) exceeds pgvector `vector` (2000) and `halfvec` (4000), so the
  allowed pgvector simplification is not taken. Evidence: `proof/P0/t05_run4/model_limits.md`.

## Hosted roles (all observed HTTP 200, P0-T04/T05/T06; verify re-observed 2026-12-19 stage-1 probe)

| Role | Model | URL | Request controls | Fallback |
| --- | --- | --- | --- | --- |
| rewrite | nvidia/nemotron-3.5-lightning-30b-a3b | integrate.api.nvidia.com/v1/chat/completions | temp 0.1, max_tokens 128, enable_thinking false | — |
| embed | nvidia/nemotron-3.5-embed-8b | integrate.api.nvidia.com/v1/embeddings | input_type, modality, encoding_format float, truncate NONE | — |
| rerank | nvidia/nemotron-3.5-rerank-8b | ai.api.nvidia.com/v1/retrieval/.../reranking | truncate NONE | — |
| answer | nvidia/nemotron-3.5-super-vl-120b-a12b | integrate.api.nvidia.com/v1/chat/completions | temp 0, max_tokens 512, reasoning_effort none | llama-3.3-nemotron-super-49b-v1.5 on 404/410 |
| verify | nvidia/nemotron-3.5-lightning-30b-a3b (switched 2026-12-22 from qwen/qwen4-35b-a3b per measured verify latency, D-P5-04; before that 2026-12-19 from z-ai/glm-5.3-flash, D-P4-02; source build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b accessed 2026-12-01; probe proof/P5/verify_lightning_probe.json) | integrate.api.nvidia.com/v1/chat/completions | max_tokens 2048, enable_thinking false (API default true; reasoning tokens count against max_tokens; verifier JSON stays prompted and manually validated) | qwen/qwen4-35b-a3b on timeout/429 |

## Measured limits

- Embed: dimension 4096; batch ≥32; per-input hard cap **65,536 chars** (HTTP 400
  above); ≥10,241 tokens accepted (10,240-token hypothesis contradicted);
  `truncate=END` unmeasured. **Safe chunk max: 60,000 chars/input** (margin below
  cap) counted with pinned tokenizer
  `nvidia/Nemotron-3.5-Embed-8B-BF16@bb53a521…` (local-only).
- Rerank: capacity ≥31 candidates; observed logits −4.1254…−0.6472; 30→8 pipeline
  fits directly. Evidence: `proof/P0/t05_run4/`.
- Quota: 6.949 RPM measured pacing-bound, zero 429s, no provider ratelimit/credit
  headers; "40 RPM / 1,000 credits" unconfirmed. Gateway: token bucket 40/min,
  backoff 0.5→8 s + jitter, retry-after wins, breaker 10 failures/30 s, live calls
  serial ≥1.6 s apart, ≤31 per authorized procedure. Evidence: `proof/P0/t06_burst/`.

## Privacy

`config/privacy.yaml`: confidential hosted indexing **blocked** (no express
no-retention/no-training clause for API inputs); enforced by
`apps/api/privacy.py`. Terms/quota sources: `docs/provider_terms.md`.

## Local parse stack

WSL2 + pinned vLLM stack per `proof/P0/gpu_stack.md`; three reviewed samples
(`proof/P0/parse_*.json`, `overlay_*.png`, `parse_review.md`).
