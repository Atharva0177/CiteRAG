"""P0-T07 offline tests: privacy policy loading/enforcement and terms documentation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from apps.api.privacy import PrivacyPolicyError, load_privacy_policy

ROOT = Path(__file__).resolve().parents[1]


def test_committed_privacy_policy_loads_and_blocks_confidential() -> None:
    policy = load_privacy_policy(ROOT / "config/privacy.yaml")
    assert policy.confidential_indexing_blocked is True
    assert policy.confidential_flag == "confidential"
    assert policy.sources, "policy must cite sources with access dates"
    with pytest.raises(PrivacyPolicyError, match="blocked"):
        policy.assert_hosted_allowed(confidential=True)
    policy.assert_hosted_allowed(confidential=False)


def test_policy_rejects_unsafe_or_malformed(tmp_path) -> None:
    base = yaml.safe_load((ROOT / "config/privacy.yaml").read_text(encoding="utf-8"))

    def write(mutate) -> Path:
        raw = yaml.safe_load(yaml.safe_dump(base))
        mutate(raw)
        path = tmp_path / "privacy.yaml"
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        return path

    with pytest.raises(PrivacyPolicyError, match="confidential_indexing"):
        load_privacy_policy(write(lambda r: r["hosted_free_tier"].__setitem__("confidential_indexing", False)))
    with pytest.raises(PrivacyPolicyError, match="Unknown"):
        load_privacy_policy(write(lambda r: r.__setitem__("backdoor", True)))
    with pytest.raises(PrivacyPolicyError):
        load_privacy_policy(tmp_path / "missing.yaml")


def test_readme_carries_privacy_warning() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Never index confidential documents" in text
    assert "docs/provider_terms.md" in text


def test_terms_doc_has_sources_with_access_dates() -> None:
    text = (ROOT / "docs/provider_terms.md").read_text(encoding="utf-8")
    assert "2026-12-14" in text
    for url in (
        "https://developer.nvidia.com/legal/terms",
        "https://www.nvidia.com/en-us/about-nvidia/privacy-policy/",
        "https://docs.api.nvidia.com/",
    ):
        assert url in text
    assert "unconfirmed" in text  # 40 RPM / 1,000 credits not asserted as fact


def test_proof_files_exist() -> None:
    assert (ROOT / "proof/P0/provider_terms.md").read_text(encoding="utf-8")
    assert (ROOT / "proof/P0/privacy_checklist.md").read_text(encoding="utf-8")
