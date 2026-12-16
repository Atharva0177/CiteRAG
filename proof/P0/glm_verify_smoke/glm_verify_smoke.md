# P0-T08 GLM-5.3-Flash verify live smoke

Generated: `2026-12-14T12:32:40.733Z`
Git SHA: `03bed2f7f740725a3f20e12c3108e601ba51c396` (dirty: True)
Python: `3.12.15`; platform: `Windows 11`; httpx: `0.28.1`

Single authorized hosted call (user authorization 2026-12-14) for the verify role only, to satisfy D-P0-02 live-availability evidence before freezing `config/models.yaml`.

Command:

```bash
CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python storage/tmp_glm_smoke.py
```

- Role: `verify`; requested model: `z-ai/glm-5.3-flash`
- Route: `POST https://integrate.api.nvidia.com/v1/chat/completions`
- Outcome: `passed`; HTTP `200`; latency `291126.791` ms; attempts `2` (frozen retry policy: 4 max, 0.5->8 s backoff, jitter 0.25, retry-after wins)
- Validation: `{'status': 'passed', 'observed_model': 'z-ai/glm-5.3-flash', 'model_match': True, 'warnings': [], 'usage': {'prompt_tokens': 135, 'completion_tokens': 61, 'total_tokens': 196, 'prompt_tokens_details': {'cached_tokens': 0}, 'completion_tokens_details': {'reasoning_tokens': 5}}, 'finish_reason': 'stop', 'reasoning': {'message_fields_present': ['reasoning_content'], 'usage_reasoning_tokens': 5}, 'data': {'results': [{'claim_index': 0, 'verdict': 'supported', 'reason': 'The context explicitly states a GPU accelerates parallel math.'}, {'claim_index': 1, 'verdict': 'unsupported', 'reason': 'The context says nothing about document storage, so this claim cannot be verified.'}]}}`
- Fallback: `{'triggered': False, 'fallback_model': None, 'reason': None, 'executed': False}`
- Artifact: `glm_verify_smoke/verify.json` SHA-256 `ad150e29e123b7518f8e15abd12ab458de3a2381dee5ab9c32d31882cbc50879`
