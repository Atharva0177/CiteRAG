# P0-T07 proof — provider terms, quotas, endpoint status

Access date for all external sources: **2026-12-14**. Full source table and quotes:
`docs/provider_terms.md`.

## Written terms (official sources)

- Governing agreement: https://developer.nvidia.com/legal/terms (accessed 2026-12-14)
  - §6/§14: API inputs are "User Content"; NVIDIA may collect data and improve products/services.
    No express clause excludes API inputs from retention or training.
  - §8: pre-release offerings must not be used in production/business-critical systems.
  - §2/§15: Technology may be changed/discontinued/suspended at NVIDIA's discretion.
  - §5(n)/§7: use limits/quotas exist; no public numeric RPM/credit figures found.
- Privacy policy: https://www.nvidia.com/en-us/about-nvidia/privacy-policy/ (accessed 2026-12-14)
  - No API-input retention clause; covers account/personal and public-space AV/AI data.
- NIM docs: https://docs.api.nvidia.com/ and /nim/reference (accessed 2026-12-14)
  - Model/endpoint reference only; no rate-limit or quota numbers published.

## Observed behavior (this repo, P0 evidence)

- Endpoint status: all five roles HTTP 200 on every attempt across P0-T04 smoke, P0-T05 runs
  1–4 (40 calls), P0-T06 burst (60 calls) — see `proof/P0/t06_burst/quota_ledger.csv`.
- Provider returned no `x-ratelimit-*`, `retry-after`, or credit headers (ledger header column
  empty on all 60 calls).
- P0-T06 burst: 60/60 passed, 0 retries, 6.949 RPM measured over 518 s — pacing-bound;
  the third-party "40 RPM / 1,000 credits" figures remain **unconfirmed** (PRD §11).
- P0-T05: embed 65,536-char/input hard cap, token ceiling ≥10,241, rerank capacity ≥31,
  4096-dim embeddings — `proof/P0/t05_run4/model_limits.md`.

## Ruling

- Hosted free tier is **not** acceptable for confidential documents (no express
  no-retention/no-training guarantee for API inputs) => `config/privacy.yaml` blocks
  confidential hosted indexing; enforced by `apps/api/privacy.py`.
- Named fallbacks retained because availability can change without notice (terms §2/§15):
  answer 404/410 -> llama-3.3-nemotron-super-49b-v1.5; verify timeout/429 ->
  nemotron-3.5-lightning-30b-a3b (`apps/api/nim_gateway/gateway.py`).
- Unresolved: numeric RPM ceiling and credit consumption (no official figures; P0-T06 burst did
  not stress the limit). Recorded for P0-T08.
