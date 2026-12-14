"""Load and enforce config/privacy.yaml: confidential collections never use hosted endpoints."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PRIVACY_PATH = Path("config/privacy.yaml")


class PrivacyPolicyError(ValueError):
    """Raised when config/privacy.yaml is missing, malformed, or unsafe."""


@dataclass(frozen=True)
class PrivacyPolicy:
    confidential_indexing_blocked: bool
    confidential_flag: str
    sources: tuple[dict[str, str], ...]

    def assert_hosted_allowed(self, *, confidential: bool) -> None:
        if confidential and self.confidential_indexing_blocked:
            raise PrivacyPolicyError(
                "Confidential collection is blocked from hosted indexing until a local model path exists"
            )


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PrivacyPolicyError(f"{label} must be a non-empty string")
    return value.strip()


def load_privacy_policy(path: str | Path = DEFAULT_PRIVACY_PATH) -> PrivacyPolicy:
    """Load and strictly validate the privacy policy; unknown keys are rejected."""

    config_path = Path(path)
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise PrivacyPolicyError(f"Cannot load privacy policy {config_path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise PrivacyPolicyError("Privacy policy requires schema_version: 1")
    unknown = set(raw) - {"schema_version", "hosted_free_tier", "collections", "requirements", "sources"}
    if unknown:
        raise PrivacyPolicyError(f"Unknown privacy policy keys: {sorted(unknown)}")

    hosted = raw.get("hosted_free_tier")
    if not isinstance(hosted, dict):
        raise PrivacyPolicyError("hosted_free_tier must be a mapping")
    unknown_hosted = set(hosted) - {"confidential_indexing", "rationale", "enforcement"}
    if unknown_hosted:
        raise PrivacyPolicyError(f"Unknown hosted_free_tier keys: {sorted(unknown_hosted)}")
    blocked = hosted.get("confidential_indexing")
    if blocked not in {True, "blocked"}:
        raise PrivacyPolicyError("hosted_free_tier.confidential_indexing must be true or 'blocked'")
    _text(hosted.get("rationale"), "hosted_free_tier.rationale")
    _text(hosted.get("enforcement"), "hosted_free_tier.enforcement")

    collections = raw.get("collections")
    if not isinstance(collections, dict):
        raise PrivacyPolicyError("collections must be a mapping")
    flag = _text(collections.get("confidential_flag"), "collections.confidential_flag")

    sources_raw = raw.get("sources", [])
    if not isinstance(sources_raw, list):
        raise PrivacyPolicyError("sources must be a list")
    sources = []
    for item in sources_raw:
        if not isinstance(item, dict) or "url" not in item or "accessed" not in item:
            raise PrivacyPolicyError("each source needs url and accessed")
        sources.append(
            {"url": _text(item["url"], "source url"), "accessed": _text(item["accessed"], "source accessed")}
        )

    return PrivacyPolicy(
        confidential_indexing_blocked=True,
        confidential_flag=flag,
        sources=tuple(sources),
    )
