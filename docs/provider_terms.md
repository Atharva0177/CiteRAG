# Hosted provider terms, quotas, and privacy posture (P0-T07)

Access date for all sources below: **2026-12-14**. Written terms are quoted/paraphrased from the
linked official pages; observed behavior comes from the P0-T04 smoke, P0-T05 probe runs, and
P0-T06 60-call burst in `proof/P0/`.

## 1. Authoritative sources

| Topic | URL | Accessed |
| --- | --- | --- |
| NVIDIA Developer terms governing the Technology (APIs) | https://developer.nvidia.com/legal/terms | 2026-12-14 |
| NVIDIA Privacy Policy | https://www.nvidia.com/en-us/about-nvidia/privacy-policy/ | 2026-12-14 |
| Privacy choices / privacy center | https://www.nvidia.com/en-us/about-nvidia/privacy-center/ | 2026-12-14 |
| NIM API docs landing | https://docs.api.nvidia.com/ | 2026-12-14 |
| NIM reference index (model endpoints) | https://docs.api.nvidia.com/nim/reference | 2026-12-14 |
| NIM retrieval (embed/rerank) reference | https://docs.api.nvidia.com/nim/reference/retrieval-apis.md | 2026-12-14 |
| Model cards: embed / rerank / super-vl / lightning | https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/modelcard , https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/modelcard , https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/modelcard , https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/modelcard | 2026-12-14 |
| NGC containers (self-hosted fallback source) | https://catalog.ngc.nvidia.com/orgs/nim/nvidia/models/nemotron-3.5-lightning | 2026-12-14 |

## 2. Written terms (what NVIDIA says)

- **Governing agreement.** Hosted NIM APIs are "the Technology" under
  [developer.nvidia.com/legal/terms](https://developer.nvidia.com/legal/terms). §6/§14 grant
  NVIDIA rights to collect data and "improve NVIDIA products or services"; §6 treats submissions
  as "User Content" that "does not include any controlled or sensitive data". **No clause
  expressly excludes API inputs from retention or training.**
- **Pre-release warning.** §8: a pre-release offering "is not intended, and should not be used,
  in production or business-critical systems".
- **Change/deprecation.** §2: NVIDIA may "change, discontinue, or deprecate" the Technology at
  any time without prior notice; §15 allows suspension/termination at NVIDIA's discretion.
- **Quotas.** §5(n) prohibits using the Technology "to avoid incurring fees or exceeding use
  limits or quotas"; §7: standard charges apply after promotional offerings end. **No written
  RPM/credit numbers were found on official pages.**
- **Privacy policy.** The general NVIDIA privacy policy does not contain an API-input clause;
  it covers account/personal data and public-space AV/AI data. API-input retention is governed
  by the developer terms above, which are silent => treated as unsafe for confidential data.

## 3. Observed behavior (P0 evidence, this repo)

| Observation | Evidence |
| --- | --- |
| All five roles reachable, HTTP 200 on every attempted call (P0-T04 smoke, P0-T05 runs 1-4, P0-T06 burst) | `proof/P0/t06_burst/quota_ledger.csv` (60/60 passed) |
| No `x-ratelimit-*` / `retry-after` / credit headers returned by the provider | same ledger (empty header column) |
| 6.949 RPM sustained with zero 429s (pacing-bound, not provider-bound) | `proof/P0/t06_burst/burst_report.md` |
| 40 RPM / 1,000-credit figures remain **unconfirmed third-party claims** | PRD §11; no official source found 2026-12-14 |
| Embed hard cap 65,536 chars/input; token ceiling ≥10,241; rerank capacity ≥31 | `proof/P0/t05_run4/model_limits.md` |

## 4. Endpoint status per role (2026-12-14; verify row updated 2026-12-19)

| Role | Model | Status |
| --- | --- | --- |
| rewrite | nvidia/nemotron-3.5-lightning-30b-a3b | available (observed 200; docs.api reference exists) |
| embed | nvidia/nemotron-3.5-embed-8b | available (observed 200; modelcard live) |
| rerank | nvidia/nemotron-3.5-rerank-8b | available (observed 200; modelcard live) |
| answer | nvidia/nemotron-3.5-super-vl-120b-a12b | available (observed 200); fallback llama-3.3-nemotron-super-49b-v1.5 retained for 404/410 |
| verify | nvidia/nemotron-3.5-lightning-30b-a3b (hosted catalog id; same model as the rewrite role) | switched 2026-12-22 from qwen/qwen4-35b-a3b (qwen measured p50 19.5 s / p95 53.4 s / max 88.9 s over 84 batched verify calls, eval_runs row 21, latency p95 gate FAIL; Lightning probe with the real verify prompt: 3.49 s thinking-off vs 16.78 s without, schema-PASS, verdicts matched — `proof/P5/verify_lightning_probe.json`, D-P5-04). Lineage: 2026-12-19 from z-ai/glm-5.3-flash (GLM measured verify latency: 526.8 s at high, 4×180 s read timeouts at low — D-P4-01/D-P4-02); GLM live smoke 2026-12-14 remained HTTP 200 (`proof/P0/glm_verify_smoke/`); Qwen stage-1 probe 2026-12-19 authorized: HTTP 200, 1.2 s, schema-PASS (`proof/P4/verify_probe_qwen_stage1.json`). Fallback qwen/qwen4-35b-a3b (former primary) for timeout/429 |

No early-access/withdrawal notices were visible on the model cards accessed 2026-12-14; §2/§15
mean availability can change without notice, so the named fallbacks in
`apps/api/nim_gateway/gateway.py` remain required.

## 5. Privacy ruling

Because API inputs have **no express no-retention/no-training guarantee**, hosted free-tier
processing is **not acceptable for confidential documents**. Enforced policy:
`config/privacy.yaml` (`confidential_indexing: blocked`) + `apps/api/privacy.py`
(`assert_hosted_allowed`). Uncertain terms are flagged as unsafe, never implied safe. README
carries the warning. See `proof/P0/privacy_checklist.md`.
