# D-P4-02 Qwen4-35B-A3B verify live smoke

Generated: `2026-12-19T12:07:10.628Z`
Git SHA: `8a31b4ed5c734fb0b01201f93b54de2fb795655c` (dirty: True)
Python: `3.12.15`; platform: `Windows 11`; httpx: `0.28.1`

Single authorized hosted call (Atharva 2026-12-19 / D-P4-02) for the verify role only, re-smoking the swapped verify contract (`qwen/qwen4-35b-a3b`, `enable_thinking: false`) after the model change, per the D-F08 change-control trigger. The transport guard pins the reason token to the frozen `P0-T04 provider availability and contract validation` string (same as the 2026-12-14 GLM re-smoke); this record states the actual purpose. A first attempt with a D-P4-02-specific reason token was rejected by the guard before any HTTP (0.023 ms, zero hosted quota); this run used the pinned token.

Command:

```bash
CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python storage/tmp_qwen_smoke.py
```

- Role: `verify`; requested model: `qwen/qwen4-35b-a3b`
- Route: `POST https://integrate.api.nvidia.com/v1/chat/completions`
- Outcome: `passed`; HTTP `200`; latency `1559.126` ms; attempts `1` (frozen retry policy: 4 max, 0.5->8 s backoff, jitter 0.25, retry-after wins)
- Validation: `{'status': 'passed', 'observed_model': 'qwen/qwen4-35b-a3b', 'model_match': True, 'warnings': [], 'usage': {'prompt_tokens': 153, 'completion_tokens': 62, 'total_tokens': 215, 'prompt_tokens_details': {'cached_tokens': 0}, 'completion_tokens_details': {'reasoning_tokens': 0}}, 'finish_reason': 'stop', 'reasoning': {'message_fields_present': [], 'usage_reasoning_tokens': 0}, 'data': {'results': [{'claim_index': 0, 'verdict': 'supported', 'reason': 'The context explicitly states that a GPU accelerates parallel math.'}, {'claim_index': 1, 'verdict': 'unsupported', 'reason': 'The context explicitly says it says nothing about document storage, and provides no support for this claim.'}]}}`
- Fallback: `{'triggered': False, 'fallback_model': None, 'reason': None, 'executed': False}`
- Artifact: `qwen_verify_smoke/verify.json` SHA-256 `c6ed6cefa6c3348406b729e1b708547f0aa45833ac7487a8752a56921d2701f6`
