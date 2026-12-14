# P0-T07 proof — privacy checklist

Date: 2026-12-14. Sources: `docs/provider_terms.md` (URLs + access dates).

- [x] Official terms captured with URLs and access dates (developer.nvidia.com/legal/terms,
      NVIDIA privacy policy, privacy center, NIM docs, model cards) — `docs/provider_terms.md` §1.
- [x] Written terms distinguished from observed behavior — `docs/provider_terms.md` §2 vs §3.
- [x] API-input retention/training: **no express exclusion found** => confidential hosted
      indexing prohibited; enforced in `config/privacy.yaml` + `apps/api/privacy.py`
      (`PrivacyPolicy.assert_hosted_allowed` raises for confidential collections).
- [x] Endpoint status per role recorded from observed 200s + live model cards
      (`proof/P0/provider_terms.md` §endpoint status).
- [x] Quota claims: "40 RPM / 1,000 credits" marked unconfirmed third-party; observed 6.949 RPM
      pacing-bound, no ratelimit headers returned.
- [x] README privacy warning added (confidential documents must not be indexed on hosted tier).
- [x] Secrets: API key from env only; redaction in transport/ledger (`apps/api/observability.py`,
      `rate_limit.py`); secret scans in `scripts/check.py` green.
- [x] Uncertain terms flagged as unsafe, not implied safe — ruling in `proof/P0/provider_terms.md`.
