"""P1-T02 ingest gate: confidential collections never reach a hosted endpoint.

`plan_ingestion` runs BEFORE any chunk leaves the machine (D-F10). It raises
PrivacyPolicyError for confidential collections; only after it passes may a
later task hand content to the hosted gateway. No hosted call exists here.
"""

from __future__ import annotations

from pathlib import Path

from apps.api.privacy import PrivacyPolicy, PrivacyPolicyError, load_privacy_policy


def plan_ingestion(*, confidential: bool, policy_path: str | Path | None = None) -> PrivacyPolicy:
    """Return the policy if hosted indexing is allowed; raise before any hosted call."""

    policy = load_privacy_policy(policy_path) if policy_path else load_privacy_policy()
    policy.assert_hosted_allowed(confidential=confidential)
    return policy


__all__ = ["plan_ingestion", "PrivacyPolicyError"]
