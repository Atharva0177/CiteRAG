from pathlib import Path

import pytest
import yaml

from apps.api.nim_gateway.contracts import ROLE_NAMES, ContractError, load_contracts

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "apps/api/nim_gateway/contracts.yaml"


def test_exact_current_provider_contracts():
    catalog = load_contracts(CONTRACTS)

    assert tuple(catalog.roles) == ROLE_NAMES
    assert {role: catalog.for_role(role).model for role in ROLE_NAMES} == {
        "embed": "nvidia/nemotron-3.5-embed-8b",
        "rerank": "nvidia/nemotron-3.5-rerank-8b",
        "rewrite": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "answer": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "verify": "nvidia/nemotron-3.5-lightning-30b-a3b",
    }
    assert catalog.for_role("rerank").url == (
        "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    )
    assert all(
        catalog.for_role(role).source.accessed_on == "2026-12-01" for role in ROLE_NAMES
    )
    verify = catalog.for_role("verify")
    assert verify.documented_version.startswith("NVIDIA-Nemotron-3.5-Lightning-30B-A3B")
    assert verify.source.overview_url == "https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b"
    assert verify.source.api_reference_url == (
        "https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference"
    )
    assert verify.source.accessed_on == "2026-12-01"
    assert verify.source.overview_updated_at is None
    assert verify.source.api_reference_updated_at == "2026-11-19T19:39:24.245Z"
    assert dict(verify.request) == {"max_tokens": 2048, "enable_thinking": False}
    assert dict(verify.controls) == {
        "reasoning_field": "chat_template_kwargs.enable_thinking",
        "reasoning_values": [False, True],
        "structured_output": "overview_only_no_api_reference_field",
    }


def test_loader_rejects_unknown_role_and_insecure_route(tmp_path):
    raw = yaml.safe_load(CONTRACTS.read_text(encoding="utf-8"))
    raw["roles"]["unknown"] = raw["roles"]["embed"]
    unknown = tmp_path / "unknown.yaml"
    unknown.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ContractError, match="roles"):
        load_contracts(unknown)

    raw = yaml.safe_load(CONTRACTS.read_text(encoding="utf-8"))
    raw["roles"]["embed"]["url"] = "http://integrate.api.nvidia.com/v1/embeddings"
    insecure = tmp_path / "insecure.yaml"
    insecure.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ContractError, match="route"):
        load_contracts(insecure)


def test_loader_rejects_missing_provenance_and_request_options(tmp_path):
    raw = yaml.safe_load(CONTRACTS.read_text(encoding="utf-8"))
    del raw["roles"]["answer"]["sources"]["api_reference_updated_at"]
    missing = tmp_path / "missing.yaml"
    missing.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ContractError, match="sources"):
        load_contracts(missing)

    raw = yaml.safe_load(CONTRACTS.read_text(encoding="utf-8"))
    raw["roles"]["verify"]["request"]["reasoning_budget"] = 1024
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ContractError, match="request"):
        load_contracts(invalid)
