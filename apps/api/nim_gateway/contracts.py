"""Strict, source-backed provider contracts for the P0 hosted smoke."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal
from urllib.parse import urlparse

import yaml

Role = Literal["embed", "rerank", "rewrite", "answer", "verify"]
ROLE_NAMES: tuple[Role, ...] = ("embed", "rerank", "rewrite", "answer", "verify")
DEFAULT_CONTRACT_PATH = Path(__file__).with_name("contracts.yaml")
EXPECTED_MODELS = {
    "embed": "nvidia/nemotron-3.5-embed-8b",
    "rerank": "nvidia/nemotron-3.5-rerank-8b",
    "rewrite": "nvidia/nemotron-3.5-lightning-30b-a3b",
    "answer": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "verify": "nvidia/nemotron-3.5-lightning-30b-a3b",
}
EXPECTED_ROUTES = {
    "embed": "https://integrate.api.nvidia.com/v1/embeddings",
    "rerank": "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking",
    "rewrite": "https://integrate.api.nvidia.com/v1/chat/completions",
    "answer": "https://integrate.api.nvidia.com/v1/chat/completions",
    "verify": "https://integrate.api.nvidia.com/v1/chat/completions",
}
# PRD-named fallback models per role (D-F03, DECISION.md decision table; the
# frozen config/models.yaml ``roles.*.fallback.model`` values are pinned to
# this table by a consistency test). The gateway executes these on the role's
# own route when the primary fails, so the transport contract must approve
# them; every other model stays rejected for that role. Provenance: the verify
# fallback (qwen/qwen4-35b-a3b) is the former verify primary (D-P4-02,
# 2026-12-19) demoted to the named fallback by the D-P5-04 primary swap; it
# shares the chat/completions route. The answer fallback is the PRD's
# documented Super-VL change/withdrawal replacement (D-F03).
FALLBACK_MODELS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "answer": frozenset({"llama-3.3-nemotron-super-49b-v1.5"}),
        "verify": frozenset({"qwen/qwen4-35b-a3b"}),
    }
)


def request_contract_violation(request: Any) -> str | None:
    """Return why a RequestSpec deviates from the approved contract, or None.

    Approved models for a role are ``EXPECTED_MODELS[role]`` plus that role's
    ``FALLBACK_MODELS`` entries (the D-F03 fallback path). Shared by
    ``HttpxSender.send`` (pre-HTTP enforcement) and offline tests that must
    exercise the real validation instead of a stub sender.
    """
    role = getattr(request, "role", None)
    if role not in ROLE_NAMES:
        return f"unknown role {role!r}"
    if request.model != EXPECTED_MODELS[role] and request.model not in FALLBACK_MODELS.get(
        role, frozenset()
    ):
        return "model differs from the approved role contract (including named fallbacks)"
    if request.method != "POST":
        return "method must be POST"
    if request.url != EXPECTED_ROUTES[role]:
        return "url differs from the approved route"
    if request.body.get("model") != request.model:
        return "body model differs from the request model"
    return None
REQUEST_KEYS = {
    "embed": {"input_type", "modality", "encoding_format", "truncate"},
    "rerank": {"truncate"},
    "rewrite": {"temperature", "max_tokens", "enable_thinking"},
    "answer": {"temperature", "max_tokens", "reasoning_effort"},
    "verify": {"max_tokens", "enable_thinking"},
}
CONTROL_KEYS = {"reasoning_field", "reasoning_values", "reasoning_budget", "structured_output"}
SOURCE_KEYS = {
    "overview_url",
    "api_reference_url",
    "accessed_on",
    "overview_updated_at",
    "api_reference_updated_at",
}


class ContractError(ValueError):
    """Provider contract is missing, malformed, or outside the approved P0 scope."""


@dataclass(frozen=True)
class SourceProvenance:
    overview_url: str
    api_reference_url: str
    accessed_on: str
    overview_updated_at: str | None
    api_reference_updated_at: str


@dataclass(frozen=True)
class ModelContract:
    role: Role
    model: str
    method: str
    url: str
    documented_version: str
    source: SourceProvenance
    request: Mapping[str, Any]
    controls: Mapping[str, Any]


@dataclass(frozen=True)
class ContractCatalog:
    schema_version: int
    roles: Mapping[str, ModelContract]

    def for_role(self, role: Role) -> ModelContract:
        return self.roles[role]


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ContractError(f"{label} must be a string-keyed mapping")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{label} must be a non-empty string")
    return value.strip()


def _https_url(value: Any, label: str) -> str:
    url = _text(value, label)
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "build.nvidia.com":
        raise ContractError(f"{label} must be an official HTTPS NVIDIA documentation URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ContractError(f"{label} contains unsupported URL components")
    return url


def load_contracts(path: Path = DEFAULT_CONTRACT_PATH) -> ContractCatalog:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ContractError(f"Cannot load provider contracts: {exc}") from exc
    root = _mapping(raw, "contract root")
    if set(root) != {"schema_version", "roles"} or root["schema_version"] != 1:
        raise ContractError("contract root requires schema_version: 1 and roles")
    raw_roles = _mapping(root["roles"], "roles")
    if set(raw_roles) != set(ROLE_NAMES):
        raise ContractError("roles must contain exactly embed, rerank, rewrite, answer, verify")

    contracts: dict[str, ModelContract] = {}
    for role in ROLE_NAMES:
        item = _mapping(raw_roles[role], role)
        expected_keys = {"model", "method", "url", "documented_version", "sources", "request", "controls"}
        if set(item) != expected_keys:
            raise ContractError(f"{role} has unknown or missing contract fields")
        if item["model"] != EXPECTED_MODELS[role] or item["method"] != "POST" or item["url"] != EXPECTED_ROUTES[role]:
            raise ContractError(f"{role} model, method, or route differs from the approved contract")
        parsed_route = urlparse(item["url"])
        if parsed_route.scheme != "https" or parsed_route.username or parsed_route.password:
            raise ContractError(f"{role} route must be HTTPS without user information")

        raw_source = _mapping(item["sources"], f"{role}.sources")
        if set(raw_source) != SOURCE_KEYS:
            raise ContractError(f"{role}.sources has unknown or missing provenance")
        accessed_on = _text(raw_source["accessed_on"], f"{role}.sources.accessed_on")
        try:
            date.fromisoformat(accessed_on)
        except ValueError as exc:
            raise ContractError(f"{role}.sources.accessed_on must be ISO YYYY-MM-DD") from exc
        overview_updated = raw_source["overview_updated_at"]
        if overview_updated is not None:
            overview_updated = _text(overview_updated, f"{role}.sources.overview_updated_at")
        source = SourceProvenance(
            overview_url=_https_url(raw_source["overview_url"], f"{role}.sources.overview_url"),
            api_reference_url=_https_url(
                raw_source["api_reference_url"], f"{role}.sources.api_reference_url"
            ),
            accessed_on=accessed_on,
            overview_updated_at=overview_updated,
            api_reference_updated_at=_text(
                raw_source["api_reference_updated_at"], f"{role}.sources.api_reference_updated_at"
            ),
        )
        request = _mapping(item["request"], f"{role}.request")
        if set(request) != REQUEST_KEYS[role]:
            raise ContractError(f"{role}.request keys differ from the approved smoke request")
        controls = _mapping(item["controls"], f"{role}.controls")
        if set(controls) - CONTROL_KEYS:
            raise ContractError(f"{role}.controls declares unsupported controls")
        contracts[role] = ModelContract(
            role=role,
            model=item["model"],
            method="POST",
            url=item["url"],
            documented_version=_text(item["documented_version"], f"{role}.documented_version"),
            source=source,
            request=MappingProxyType(dict(request)),
            controls=MappingProxyType(dict(controls)),
        )
    return ContractCatalog(schema_version=1, roles=MappingProxyType(contracts))
