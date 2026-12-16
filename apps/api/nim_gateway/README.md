# Hosted NIM gateway (P0-T04)

All routine use is synthetic offline replay. Tests retain the repository socket blocker and never require `NVIDIA_API_KEY`.

## Offline replay

From repository root:

```bash
conda run -n cv python -m apps.api.smoke_models
```

Expected final line: `Offline replay passed; five roles; zero hosted calls.`

## Authorized P0 live smoke

The only authorized live reason is `P0-T04 provider availability and contract validation`. The procedure makes at most five serial primary calls, with no retries and no fallback calls. Do not use it for embedding limits, quality, quota, burst, or terms probes.

1. Complete `scripts/check.py` and replay before enabling live environment flags; routine checks reject live opt-in.
2. Create ignored `storage/p0-t04-live.yaml` with:

   ```yaml
   environment: development
   fixtures_only: false
   development_user_id: dev-local
   log_level: INFO
   ```

3. Set `NVIDIA_API_KEY` locally in the environment used for the command. Never paste it into chat, source, command arguments, logs, or proof. Check presence without printing it:

   ```bash
   conda run -n cv python -c "import os; print('NVIDIA_API_KEY present:', bool(os.environ.get('NVIDIA_API_KEY')))"
   ```

4. From Bash at repository root, run exactly:

   ```bash
   CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml
   ```

The command refuses tracked settings, missing credentials, wrong reason, or missing successful offline/replay logs. It stops later calls on 401, 403, or 429 and exits nonzero for any failed or unattempted role. Live outputs go only to `proof/P0/model_responses/` and `proof/P0/hosted_smoke.md`.

No fallback request is authorized. If a primary fails or a fallback trigger is recorded, stop and request separate authorization. Do not rerun after any provider request without new authorization.
