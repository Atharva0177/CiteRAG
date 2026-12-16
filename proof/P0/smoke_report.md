# P0 consolidated smoke report (P0-T08, 2026-12-14)

Single index of all P0 evidence. Frozen config: `config/models.yaml`, `config/retrieval.yaml`,
`docs/configuration.md`. Decisions resolved in DECISION.md (D-P0-01…06).

## Local GPU parse stack (P0-T02/T03, D-P0-01)

- `proof/P0/gpu_stack.md`, `proof/P0/gpu_smoke.log`, `proof/P0/gpu_verification_2026-11-27/`
- Three reviewed samples: `parse_digital.json` + `overlay_digital.png`,
  `parse_scanned.json` + `overlay_scanned.png`, `parse_table.json` + `overlay_table.png`,
  human review in `parse_review.md`.

## Hosted role smoke (P0-T04, D-P0-02)

- All five roles HTTP 200, strict validation passed: `mistral_hosted_smoke.md`,
  `mistral_model_responses/`, `mistral_live_verification.log`, `verify_hosted_smoke.py`.
- Original Ultra-era artifacts retained immutable: `hosted_smoke.md`, `model_responses/`.

## Embed/rerank contracts + multilingual probe (P0-T05, D-P0-03/04/05)

- 4096 dims on 14/14 live embed responses; batch ≥32; 65,536-char hard cap;
  ≥10,241 tokens accepted (10,240 hypothesis contradicted); hosted delta 0;
  rerank capacity ≥31; logits −4.1254…−0.6472; EN/HI/MR probe all-correct (preliminary).
- Runs: `proof/P0/` (run 1), `t05_run2/` (run 2), `t05_run3/` (calibration-guard stop),
  `t05_run4/` (slots 10–31 complete); logs `t05_live_run*.log`, `t05_live_verification*.log`;
  verifier `verify_p0_t05.py`; limits table `model_limits.md`; probe `t05_run4/multilingual_probe.md`.
- Offline: `t05_offline_check.log`, `t05_fixture_replay.log`, fixtures `tests/fixtures/nim/embed_rerank/`.

## Quota/resilience burst (P0-T06, D-P0-06)

- 60/60 HTTP 200, 12 per role, 0 retries, breaker closed, 6.949 RPM pacing-bound;
  no provider ratelimit/credit headers: `t06_burst/quota_ledger.csv`, `t06_burst/burst_report.md`,
  `t06_live_burst.log`. Offline backoff/circuit fixtures: `tests/fixtures/nim/errors/`.

## Terms/privacy (P0-T07, D-P0-06/D-F10)

- `provider_terms.md`, `privacy_checklist.md`, sources `docs/provider_terms.md` (accessed 2026-12-14);
  confidential hosted indexing blocked: `config/privacy.yaml` + `apps/api/privacy.py`.

## Frozen config + verify re-smoke (P0-T08, D-P0-01…06 resolved 2026-12-14)

- Frozen: `config/models.yaml` (Qdrant/4096, six roles, gateway controls, privacy block),
  `config/retrieval.yaml` (30→8, batch 32, safe 60,000 of 65,536 chars), loader
  `apps/api/model_config.py`, docs `docs/configuration.md`; tests `tests/test_p0_t08_config.py`.
- Verify model switch per Atharva 2026-12-14 (Mistral Large 4 deprecating):
  `moonshotai/kimi-k3.1-pro` → one 503 Overloaded, replaced same day by `z-ai/glm-5.3-flash`
  (hosted catalog id via `GET /v1/models`; build slug `glm-5-3-flash`). Authorized live re-smoke:
  HTTP 200, exact observed-model match, `finish_reason=stop`, 2 attempts under the frozen retry
  policy, fallback not triggered — `glm_verify_smoke/verify.json`, `glm_verify_smoke/glm_verify_smoke.md`.
- D-P0-01…06 resolutions recorded in `DECISION.md`.

## Unresolved values carried forward (explicit, not guessed)

- Numeric RPM ceiling and credit-per-call consumption (no official figures; burst did not
  stress the limit).
- Exact token ceiling (>10,241) and `truncate=END` behavior (char cap binds first).
- Full multilingual quality evaluation (P5).
