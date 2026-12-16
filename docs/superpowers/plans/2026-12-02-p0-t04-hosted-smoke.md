# P0-T04 Hosted NIM Gateway and Five-Role Smoke Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Subagent-driven development is not permitted for this task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one safe Python gateway for five hosted NVIDIA model roles, prove synthetic offline replay, then run and document at most five authorized primary live calls.

**Architecture:** Strict versioned YAML contracts feed five narrow request/response adapters. One HTTPX transport handles hosted HTTPS while a separate fixture sender replays committed synthetic responses; one gateway normalizes timing, metadata, failures, and stop conditions. A separate CLI defaults to replay and writes sanitized live evidence only after every live gate passes.

**Tech Stack:** Python 3.12.15, Conda `cv`, `httpx==0.28.1`, PyYAML 6.0.3, pytest 9.1.1, Ruff 0.17.1.

## Global Constraints

- Requirements authority: approved `docs/superpowers/specs/2026-12-01-p0-t04-hosted-smoke-design.md`; do not modify `PRD.md`, resolve D-P0-01/D-P0-02, or start P0-T05.
- Execute inline with no subagents and no worktree. Create `p0-t04-hosted-smoke` from P0-T03 HEAD `df3a87b529abc78e2c7dc8918dda7f4421357531`.
- Use Conda `cv` for application/tests. Use TDD RED → GREEN → REFACTOR and keep the existing autouse socket blocker unchanged.
- No commit or push is authorized. Replace every commit checkpoint with a reviewed, clean test checkpoint; leave all changes uncommitted.
- Live authorization covers at most five primary hosted requests, serially, once per role, with zero retries and zero fallback calls. Exact reason: `P0-T04 provider availability and contract validation`.
- Live requires `--live`, an ignored settings file under `storage/` with `fixtures_only: false`, `CITERAG_ALLOW_LIVE_NIM=true`, a locally supplied `NVIDIA_API_KEY`, and `CITERAG_LIVE_CALL_REASON` equal to the exact reason above.
- Never paste the key into chat, files, commands, logs, or proof. Preflight reports key presence only. Stop later calls on 401, 403, or 429.
- Smoke-only values: rewrite temperature `0.1`/max tokens `128`; answer temperature `0`/max tokens `512`; verify max tokens `2048` with temperature/top_p omitted; connect/read/write/pool timeouts `10/180/30/10` seconds; retained error text `16 KiB`.
- Keep production prompts, dimension/limit/quality probes, retries, rate limiting, caching, burst tests, terms review, and final `config/models.yaml` out of scope.
- A failed or unattempted role gives nonzero exit and blocks P0-T04 completion. Do not hide failures behind a successful command or fallback claim.

## File Map

- Create `apps/api/nim_gateway/contracts.yaml`: exact provider IDs, routes, smoke options, controls, and official provenance.
- Create `apps/api/nim_gateway/contracts.py`: frozen contract types and strict loader.
- Create `apps/api/nim_gateway/roles.py`: five request builders and response validators.
- Create `apps/api/nim_gateway/smoke_inputs.py`: committed synthetic smoke inputs shared by fixture generation, replay, and live execution.
- Create `apps/api/nim_gateway/transport.py`: live HTTPX sender, fixture sender, safe serialization, response parsing, and header filtering.
- Create `apps/api/nim_gateway/gateway.py`: serial orchestration, normalized result metadata, failure/fallback state, and stop behavior.
- Create `apps/api/nim_gateway/evidence.py`: sanitized JSON/report persistence and hashes.
- Create `apps/api/nim_gateway/__init__.py`: deliberately small public exports.
- Create `apps/api/smoke_models.py`: offline-default CLI and separately gated live procedure.
- Create `tests/test_nim_contracts.py`, `tests/test_nim_roles.py`, `tests/test_nim_fixtures.py`, `tests/test_nim_transport.py`, `tests/test_nim_gateway.py`, `tests/test_nim_evidence.py`, `tests/test_smoke_models.py`: focused offline coverage.
- Create `tests/fixtures/nim/manifest.yaml`, five role JSON fixtures, and `generate_fixtures.py`: deterministic synthetic replay data; generation never runs during tests.
- Modify `pyproject.toml`, `requirements-dev.lock`, and `tests/test_bootstrap_scripts.py`: pin and verify HTTPX plus transitives.
- Modify only the P0-T04 block in `TASKS.md`: `not_started` → `in_progress` at implementation start; check steps/mark `done` only after all evidence passes.
- Create `apps/api/nim_gateway/README.md`: exact replay/live setup and boundaries.
- Create live proof under `proof/P0/model_responses/` and `proof/P0/hosted_smoke.md`; retain offline/replay logs used by the report.
- Create `proof/P0/verify_hosted_smoke.py` and `proof/P0/t04_live_verification.log`: independent post-live artifact, hash, request-shape, and secret verification.

---

### Task 1: Branch, Dependencies, and Strict Provider Contracts

**Files:**
- Modify: `TASKS.md:70-84`
- Modify: `pyproject.toml:10`
- Modify: `requirements-dev.lock`
- Modify: `tests/test_bootstrap_scripts.py:29-44`
- Create: `apps/api/nim_gateway/__init__.py`
- Create: `apps/api/nim_gateway/contracts.py`
- Create: `apps/api/nim_gateway/contracts.yaml`
- Test: `tests/test_nim_contracts.py`

**Interfaces:**
- Produces: `ROLE_NAMES`, `Role`, `SourceProvenance`, `ModelContract`, `ContractCatalog`, `ContractError`, and `load_contracts(path: Path = DEFAULT_CONTRACT_PATH) -> ContractCatalog`.
- Later tasks consume `ModelContract.role/model/method/url/documented_version/source/request/controls` and `ContractCatalog.for_role(role)`.

- [ ] **Step 1: Create task branch and mark only P0-T04 active**

```bash
git switch -c p0-t04-hosted-smoke df3a87b529abc78e2c7dc8918dda7f4421357531
```

Set `TASKS.md` P0-T04 status to `in_progress`. Leave all four step boxes unchecked until their evidence exists. Do not alter any other task or `DECISION.md`.

- [ ] **Step 2: Write failing dependency and contract tests**

Append these exact pins to `test_lockfile_pins_all_python_dependencies` assertions:

```python
    for pin in [
        "anyio==4.15.1",
        "certifi==2026.10.23",
        "h11==0.16.0",
        "httpcore==1.0.9",
        "httpx==0.28.1",
        "idna==3.20",
        "typing_extensions==4.16.0",
    ]:
        assert pin in pins
```

Create `tests/test_nim_contracts.py`:

```python
from pathlib import Path

import pytest
import yaml

from apps.api.nim_gateway.contracts import ContractError, ROLE_NAMES, load_contracts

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
        "verify": "nvidia/nemotron-3-ultra-550b-a55b",
    }
    assert catalog.for_role("rerank").url == (
        "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    )
    assert all(catalog.for_role(role).source.accessed_on == "2026-12-01" for role in ROLE_NAMES)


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
```

- [ ] **Step 3: Run RED tests**

```bash
conda run -n cv python -m pytest tests/test_nim_contracts.py tests/test_bootstrap_scripts.py::test_lockfile_pins_all_python_dependencies -q
```

Expected: FAIL during import because `apps.api.nim_gateway.contracts` does not exist; dependency assertions have not yet been reached.

- [ ] **Step 4: Add exact dependency pins**

Change `pyproject.toml` dependencies to:

```toml
dependencies = ["httpx==0.28.1", "PyMuPDF==2.1", "Pillow==13.0.0", "PyYAML==6.0.3"]
```

Insert these alphabetically in `requirements-dev.lock` without changing existing pins:

```text
anyio==4.15.1
certifi==2026.10.23
h11==0.16.0
httpcore==1.0.9
httpx==0.28.1
idna==3.20
typing_extensions==4.16.0
```

Install only the new locked set, without dependency resolution:

```bash
conda run -n cv python -m pip install --disable-pip-version-check --no-deps anyio==4.15.1 certifi==2026.10.23 h11==0.16.0 httpcore==1.0.9 httpx==0.28.1 idna==3.20 typing_extensions==4.16.0
conda run -n cv python -c "import httpx; assert httpx.__version__ == '0.28.1'; print(httpx.__version__)"
```

Expected second command output: `0.28.1`.

- [ ] **Step 5: Implement frozen contracts and strict loading**

Create empty-public-api `apps/api/nim_gateway/__init__.py`:

```python
"""Hosted NVIDIA gateway; live calls require explicit procedure authorization."""
```

Create `apps/api/nim_gateway/contracts.py` with this complete implementation:

```python
"""Strict, source-backed provider contracts for the P0 hosted smoke."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, Mapping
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
    "verify": "nvidia/nemotron-3-ultra-550b-a55b",
}
EXPECTED_ROUTES = {
    "embed": "https://integrate.api.nvidia.com/v1/embeddings",
    "rerank": "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking",
    "rewrite": "https://integrate.api.nvidia.com/v1/chat/completions",
    "answer": "https://integrate.api.nvidia.com/v1/chat/completions",
    "verify": "https://integrate.api.nvidia.com/v1/chat/completions",
}
REQUEST_KEYS = {
    "embed": {"input_type", "modality", "encoding_format", "truncate"},
    "rerank": {"truncate"},
    "rewrite": {"temperature", "max_tokens", "enable_thinking"},
    "answer": {"temperature", "max_tokens", "reasoning_effort"},
    "verify": {"max_tokens", "reasoning_effort"},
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
```

- [ ] **Step 6: Write exact contract YAML**

Create `apps/api/nim_gateway/contracts.yaml` using these values; YAML timestamps are quoted strings, `null` means the overview timestamp was not established, and no option is inferred from memory:

```yaml
schema_version: 1
roles:
  embed:
    model: nvidia/nemotron-3.5-embed-8b
    method: POST
    url: https://integrate.api.nvidia.com/v1/embeddings
    documented_version: Nemotron-3.5-Embed-8B-BF16
    sources:
      overview_url: https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b
      api_reference_url: https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference
      accessed_on: "2026-12-01"
      overview_updated_at: null
      api_reference_updated_at: "2026-11-24T21:49:39.466Z"
    request: {input_type: query, modality: text, encoding_format: float, truncate: NONE}
    controls: {}
  rerank:
    model: nvidia/nemotron-3.5-rerank-8b
    method: POST
    url: https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking
    documented_version: Nemotron-3.5-Rerank-8B-BF16
    sources:
      overview_url: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b
      api_reference_url: https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference
      accessed_on: "2026-12-01"
      overview_updated_at: "2026-10-20T23:06:40.172Z"
      api_reference_updated_at: "2026-11-18T15:18:52.303Z"
    request: {truncate: NONE}
    controls: {}
  rewrite:
    model: nvidia/nemotron-3.5-lightning-30b-a3b
    method: POST
    url: https://integrate.api.nvidia.com/v1/chat/completions
    documented_version: NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4
    sources:
      overview_url: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b
      api_reference_url: https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b/apireference
      accessed_on: "2026-12-01"
      overview_updated_at: null
      api_reference_updated_at: "2026-11-19T19:39:24.245Z"
    request: {temperature: 0.1, max_tokens: 128, enable_thinking: false}
    controls:
      reasoning_field: chat_template_kwargs.enable_thinking
      reasoning_values: [false, true]
      reasoning_budget: {default: 16384, min: -1, max: 32768}
      structured_output: overview_only_no_api_reference_field
  answer:
    model: nvidia/nemotron-3.5-super-vl-120b-a12b
    method: POST
    url: https://integrate.api.nvidia.com/v1/chat/completions
    documented_version: NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-NVFP4 (GA)
    sources:
      overview_url: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b
      api_reference_url: https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference
      accessed_on: "2026-12-01"
      overview_updated_at: "2026-10-15T14:13:52.977Z"
      api_reference_updated_at: "2026-11-30T17:44:12.401Z"
    request: {temperature: 0, max_tokens: 512, reasoning_effort: none}
    controls:
      reasoning_field: reasoning_effort
      reasoning_values: [none, low, high]
      structured_output: json_schema
  verify:
    model: nvidia/nemotron-3-ultra-550b-a55b
    method: POST
    url: https://integrate.api.nvidia.com/v1/chat/completions
    documented_version: NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4
    sources:
      overview_url: https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b
      api_reference_url: https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference
      accessed_on: "2026-12-01"
      overview_updated_at: "2026-06-04T11:22:41.002Z"
      api_reference_updated_at: "2026-11-24T11:13:40.560Z"
    request: {max_tokens: 2048, reasoning_effort: high}
    controls:
      reasoning_field: reasoning_effort
      reasoning_values: [none, medium, high]
      structured_output: null
```

Record Lightning overview version `1.0-preview (08/11/2026)` and the Nano/Lightning descriptive-text discrepancy in the final report; do not change the exact request model to Nano.

- [ ] **Step 7: Run GREEN contract/dependency tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_contracts.py tests/test_bootstrap_scripts.py::test_lockfile_pins_all_python_dependencies -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_contracts.py tests/test_bootstrap_scripts.py
```

Expected: 4 tests pass; Ruff reports no errors. Review only intended P0-T04 files. Do not commit.

---

### Task 2: Embed and Rerank Adapters

**Files:**
- Create: `apps/api/nim_gateway/roles.py`
- Test: `tests/test_nim_roles.py`

**Interfaces:**
- Consumes: `ModelContract` from Task 1.
- Produces: `RequestSpec`, `ValidatedResponse`, `ResponseValidationError`, `build_embed_request(contract, text, input_type="query")`, `validate_embed_response(body)`, `build_rerank_request(contract, query, passages)`, and `validate_rerank_response(body)`.
- `RequestSpec` fields are `role`, `model`, `method`, `url`, and `body`; no caller-supplied model or route exists.

- [ ] **Step 1: Write failing adapter tests**

Create `tests/test_nim_roles.py`:

```python
import math

import pytest

from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.roles import (
    ResponseValidationError,
    build_embed_request,
    build_rerank_request,
    validate_embed_response,
    validate_rerank_response,
)


def test_embed_builds_exact_native_dimension_query_and_passage_requests():
    catalog = load_contracts()

    query = build_embed_request(catalog.for_role("embed"), "What makes a citation verifiable?")
    passage = build_embed_request(catalog.for_role("embed"), "A cited passage", input_type="passage")

    assert query.body == {
        "input": ["What makes a citation verifiable?"],
        "model": "nvidia/nemotron-3.5-embed-8b",
        "input_type": "query",
        "modality": "text",
        "encoding_format": "float",
        "truncate": "NONE",
    }
    assert passage.body["input_type"] == "passage"
    assert "dimensions" not in query.body
    with pytest.raises(ValueError, match="input_type"):
        build_embed_request(catalog.for_role("embed"), "text", input_type="image")


def test_embed_response_requires_one_finite_indexed_vector():
    result = validate_embed_response(
        {"model": "nvidia/nemotron-3.5-embed-8b", "data": [{"index": 0, "embedding": [0.25, -0.5]}], "usage": {"total_tokens": 4}}
    )

    assert result.data == {"indices": [0], "dimensions": 2}
    assert result.usage == {"total_tokens": 4}
    with pytest.raises(ResponseValidationError, match="finite"):
        validate_embed_response({"data": [{"index": 0, "embedding": [math.inf]}]})


def test_rerank_builds_query_passages_route_and_validates_original_indices():
    contract = load_contracts().for_role("rerank")
    request = build_rerank_request(contract, "What does a GPU accelerate?", ["A GPU accelerates parallel math.", "Rerankers score pairs."])

    assert request.url == "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    assert request.body == {
        "model": contract.model,
        "query": {"text": "What does a GPU accelerate?"},
        "passages": [{"text": "A GPU accelerates parallel math."}, {"text": "Rerankers score pairs."}],
        "truncate": "NONE",
    }
    result = validate_rerank_response({"rankings": [{"index": 0, "logit": 2.0}, {"index": 1, "logit": -1.0}]})
    assert result.data["rankings"] == [{"index": 0, "logit": 2.0}, {"index": 1, "logit": -1.0}]

    with pytest.raises(ResponseValidationError, match="unique"):
        validate_rerank_response({"rankings": [{"index": 0, "logit": 2.0}, {"index": 0, "logit": 1.0}]})
    with pytest.raises(ResponseValidationError, match="descending"):
        validate_rerank_response({"rankings": [{"index": 0, "logit": -2.0}, {"index": 1, "logit": 1.0}]})
```

- [ ] **Step 2: Run RED tests**

```bash
conda run -n cv python -m pytest tests/test_nim_roles.py -q
```

Expected: FAIL during import because `apps.api.nim_gateway.roles` does not exist.

- [ ] **Step 3: Implement shared result types and both adapters**

Create `apps/api/nim_gateway/roles.py`:

```python
"""Allowlisted P0 request builders and strict synthetic/live response validators."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from apps.api.nim_gateway.contracts import ModelContract, Role


class ResponseValidationError(ValueError):
    """Provider response does not satisfy the role's documented minimal contract."""


@dataclass(frozen=True)
class RequestSpec:
    role: Role
    model: str
    method: str
    url: str
    body: dict[str, Any]


@dataclass(frozen=True)
class ValidatedResponse:
    observed_model: str | None
    usage: dict[str, Any] | None
    finish_reason: str | None
    reasoning: dict[str, Any]
    data: dict[str, Any]


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ResponseValidationError(f"{label} must be an object")
    return value


def _list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise ResponseValidationError(f"{label} must be an array")
    return value


def _number(value: Any, label: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ResponseValidationError(f"{label} must be a finite number")
    return value


def _observed_model(body: Mapping[str, Any]) -> str | None:
    value = body.get("model")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ResponseValidationError("model must be a non-empty string when supplied")
    return value


def _usage(body: Mapping[str, Any], *, required: bool = False) -> dict[str, Any] | None:
    value = body.get("usage")
    if value is None and not required:
        return None
    if not isinstance(value, dict):
        raise ResponseValidationError("usage must be an object")
    for key, item in value.items():
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            _number(item, f"usage.{key}")
    return dict(value)


def _request(contract: ModelContract, role: Role, body: dict[str, Any]) -> RequestSpec:
    if contract.role != role:
        raise ValueError(f"Expected {role} contract, got {contract.role}")
    return RequestSpec(role=role, model=contract.model, method=contract.method, url=contract.url, body=body)


def build_embed_request(contract: ModelContract, text: str, *, input_type: str = "query") -> RequestSpec:
    text = _text(text, "text")
    if input_type not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    options = contract.request
    body = {
        "input": [text],
        "model": contract.model,
        "input_type": input_type,
        "modality": options["modality"],
        "encoding_format": options["encoding_format"],
        "truncate": options["truncate"],
    }
    return _request(contract, "embed", body)


def validate_embed_response(body: Mapping[str, Any]) -> ValidatedResponse:
    body = _object(body, "embed response")
    entries = _list(body.get("data"), "data")
    if len(entries) != 1:
        raise ResponseValidationError("data must contain exactly one embedding")
    entry = _object(entries[0], "data[0]")
    if type(entry.get("index")) is not int or entry["index"] != 0:
        raise ResponseValidationError("embedding index must be 0")
    vector = _list(entry.get("embedding"), "embedding")
    if not vector:
        raise ResponseValidationError("embedding must not be empty")
    for index, value in enumerate(vector):
        _number(value, f"embedding[{index}]")
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"indices": [0], "dimensions": len(vector)},
    )


def build_rerank_request(contract: ModelContract, query: str, passages: Sequence[str]) -> RequestSpec:
    query = _text(query, "query")
    if len(passages) != 2:
        raise ValueError("P0 rerank smoke requires exactly two passages")
    passage_objects = [{"text": _text(text, f"passages[{index}]")} for index, text in enumerate(passages)]
    return _request(
        contract,
        "rerank",
        {
            "model": contract.model,
            "query": {"text": query},
            "passages": passage_objects,
            "truncate": contract.request["truncate"],
        },
    )


def validate_rerank_response(body: Mapping[str, Any]) -> ValidatedResponse:
    body = _object(body, "rerank response")
    entries = _list(body.get("rankings"), "rankings")
    if len(entries) != 2:
        raise ResponseValidationError("rankings must contain exactly two results")
    rankings = []
    for position, value in enumerate(entries):
        entry = _object(value, f"rankings[{position}]")
        index = entry.get("index")
        if type(index) is not int or index not in {0, 1}:
            raise ResponseValidationError("ranking index must be original input index 0 or 1")
        rankings.append({"index": index, "logit": _number(entry.get("logit"), f"rankings[{position}].logit")})
    if len({entry["index"] for entry in rankings}) != 2:
        raise ResponseValidationError("ranking indices must be unique and cover both inputs")
    if rankings[0]["logit"] < rankings[1]["logit"]:
        raise ResponseValidationError("rankings must use descending logit order")
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"rankings": rankings},
    )
```

Task 3 adds the `json` import with the chat parsers.

- [ ] **Step 4: Run GREEN tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_roles.py tests/test_nim_contracts.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_roles.py
```

Expected: 6 tests pass; Ruff reports no errors. Do not commit.

---

### Task 3: Rewrite, Answer, and Verify Chat Adapters

**Files:**
- Modify: `apps/api/nim_gateway/roles.py`
- Modify: `tests/test_nim_roles.py`

**Interfaces:**
- Produces: `ANSWER_SCHEMA`, `build_rewrite_request(contract, prior_user, prior_assistant, follow_up)`, `build_answer_request(contract, question, context_id, context_text)`, `build_verify_request(contract, claims)`, `validate_rewrite_response(body)`, `validate_answer_response(body)`, `validate_verify_response(body)`, and `validate_response(role, body)`.
- All chat validators return the same `ValidatedResponse` type from Task 2.

- [ ] **Step 1: Add failing chat contract tests**

Append to `tests/test_nim_roles.py` and extend imports to include all newly named functions:

```python
import json

from apps.api.nim_gateway.roles import (
    build_answer_request,
    build_verify_request,
    build_rewrite_request,
    validate_answer_response,
    validate_response,
    validate_rewrite_response,
    validate_verify_response,
)


def chat_response(content, model="nvidia/nemotron-3.5-lightning-30b-a3b"):
    return {
        "model": model,
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
    }


def valid_answer():
    return {
        "abstain": False,
        "abstain_reason": None,
        "summary": "A GPU accelerates parallel math.",
        "paragraphs": [[{
            "text": "A GPU accelerates parallel math.",
            "type": "claim",
            "chunk_ids": ["C1"],
            "quote": "A GPU accelerates parallel math.",
        }]],
    }


def test_rewrite_uses_prior_turn_and_lightning_reasoning_switch():
    request = build_rewrite_request(
        load_contracts().for_role("rewrite"),
        "How do I speed up matrix work?",
        "Use a GPU.",
        "Why is it faster?",
    )

    assert [message["role"] for message in request.body["messages"]] == ["user", "assistant", "user"]
    assert request.body["temperature"] == 0.1
    assert request.body["max_tokens"] == 128
    assert request.body["stream"] is False
    assert request.body["chat_template_kwargs"] == {"enable_thinking": False}
    assert "reasoning_effort" not in request.body
    assert "response_format" not in request.body
    assert "top_p" not in request.body
    assert validate_rewrite_response(chat_response("It runs matrix operations in parallel.")).data["text"]


def test_answer_uses_strict_prd_shape_and_reasoning_none():
    request = build_answer_request(
        load_contracts().for_role("answer"),
        "What does a GPU accelerate?",
        "C1",
        "A GPU accelerates parallel math.",
    )

    assert request.body["reasoning_effort"] == "none"
    assert request.body["temperature"] == 0
    assert request.body["max_tokens"] == 512
    assert request.body["stream"] is False
    assert "top_p" not in request.body
    response_format = request.body["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    schema = response_format["json_schema"]["schema"]
    assert set(schema["required"]) == {"abstain", "abstain_reason", "summary", "paragraphs"}
    assert schema["additionalProperties"] is False
    body = chat_response(json.dumps(valid_answer()), model=request.model)
    result = validate_answer_response(body)
    assert result.data["answer"] == valid_answer()
    assert result.finish_reason == "stop"


def test_answer_rejects_non_json_and_schema_mismatch_without_repair():
    with pytest.raises(ResponseValidationError, match="JSON"):
        validate_answer_response(chat_response(chr(96) * 3 + "json\n{}\n" + chr(96) * 3))
    invalid = valid_answer()
    del invalid["summary"]
    with pytest.raises(ResponseValidationError, match="answer fields"):
        validate_answer_response(chat_response(json.dumps(invalid)))


def test_verify_batches_two_claims_with_reasoning_and_no_structured_output_field():
    request = build_verify_request(load_contracts().for_role("verify"), ["A GPU accelerates parallel math.", "A GPU stores every document."])
    verifier_content = json.dumps({"results": [
        {"claim_index": 0, "verdict": "supported", "reason": "The context states this directly."},
        {"claim_index": 1, "verdict": "unsupported", "reason": "The context makes no storage claim."},
    ]})

    assert "0. A GPU accelerates parallel math." in request.body["messages"][1]["content"]
    assert "1. A GPU stores every document." in request.body["messages"][1]["content"]
    assert request.body["reasoning_effort"] == "high"
    assert request.body["max_tokens"] == 2048
    assert request.body["stream"] is False
    assert "response_format" not in request.body
    assert "reasoning_budget" not in request.body
    assert "temperature" not in request.body
    assert "top_p" not in request.body
    result = validate_verify_response(chat_response(verifier_content, model=request.model))
    assert [item["claim_index"] for item in result.data["results"]] == [0, 1]


def test_verify_requires_two_unique_results_and_dispatcher_preserves_role():
    duplicate = json.dumps({"results": [
        {"claim_index": 0, "verdict": "supported", "reason": "Direct."},
        {"claim_index": 0, "verdict": "partial", "reason": "Duplicate."},
    ]})
    with pytest.raises(ResponseValidationError, match="unique"):
        validate_verify_response(chat_response(duplicate))
    assert validate_response("rewrite", chat_response("Rewritten question")).data["text"] == "Rewritten question"
```

- [ ] **Step 2: Run RED tests**

```bash
conda run -n cv python -m pytest tests/test_nim_roles.py -q
```

Expected: FAIL during import because the six chat functions and dispatcher are not defined.

- [ ] **Step 3: Add strict PRD answer schema and chat builders**

Add `import json` to `roles.py`, then add:

```python
ANSWER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["abstain", "abstain_reason", "summary", "paragraphs"],
    "properties": {
        "abstain": {"type": "boolean"},
        "abstain_reason": {"type": ["string", "null"]},
        "summary": {"type": "string"},
        "paragraphs": {
            "type": "array",
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "type", "chunk_ids", "quote"],
                    "properties": {
                        "text": {"type": "string"},
                        "type": {"type": "string", "enum": ["claim", "connective"]},
                        "chunk_ids": {"type": "array", "items": {"type": "string"}},
                        "quote": {"type": ["string", "null"]},
                    },
                },
            },
        },
    },
}


def build_rewrite_request(
    contract: ModelContract,
    prior_user: str,
    prior_assistant: str,
    follow_up: str,
) -> RequestSpec:
    messages = [
        {"role": "user", "content": _text(prior_user, "prior_user")},
        {"role": "assistant", "content": _text(prior_assistant, "prior_assistant")},
        {"role": "user", "content": _text(follow_up, "follow_up")},
    ]
    return _request(
        contract,
        "rewrite",
        {
            "model": contract.model,
            "messages": messages,
            "temperature": contract.request["temperature"],
            "max_tokens": contract.request["max_tokens"],
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": contract.request["enable_thinking"]},
        },
    )


def build_answer_request(contract: ModelContract, question: str, context_id: str, context_text: str) -> RequestSpec:
    question = _text(question, "question")
    context_id = _text(context_id, "context_id")
    context_text = _text(context_text, "context_text")
    messages = [
        {
            "role": "system",
            "content": "Return one answer JSON object using only the supplied context. Follow response_format. Do not add Markdown.",
        },
        {"role": "user", "content": f"Question: {question}\nContext {context_id}: {context_text}"},
    ]
    return _request(
        contract,
        "answer",
        {
            "model": contract.model,
            "messages": messages,
            "temperature": contract.request["temperature"],
            "max_tokens": contract.request["max_tokens"],
            "reasoning_effort": contract.request["reasoning_effort"],
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "p0_t04_answer", "strict": True, "schema": ANSWER_SCHEMA},
            },
        },
    )


def build_verify_request(contract: ModelContract, claims: Sequence[str]) -> RequestSpec:
    if len(claims) != 2:
        raise ValueError("P0 verify smoke requires exactly two claims")
    claim_text = "\n".join(f"{index}. {_text(claim, f'claims[{index}]')}" for index, claim in enumerate(claims))
    messages = [
        {
            "role": "system",
            "content": (
                "Evaluate the two claims against the supplied context. Return raw JSON only with root results. "
                "Each result requires claim_index, verdict (supported, partial, unsupported), and a one-line reason."
            ),
        },
        {
            "role": "user",
            "content": (
                "Context: A GPU accelerates parallel math. The context says nothing about document storage.\n"
                f"Claims:\n{claim_text}"
            ),
        },
    ]
    return _request(
        contract,
        "verify",
        {
            "model": contract.model,
            "messages": messages,
            "max_tokens": contract.request["max_tokens"],
            "reasoning_effort": contract.request["reasoning_effort"],
            "stream": False,
        },
    )
```

- [ ] **Step 4: Add chat envelope, JSON, and role validation**

Append to `roles.py`:

```python
def _chat_parts(body: Mapping[str, Any]) -> tuple[str, str | None, dict[str, Any], str, dict[str, Any]]:
    body = _object(body, "chat response")
    choices = _list(body.get("choices"), "choices")
    if len(choices) != 1:
        raise ResponseValidationError("choices must contain exactly one choice")
    choice = _object(choices[0], "choices[0]")
    message = _object(choice.get("message"), "choices[0].message")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ResponseValidationError("message.content must be non-empty text")
    finish_reason = choice.get("finish_reason")
    if not isinstance(finish_reason, str) or not finish_reason:
        raise ResponseValidationError("finish_reason must be a non-empty string")
    usage = _usage(body, required=True)
    reasoning_fields = sorted(
        key for key in ("reasoning", "reasoning_content", "reasoning_details", "thinking") if key in message
    )
    completion_details = usage.get("completion_tokens_details")
    reasoning_tokens = None
    if isinstance(completion_details, dict):
        value = completion_details.get("reasoning_tokens")
        if value is not None:
            reasoning_tokens = _number(value, "reasoning_tokens")
    reasoning = {"message_fields_present": reasoning_fields, "usage_reasoning_tokens": reasoning_tokens}
    return content, _observed_model(body), usage, finish_reason, reasoning


def _json_content(content: str) -> Any:
    def reject_constant(value: str) -> None:
        raise ValueError(f"Non-finite JSON constant: {value}")

    try:
        return json.loads(content, parse_constant=reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ResponseValidationError("message.content must be raw valid JSON without Markdown fences") from exc


def _exact_fields(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    item = _object(value, label)
    if set(item) != fields:
        raise ResponseValidationError(f"{label} must contain exactly {sorted(fields)}")
    return item


def _answer_value(content: str) -> dict[str, Any]:
    answer = _exact_fields(
        _json_content(content), {"abstain", "abstain_reason", "summary", "paragraphs"}, "answer fields"
    )
    if not isinstance(answer["abstain"], bool):
        raise ResponseValidationError("abstain must be boolean")
    if answer["abstain_reason"] is not None and not isinstance(answer["abstain_reason"], str):
        raise ResponseValidationError("abstain_reason must be string or null")
    if not isinstance(answer["summary"], str):
        raise ResponseValidationError("summary must be a string")
    for paragraph_index, paragraph in enumerate(_list(answer["paragraphs"], "paragraphs")):
        for sentence_index, sentence in enumerate(_list(paragraph, f"paragraphs[{paragraph_index}]")):
            item = _exact_fields(
                sentence, {"text", "type", "chunk_ids", "quote"}, f"sentence[{paragraph_index}][{sentence_index}]"
            )
            if not isinstance(item["text"], str) or item["type"] not in {"claim", "connective"}:
                raise ResponseValidationError("sentence text/type is invalid")
            if not isinstance(item["chunk_ids"], list) or not all(isinstance(key, str) for key in item["chunk_ids"]):
                raise ResponseValidationError("chunk_ids must be an array of strings")
            if item["quote"] is not None and not isinstance(item["quote"], str):
                raise ResponseValidationError("quote must be string or null")
    return answer


def validate_rewrite_response(body: Mapping[str, Any]) -> ValidatedResponse:
    content, model, usage, finish, reasoning = _chat_parts(body)
    return ValidatedResponse(model, usage, finish, reasoning, {"text": content})


def validate_answer_response(body: Mapping[str, Any]) -> ValidatedResponse:
    content, model, usage, finish, reasoning = _chat_parts(body)
    return ValidatedResponse(model, usage, finish, reasoning, {"answer": _answer_value(content)})


def validate_verify_response(body: Mapping[str, Any]) -> ValidatedResponse:
    content, model, usage, finish, reasoning = _chat_parts(body)
    root = _exact_fields(_json_content(content), {"results"}, "verifier root")
    entries = _list(root["results"], "results")
    if len(entries) != 2:
        raise ResponseValidationError("results must contain exactly two verdicts")
    results = []
    for position, entry in enumerate(entries):
        item = _exact_fields(entry, {"claim_index", "verdict", "reason"}, f"results[{position}]")
        if type(item["claim_index"]) is not int or item["claim_index"] not in {0, 1}:
            raise ResponseValidationError("claim_index must be 0 or 1")
        if item["verdict"] not in {"supported", "partial", "unsupported"}:
            raise ResponseValidationError("verdict is outside the allowed enum")
        if not isinstance(item["reason"], str) or not item["reason"].strip() or "\n" in item["reason"]:
            raise ResponseValidationError("reason must be nonempty one-line text")
        results.append(item)
    if len({item["claim_index"] for item in results}) != 2:
        raise ResponseValidationError("results must have unique claim_index values covering both claims")
    return ValidatedResponse(model, usage, finish, reasoning, {"results": results})


def validate_response(role: Role, body: Mapping[str, Any]) -> ValidatedResponse:
    validators = {
        "embed": validate_embed_response,
        "rerank": validate_rerank_response,
        "rewrite": validate_rewrite_response,
        "answer": validate_answer_response,
        "verify": validate_verify_response,
    }
    return validators[role](body)
```

- [ ] **Step 5: Run GREEN role tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_roles.py tests/test_nim_contracts.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_roles.py
```

Expected: 11 tests pass; Ruff reports no errors. No hosted call and no commit.

---

### Task 4: Shared Synthetic Inputs and Deterministic Fixtures

**Files:**
- Create: `apps/api/nim_gateway/smoke_inputs.py`
- Create: `tests/fixtures/nim/generate_fixtures.py`
- Create: `tests/fixtures/nim/manifest.yaml`
- Create: `tests/fixtures/nim/embed.json`, `rerank.json`, `rewrite.json`, `answer.json`, `verify.json`
- Test: `tests/test_nim_fixtures.py`

**Interfaces:**
- Produces: `build_smoke_requests(catalog: ContractCatalog) -> dict[Role, RequestSpec]` and fixture files with `schema_version`, `role`, `request`, and `response` roots.
- Fixture response root is `{status_code: int, headers: dict[str, str], body: object}`. No credential or live-provider payload is used.

- [ ] **Step 1: Write failing fixture integrity test**

Create `tests/test_nim_fixtures.py`:

```python
import json
from pathlib import Path

import yaml

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.roles import validate_response
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"


def test_five_synthetic_fixtures_match_builders_and_validators():
    manifest = yaml.safe_load((FIXTURES / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert set(manifest["fixtures"]) == set(ROLE_NAMES)
    requests = build_smoke_requests(load_contracts())

    for role in ROLE_NAMES:
        raw = json.loads((FIXTURES / manifest["fixtures"][role]).read_text(encoding="utf-8"))
        expected = requests[role]
        assert raw["schema_version"] == 1
        assert raw["role"] == role
        assert raw["request"] == {
            "model": expected.model,
            "method": expected.method,
            "url": expected.url,
            "body": expected.body,
        }
        assert raw["response"]["status_code"] == 200
        validated = validate_response(role, raw["response"]["body"])
        if role == "embed":
            assert validated.data["dimensions"] == 2
        elif role == "rerank":
            assert len(validated.data["rankings"]) == 2
        elif role == "answer":
            assert validated.data["answer"]["abstain"] is False
        elif role == "verify":
            assert len(validated.data["results"]) == 2
        else:
            assert validated.data["text"]
```

- [ ] **Step 2: Run RED fixture test**

```bash
conda run -n cv python -m pytest tests/test_nim_fixtures.py -q
```

Expected: FAIL during import because `smoke_inputs` does not exist.

- [ ] **Step 3: Define committed synthetic inputs**

Create `apps/api/nim_gateway/smoke_inputs.py`:

```python
"""Non-confidential P0 smoke inputs shared by fixture replay and authorized live runs."""

from apps.api.nim_gateway.contracts import ContractCatalog, Role
from apps.api.nim_gateway.roles import (
    RequestSpec,
    build_answer_request,
    build_embed_request,
    build_rerank_request,
    build_rewrite_request,
    build_verify_request,
)

EMBED_TEXT = "What makes a citation verifiable?"
RERANK_QUERY = "What does a GPU accelerate?"
RERANK_PASSAGES = ("A GPU accelerates parallel math.", "Rerankers score query-passage pairs.")
REWRITE_PRIOR_USER = "How do I speed up matrix work?"
REWRITE_PRIOR_ASSISTANT = "Use a GPU."
REWRITE_FOLLOW_UP = "Why is it faster?"
ANSWER_QUESTION = "What does a GPU accelerate?"
ANSWER_CONTEXT_ID = "C1"
ANSWER_CONTEXT_TEXT = "A GPU accelerates parallel math."
VERIFY_CLAIMS = ("A GPU accelerates parallel math.", "A GPU stores every document.")


def build_smoke_requests(catalog: ContractCatalog) -> dict[Role, RequestSpec]:
    return {
        "embed": build_embed_request(catalog.for_role("embed"), EMBED_TEXT),
        "rerank": build_rerank_request(catalog.for_role("rerank"), RERANK_QUERY, RERANK_PASSAGES),
        "rewrite": build_rewrite_request(
            catalog.for_role("rewrite"), REWRITE_PRIOR_USER, REWRITE_PRIOR_ASSISTANT, REWRITE_FOLLOW_UP
        ),
        "answer": build_answer_request(
            catalog.for_role("answer"), ANSWER_QUESTION, ANSWER_CONTEXT_ID, ANSWER_CONTEXT_TEXT
        ),
        "verify": build_verify_request(catalog.for_role("verify"), VERIFY_CLAIMS),
    }
```

- [ ] **Step 4: Generate five hand-authored synthetic response fixtures**

Create `tests/fixtures/nim/generate_fixtures.py` with complete response data below. Run it once to materialize JSON; never import or run it from pytest/CI.

```python
"""Generate deterministic synthetic P0 fixtures; never used by routine tests."""

import json
from pathlib import Path

import yaml

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests/fixtures/nim"
ANSWER = {
    "abstain": False,
    "abstain_reason": None,
    "summary": "A GPU accelerates parallel math.",
    "paragraphs": [[{
        "text": "A GPU accelerates parallel math.",
        "type": "claim",
        "chunk_ids": ["C1"],
        "quote": "A GPU accelerates parallel math.",
    }]],
}
VERDICTS = {
    "results": [
        {"claim_index": 0, "verdict": "supported", "reason": "The context states this directly."},
        {"claim_index": 1, "verdict": "unsupported", "reason": "The context makes no storage claim."},
    ]
}


def chat_body(model, content, *, reasoning=False):
    message = {"role": "assistant", "content": content}
    usage = {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}
    if reasoning:
        message["reasoning_content"] = "Synthetic verifier reasoning; not an instruction."
        usage["completion_tokens_details"] = {"reasoning_tokens": 4}
    return {
        "model": model,
        "choices": [{"finish_reason": "stop", "message": message}],
        "usage": usage,
    }


def main():
    requests = build_smoke_requests(load_contracts())
    responses = {
        "embed": {
            "model": requests["embed"].model,
            "data": [{"object": "embedding", "index": 0, "embedding": [0.25, -0.5]}],
            "usage": {"prompt_tokens": 4, "total_tokens": 4},
        },
        "rerank": {
            "model": requests["rerank"].model,
            "rankings": [{"index": 0, "logit": 3.25}, {"index": 1, "logit": -0.75}],
        },
        "rewrite": chat_body(requests["rewrite"].model, "Why does a GPU make matrix work faster?"),
        "answer": chat_body(requests["answer"].model, json.dumps(ANSWER, separators=(",", ":"))),
        "verify": chat_body(
            requests["verify"].model, json.dumps(VERDICTS, separators=(",", ":")), reasoning=True
        ),
    }
    manifest = {"schema_version": 1, "fixtures": {}}
    for role in ROLE_NAMES:
        request = requests[role]
        fixture = {
            "schema_version": 1,
            "role": role,
            "request": {"model": request.model, "method": request.method, "url": request.url, "body": request.body},
            "response": {
                "status_code": 200,
                "headers": {"content-type": "application/json", "x-request-id": f"fixture-{role}"},
                "body": responses[role],
            },
        }
        filename = f"{role}.json"
        (FIXTURES / filename).write_text(
            json.dumps(fixture, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
        )
        manifest["fixtures"][role] = filename
    (FIXTURES / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
```

Run:

```bash
conda run -n cv python -m tests.fixtures.nim.generate_fixtures
```

Expected: five JSON files and `manifest.yaml`; no network access, credentials, or provider output.

- [ ] **Step 5: Run GREEN fixture test and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_fixtures.py tests/test_nim_roles.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/fixtures/nim/generate_fixtures.py tests/test_nim_fixtures.py
```

Expected: 9 tests pass; Ruff reports no errors. Review generated JSON to confirm it contains only the synthetic strings above. Do not commit.

---

### Task 5: Authorized HTTPX Transport and Socket-Free Fixture Sender

**Files:**
- Create: `apps/api/nim_gateway/transport.py`
- Test: `tests/test_nim_transport.py`

**Interfaces:**
- Produces: `LIVE_REASON`, `TransportResponse`, `TransportFailure`, `Sender` protocol, `assert_p0_t04_live_allowed(settings)`, `HttpxSender(settings, transport=None)`, and `FixtureSender(fixture_dir)`.
- Both senders expose `send(request: RequestSpec) -> TransportResponse`; `HttpxSender` also exposes `close()` and context-manager methods.

- [ ] **Step 1: Write failing transport and authorization tests**

Create `tests/test_nim_transport.py`:

```python
import json
import math
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from apps.api.config import Settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import (
    LIVE_REASON,
    FixtureSender,
    HttpxSender,
    TransportFailure,
)

SECRET = "unit-test-secret-value"
FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"


def settings(**changes):
    values = {
        "environment": "test",
        "fixtures_only": False,
        "development_user_id": "dev-local",
        "log_level": "INFO",
        "nim_api_key": SECRET,
        "allow_live_nim": True,
        "live_call_reason": LIVE_REASON,
    }
    return Settings(**(values | changes))


def embed_request():
    return build_smoke_requests(load_contracts())["embed"]


def success_handler(request):
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert request.url == httpx.URL(embed_request().url)
    assert json.loads(request.content)["model"] == embed_request().model
    return httpx.Response(
        200,
        json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]},
        headers={"x-request-id": "mock-1", "set-cookie": "secret-cookie", "authorization": SECRET},
    )


def test_live_sender_builds_auth_internally_and_filters_response_headers():
    sender = HttpxSender(settings(), transport=httpx.MockTransport(success_handler))

    result = sender.send(embed_request())

    assert result.status_code == 200
    assert result.headers == {"content-type": "application/json", "x-request-id": "mock-1"}
    assert SECRET not in repr(result)
    assert "authorization" not in result.headers
    assert "set-cookie" not in result.headers
    sender.close()


def test_redirects_timeouts_and_environment_proxy_are_disabled():
    calls = 0

    def redirect_handler(request):
        nonlocal calls
        calls += 1
        assert request.extensions["timeout"] == {"connect": 10.0, "read": 180.0, "write": 30.0, "pool": 10.0}
        return httpx.Response(302, headers={"location": "https://example.invalid/steal"})

    sender = HttpxSender(settings(), transport=httpx.MockTransport(redirect_handler))
    result = sender.send(embed_request())
    assert result.status_code == 302
    assert calls == 1
    assert "location" not in result.headers
    assert sender._client.trust_env is False
    assert sender._client.follow_redirects is False
    sender.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"fixtures_only": True},
        {"allow_live_nim": False},
        {"nim_api_key": None},
        {"live_call_reason": ""},
        {"live_call_reason": "unauthorized procedure"},
    ],
)
def test_authorization_denial_happens_before_mock_handler(changes):
    calls = 0

    def forbidden_handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    sender = HttpxSender(settings(**changes), transport=httpx.MockTransport(forbidden_handler))
    with pytest.raises(HostedCallError):
        sender.send(embed_request())
    assert calls == 0
    sender.close()


def test_timeout_transport_and_invalid_json_fail_without_secret_leaks():
    def timeout_handler(request):
        raise httpx.ReadTimeout(f"timeout containing {SECRET}", request=request)

    sender = HttpxSender(settings(), transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(TransportFailure) as timeout:
        sender.send(embed_request())
    assert timeout.value.kind == "timeout"
    assert SECRET not in str(timeout.value)
    sender.close()

    sender = HttpxSender(
        settings(), transport=httpx.MockTransport(lambda request: httpx.Response(200, content=f"bad {SECRET}"))
    )
    with pytest.raises(TransportFailure) as invalid:
        sender.send(embed_request())
    assert invalid.value.kind == "invalid_json"
    assert SECRET not in invalid.value.body
    assert "[REDACTED]" in invalid.value.body
    sender.close()


def test_non_finite_request_never_reaches_handler():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    sender = HttpxSender(settings(), transport=httpx.MockTransport(handler))
    invalid = replace(embed_request(), body={"model": embed_request().model, "value": math.nan})
    with pytest.raises(TransportFailure) as failure:
        sender.send(invalid)
    assert failure.value.kind == "serialization_error"
    assert calls == 0
    sender.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://example.invalid/v1/embeddings"},
        {"model": "unapproved/model"},
        {"method": "GET"},
        {"body": {"model": "unapproved/model"}},
    ],
)
def test_route_model_and_method_escape_never_reaches_handler(changes):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    sender = HttpxSender(settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(TransportFailure) as failure:
        sender.send(replace(embed_request(), **changes))
    assert failure.value.kind == "contract_mismatch"
    assert calls == 0
    sender.close()


def test_fixture_sender_replays_all_five_roles_without_credentials():
    sender = FixtureSender(FIXTURES)
    for request in build_smoke_requests(load_contracts()).values():
        response = sender.send(request)
        assert response.status_code == 200
        assert response.headers["x-request-id"] == f"fixture-{request.role}"
    assert tuple(ROLE_NAMES) == ("embed", "rerank", "rewrite", "answer", "verify")


def test_fixture_sender_rejects_request_drift():
    sender = FixtureSender(FIXTURES)
    invalid = replace(embed_request(), body={})
    with pytest.raises(TransportFailure) as failure:
        sender.send(invalid)
    assert failure.value.kind == "fixture_mismatch"
```

- [ ] **Step 2: Run RED transport tests**

```bash
conda run -n cv python -m pytest tests/test_nim_transport.py -q
```

Expected: FAIL during import because `apps.api.nim_gateway.transport` does not exist; socket blocker remains active.

- [ ] **Step 3: Implement senders and safe response handling**

Create `apps/api/nim_gateway/transport.py`:

```python
"""Separate live HTTPX and fixture-only senders with secret-safe response metadata."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from apps.api.config import Settings
from apps.api.hosted_calls import HostedCallError, assert_hosted_call_allowed
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES, ROLE_NAMES
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.observability import redact

LIVE_REASON = "P0-T04 provider availability and contract validation"
MAX_ERROR_CHARACTERS = 16 * 1024
ALLOWED_RESPONSE_HEADERS = {
    "content-type",
    "retry-after",
    "x-nvidia-request-id",
    "x-nvidia-status",
    "x-request-id",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
}


class TransportFailure(RuntimeError):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.headers = headers or {}
        self.body = body


class TransportResponse:
    def __init__(self, status_code: int, headers: dict[str, str], body: Any) -> None:
        self.status_code = status_code
        self.headers = headers
        self.body = body


class Sender(Protocol):
    def send(self, request: RequestSpec) -> TransportResponse:
        """Send one already-built role request or return its matching fixture."""


def assert_p0_t04_live_allowed(settings: Settings) -> None:
    assert_hosted_call_allowed(settings)
    if settings.live_call_reason != LIVE_REASON:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {LIVE_REASON!r}")


def _json_bytes(value: dict[str, Any]) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TransportFailure("serialization_error", "Request is not finite, serializable JSON") from exc


def _headers(response: httpx.Response) -> dict[str, str]:
    return {key: value for key, value in response.headers.items() if key.lower() in ALLOWED_RESPONSE_HEADERS}


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant: {value}")


class HttpxSender:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._secrets = (settings.nim_api_key,) if settings.nim_api_key else ()
        self._timeout = httpx.Timeout(180.0, connect=10.0, write=30.0, pool=10.0)
        self._client = httpx.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=self._timeout,
            transport=transport,
        )

    def send(self, request: RequestSpec) -> TransportResponse:
        assert_p0_t04_live_allowed(self._settings)
        if (
            request.role not in ROLE_NAMES
            or request.model != EXPECTED_MODELS[request.role]
            or request.method != "POST"
            or request.url != EXPECTED_ROUTES[request.role]
            or request.body.get("model") != request.model
        ):
            raise TransportFailure("contract_mismatch", "Request differs from the approved role/model/route contract")
        content = _json_bytes(request.body)
        try:
            response = self._client.request(
                request.method,
                request.url,
                content=content,
                headers={
                    "Authorization": f"Bearer {self._settings.nim_api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise TransportFailure("timeout", "Hosted request timed out") from exc
        except httpx.HTTPError as exc:
            raise TransportFailure("transport_error", "Hosted HTTP transport failed") from exc

        headers = _headers(response)
        if not 200 <= response.status_code < 300:
            body = redact(response.text[:MAX_ERROR_CHARACTERS], secrets=self._secrets)
            return TransportResponse(response.status_code, headers, body)
        try:
            body = response.json(parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            sanitized = redact(response.text[:MAX_ERROR_CHARACTERS], secrets=self._secrets)
            raise TransportFailure(
                "invalid_json",
                "Hosted success response was not strict JSON",
                status_code=response.status_code,
                headers=headers,
                body=sanitized,
            ) from exc
        return TransportResponse(response.status_code, headers, redact(body, secrets=self._secrets))

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpxSender:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self._client.close()


class FixtureSender:
    def __init__(self, fixture_dir: Path) -> None:
        manifest = yaml.safe_load((fixture_dir / "manifest.yaml").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
            raise ValueError("Fixture manifest requires schema_version: 1")
        files = manifest.get("fixtures")
        if not isinstance(files, dict) or set(files) != set(ROLE_NAMES):
            raise ValueError("Fixture manifest must contain exactly the five roles")
        self._fixtures = {}
        for role, filename in files.items():
            if not isinstance(filename, str) or Path(filename).name != filename:
                raise ValueError("Fixture filenames must be local files")
            value = json.loads((fixture_dir / filename).read_text(encoding="utf-8"), parse_constant=_reject_constant)
            if value.get("role") != role or value.get("schema_version") != 1:
                raise ValueError(f"Fixture role/schema mismatch for {role}")
            self._fixtures[role] = value

    def send(self, request: RequestSpec) -> TransportResponse:
        fixture = self._fixtures[request.role]
        expected = fixture["request"]
        actual = {"model": request.model, "method": request.method, "url": request.url, "body": request.body}
        if actual != expected:
            raise TransportFailure("fixture_mismatch", f"Request does not match committed {request.role} fixture")
        response = fixture["response"]
        return TransportResponse(
            status_code=response["status_code"],
            headers={key: value for key, value in response["headers"].items() if key in ALLOWED_RESPONSE_HEADERS},
            body=copy.deepcopy(response["body"]),
        )
```

- [ ] **Step 4: Run GREEN transport tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_transport.py tests/test_nim_fixtures.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_transport.py
```

Expected: all selected tests pass under socket blocking; denied handlers and non-finite handlers report zero invocations. No live endpoint is contacted. Do not commit.

---

### Task 6: Gateway Results, Stop Conditions, and Fallback Metadata

**Files:**
- Create: `apps/api/nim_gateway/gateway.py`
- Test: `tests/test_nim_gateway.py`

**Interfaces:**
- Consumes: both sender implementations, `build_smoke_requests`, role validators, and existing recursive redaction.
- Produces: `RoleResult.to_dict()`, `NimGateway.execute(role)`, and `run_primary_roles(catalog, sender, *, secrets=(), reason="offline replay", on_result=None) -> list[RoleResult]`.
- `on_result` runs after every completed or skipped role so live artifacts persist before the next permitted call.

- [ ] **Step 1: Write failing orchestration tests**

Create `tests/test_nim_gateway.py`:

```python
import json
from pathlib import Path

import pytest

from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import FixtureSender, TransportFailure, TransportResponse

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"
SECRET = "gateway-unit-test-secret"


class MixedSender:
    def __init__(self, failures):
        self.failures = failures
        self.calls = []
        self.fixtures = FixtureSender(FIXTURES)

    def send(self, request):
        self.calls.append(request.role)
        failure = self.failures.get(request.role)
        if isinstance(failure, Exception):
            raise failure
        if isinstance(failure, int):
            return TransportResponse(failure, {"x-request-id": "mock-error"}, f"provider returned {SECRET}")
        response = self.fixtures.send(request)
        if request.role == "embed" and failure == "alias":
            response.body["model"] = "provider/model-alias"
        return response


def test_fixture_run_attempts_exactly_five_roles_and_captures_metadata():
    sender = MixedSender({})
    persisted = []
    results = run_primary_roles(
        load_contracts(), sender, secrets=(SECRET,), reason="offline replay", on_result=persisted.append
    )

    assert sender.calls == ["embed", "rerank", "rewrite", "answer", "verify"]
    assert [result.outcome for result in results] == ["passed"] * 5
    assert persisted == results
    assert results[0].to_dict()["validation"]["data"]["dimensions"] == 2
    assert results[2].to_dict()["finish_reason"] == "stop"
    assert results[4].to_dict()["reasoning"]["message_fields_present"] == ["reasoning_content"]
    assert all(result.latency_ms >= 0 for result in results)
    assert all(result.fallback["executed"] is False for result in results)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_and_rate_statuses_stop_later_calls_and_redact(status):
    sender = MixedSender({"rerank": status})
    results = run_primary_roles(load_contracts(), sender, secrets=(SECRET,), reason="authorized-test")

    assert sender.calls == ["embed", "rerank"]
    assert [result.outcome for result in results] == ["passed", "failed", "not_attempted", "not_attempted", "not_attempted"]
    assert results[1].stop_after is True
    assert results[2].error["kind"] == "not_attempted"
    serialized = json.dumps([result.to_dict() for result in results])
    assert SECRET not in serialized
    assert "[REDACTED]" in serialized


def test_non_stop_failure_continues_without_retry_and_records_answer_fallback():
    sender = MixedSender({"answer": 404})
    results = run_primary_roles(load_contracts(), sender)

    assert sender.calls == ["embed", "rerank", "rewrite", "answer", "verify"]
    assert results[3].outcome == "failed"
    assert results[3].fallback == {
        "triggered": True,
        "fallback_model": "llama-3.3-nemotron-super-49b-v1.5",
        "reason": "Super VL returned 404/410; review documented change or withdrawal fallback",
        "executed": False,
    }
    assert results[4].outcome == "passed"


def test_ultra_timeout_records_lightning_fallback_without_executing_it():
    sender = MixedSender({"verify": TransportFailure("timeout", "Hosted request timed out")})
    results = run_primary_roles(load_contracts(), sender)

    assert len(sender.calls) == 5
    assert results[4].outcome == "failed"
    assert results[4].fallback["triggered"] is True
    assert results[4].fallback["fallback_model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert results[4].fallback["executed"] is False


def test_response_model_alias_is_flagged_not_rewritten_or_hidden():
    sender = MixedSender({"embed": "alias"})
    result = run_primary_roles(load_contracts(), sender)[0]

    assert result.outcome == "passed"
    assert result.to_dict()["requested_model"] == "nvidia/nemotron-3.5-embed-8b"
    assert result.to_dict()["observed_model"] == "provider/model-alias"
    assert result.to_dict()["validation"]["model_match"] is False
    assert "response model differs from requested model" in result.to_dict()["validation"]["warnings"]
```

- [ ] **Step 2: Run RED gateway tests**

```bash
conda run -n cv python -m pytest tests/test_nim_gateway.py -q
```

Expected: FAIL during import because `apps.api.nim_gateway.gateway` does not exist.

- [ ] **Step 3: Implement typed results and serial execution**

Create `apps/api/nim_gateway/gateway.py`:

```python
"""Single P0 gateway boundary for metadata, redaction, failures, and serial role execution."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Literal

from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import ROLE_NAMES, ContractCatalog, ModelContract, Role
from apps.api.nim_gateway.roles import RequestSpec, ResponseValidationError, validate_response
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, Sender, TransportFailure
from apps.api.observability import redact

Outcome = Literal["passed", "failed", "not_attempted"]
STOP_STATUSES = {401, 403, 429}


def _safe_headers(headers: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() in ALLOWED_RESPONSE_HEADERS}


def no_fallback() -> dict[str, Any]:
    return {"triggered": False, "fallback_model": None, "reason": None, "executed": False}


@dataclass(frozen=True)
class RoleResult:
    contract: ModelContract
    outcome: Outcome
    procedure_reason: str
    request: RequestSpec | None = None
    started_at: str | None = None
    latency_ms: float | None = None
    status_code: int | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    response_body: Any = None
    validation: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    fallback: dict[str, Any] = field(default_factory=no_fallback)
    stop_after: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "task": "P0-T04",
            "reason": self.procedure_reason,
            "role": self.contract.role,
            "outcome": self.outcome,
            "started_at": self.started_at,
            "latency_ms": self.latency_ms,
            "request": None
            if self.request is None
            else {
                "method": self.request.method,
                "url": self.request.url,
                "body": self.request.body,
            },
            "requested_model": self.contract.model,
            "documented_version": self.contract.documented_version,
            "sources": asdict(self.contract.source),
            "status_code": self.status_code,
            "response_headers": self.response_headers,
            "response_body": self.response_body,
            "observed_model": self.validation.get("observed_model"),
            "usage": self.validation.get("usage"),
            "finish_reason": self.validation.get("finish_reason"),
            "reasoning": self.validation.get("reasoning", {}),
            "validation": self.validation,
            "error": self.error,
            "fallback": self.fallback,
        }


class NimGateway:
    def __init__(
        self,
        catalog: ContractCatalog,
        sender: Sender,
        *,
        secrets: tuple[str, ...] = (),
        procedure_reason: str = "offline replay",
        clock: Callable[[], datetime] | None = None,
        monotonic_clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.catalog = catalog
        self.sender = sender
        self.secrets = secrets
        self.procedure_reason = procedure_reason
        self.clock = clock or (lambda: datetime.now(UTC))
        self.monotonic_clock = monotonic_clock
        self.requests = build_smoke_requests(catalog)

    def execute(self, role: Role) -> RoleResult:
        contract = self.catalog.for_role(role)
        request = self.requests[role]
        started_at = self.clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")
        started = self.monotonic_clock()
        try:
            response = self.sender.send(request)
        except HostedCallError as exc:
            return self._failure(
                contract, request, started_at, started, "authorization", str(exc), stop_after=True
            )
        except TransportFailure as exc:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                exc.kind,
                str(exc),
                status_code=exc.status_code,
                headers=exc.headers,
                body=exc.body,
            )

        if not 200 <= response.status_code < 300:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                "http_error",
                f"Hosted endpoint returned HTTP {response.status_code}",
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
            )
        try:
            validated = validate_response(role, response.body)
        except ResponseValidationError as exc:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                "schema_mismatch",
                str(exc),
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
            )

        warnings = []
        model_match = None
        if validated.observed_model is None:
            warnings.append("response model not supplied")
        else:
            model_match = validated.observed_model == request.model
            if not model_match:
                warnings.append("response model differs from requested model")
        validation = {
            "status": "passed",
            "observed_model": validated.observed_model,
            "model_match": model_match,
            "usage": validated.usage,
            "finish_reason": validated.finish_reason,
            "reasoning": validated.reasoning,
            "data": validated.data,
            "warnings": warnings,
        }
        return RoleResult(
            contract=contract,
            outcome="passed",
            procedure_reason=self.procedure_reason,
            request=request,
            started_at=started_at,
            latency_ms=self._latency(started),
            status_code=response.status_code,
            response_headers=_safe_headers(response.headers),
            response_body=redact(response.body, secrets=self.secrets),
            validation=redact(validation, secrets=self.secrets),
        )

    def _latency(self, started: float) -> float:
        return round(max(0.0, self.monotonic_clock() - started) * 1000, 3)

    def _failure(
        self,
        contract: ModelContract,
        request: RequestSpec,
        started_at: str,
        started: float,
        kind: str,
        message: str,
        *,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
        stop_after: bool = False,
    ) -> RoleResult:
        fallback = no_fallback()
        if contract.role == "answer" and status_code in {404, 410}:
            fallback = {
                "triggered": True,
                "fallback_model": "llama-3.3-nemotron-super-49b-v1.5",
                "reason": "Super VL returned 404/410; review documented change or withdrawal fallback",
                "executed": False,
            }
        if contract.role == "verify" and (kind == "timeout" or status_code == 429):
            fallback = {
                "triggered": True,
                "fallback_model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "reason": "Ultra timed out or was rate limited; review Lightning with a lower claim batch size",
                "executed": False,
            }
        return RoleResult(
            contract=contract,
            outcome="failed",
            procedure_reason=self.procedure_reason,
            request=request,
            started_at=started_at,
            latency_ms=self._latency(started),
            status_code=status_code,
            response_headers=_safe_headers(headers or {}),
            response_body=redact(body, secrets=self.secrets),
            validation={"status": "failed", "observed_model": None, "model_match": None, "warnings": []},
            error=redact({"kind": kind, "message": message}, secrets=self.secrets),
            fallback=fallback,
            stop_after=stop_after or status_code in STOP_STATUSES,
        )


def not_attempted(contract: ModelContract, procedure_reason: str, stop_reason: str) -> RoleResult:
    return RoleResult(
        contract=contract,
        outcome="not_attempted",
        procedure_reason=procedure_reason,
        error={"kind": "not_attempted", "message": stop_reason},
        validation={"status": "not_attempted", "observed_model": None, "model_match": None, "warnings": []},
    )


def run_primary_roles(
    catalog: ContractCatalog,
    sender: Sender,
    *,
    secrets: tuple[str, ...] = (),
    reason: str = "offline replay",
    on_result: Callable[[RoleResult], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    monotonic_clock: Callable[[], float] = time.perf_counter,
) -> list[RoleResult]:
    gateway = NimGateway(
        catalog,
        sender,
        secrets=secrets,
        procedure_reason=reason,
        clock=clock,
        monotonic_clock=monotonic_clock,
    )
    results = []
    stop_reason = None
    for role in ROLE_NAMES:
        if stop_reason is None:
            result = gateway.execute(role)
            if result.stop_after:
                stop_reason = f"Stopped after {role}: {result.error['message']}"
        else:
            result = not_attempted(catalog.for_role(role), reason, stop_reason)
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results
```

- [ ] **Step 4: Run GREEN gateway tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_gateway.py tests/test_nim_transport.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_gateway.py
```

Expected: all selected tests pass; parametrized 401/403/429 cases each stop after two sends; timeout case makes five total sends and no fallback send. Do not commit.

---

### Task 7: Sanitized Evidence and Report Writer

**Files:**
- Create: `apps/api/nim_gateway/evidence.py`
- Test: `tests/test_nim_evidence.py`

**Interfaces:**
- Produces: `write_role_result(result, output_dir, secrets=()) -> Path`, `write_role_results(results, output_dir, secrets=()) -> dict[str, Path]`, `artifact_sha256(path) -> str`, and `write_live_report(results, artifact_paths, report_path, commands, runtime, offline_log, replay_log, secrets=()) -> Path`.
- `runtime` contains `generated_at`, `git_sha`, `python`, `platform`, and `dependencies`; `commands` contains `offline`, `replay`, and `live` exact strings.

- [ ] **Step 1: Write failing artifact tests**

Create `tests/test_nim_evidence.py`:

```python
import json
from pathlib import Path

from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.evidence import artifact_sha256, write_live_report, write_role_results
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import FixtureSender

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"
SECRET = "evidence-unit-test-secret"


class LeakyFixtureSender:
    def send(self, request):
        response = FixtureSender(FIXTURES).send(request)
        response.body["provider_note"] = f"Bearer {SECRET}"
        response.headers["authorization"] = SECRET
        return response


def test_live_evidence_is_complete_hashed_and_secret_free(tmp_path):
    results = run_primary_roles(load_contracts(), LeakyFixtureSender(), secrets=(SECRET,), reason="live-test")
    artifacts = write_role_results(results, tmp_path / "responses", secrets=(SECRET,))

    assert set(artifacts) == {"embed", "rerank", "rewrite", "answer", "verify"}
    for role, path in artifacts.items():
        text = path.read_text(encoding="utf-8")
        assert SECRET not in text
        value = json.loads(text)
        assert value["role"] == role
        assert value["outcome"] == "passed"
        assert value["request"]["body"]
        assert "authorization" not in value["response_headers"]
        assert len(artifact_sha256(path)) == 64

    report = tmp_path / "hosted_smoke.md"
    write_live_report(
        results,
        artifacts,
        report,
        commands={"offline": "conda run -n cv python scripts/check.py", "replay": "python -m apps.api.smoke_models", "live": "python -m apps.api.smoke_models --live"},
        runtime={
            "generated_at": "2026-12-02T00:00:00Z",
            "git_sha": "df3a87b529abc78e2c7dc8918dda7f4421357531",
            "python": "3.12.15",
            "platform": "unit-test",
            "dependencies": {"httpx": "0.28.1"},
        },
        offline_log="Offline checks passed; no hosted model procedure was invoked.",
        replay_log="embed: passed\nrerank: passed\nrewrite: passed\nanswer: passed\nverify: passed",
        secrets=(SECRET,),
    )
    text = report.read_text(encoding="utf-8")
    assert SECRET not in text
    assert "Attempted primary calls: **5**" in text
    assert "nvidia/nemotron-3.5-super-vl-120b-a12b" in text
    assert "reasoning_effort" in text
    assert "Nano" in text and "early access" in text
    assert "not production configuration" in text
    assert "SHA-256" in text
```

- [ ] **Step 2: Run RED evidence test**

```bash
conda run -n cv python -m pytest tests/test_nim_evidence.py -q
```

Expected: FAIL during import because `apps.api.nim_gateway.evidence` does not exist.

- [ ] **Step 3: Implement deterministic artifact and report writing**

Create `apps/api/nim_gateway/evidence.py`:

```python
"""Write sanitized P0 result artifacts and a source-linked, limitation-preserving report."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from apps.api.nim_gateway.gateway import RoleResult
from apps.api.observability import redact

MD_FENCE = chr(96) * 3


def _assert_secret_free(value: Any, secrets: tuple[str, ...]) -> None:
    serialized = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
    for secret in secrets:
        if secret and secret in serialized:
            raise ValueError("Refusing to persist unredacted configured secret")


def write_role_result(result: RoleResult, output_dir: Path, *, secrets: tuple[str, ...] = ()) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{result.contract.role}.json"
    payload = redact(result.to_dict(), secrets=secrets)
    serialized = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    _assert_secret_free(serialized, secrets)
    path.write_text(serialized, encoding="utf-8")
    _assert_secret_free(path.read_text(encoding="utf-8"), secrets)
    return path


def write_role_results(
    results: Sequence[RoleResult], output_dir: Path, *, secrets: tuple[str, ...] = ()
) -> dict[str, Path]:
    return {result.contract.role: write_role_result(result, output_dir, secrets=secrets) for result in results}


def artifact_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cell(value: Any) -> str:
    if value is None:
        return "not supplied"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_live_report(
    results: Sequence[RoleResult],
    artifact_paths: Mapping[str, Path],
    report_path: Path,
    *,
    commands: Mapping[str, str],
    runtime: Mapping[str, Any],
    offline_log: str,
    replay_log: str,
    secrets: tuple[str, ...] = (),
) -> Path:
    attempted = sum(result.outcome != "not_attempted" for result in results)
    lines = [
        "# P0-T04 hosted model smoke",
        "",
        f"Generated: `{runtime['generated_at']}`",
        f"Git SHA: `{runtime['git_sha']}`",
        f"Python: `{runtime['python']}`; platform: `{runtime['platform']}`",
        "",
        "## Commands",
        "",
        "Offline checks:",
        "",
        MD_FENCE + "bash",
        commands["offline"],
        MD_FENCE,
        "",
        "Offline replay:",
        "",
        MD_FENCE + "bash",
        commands["replay"],
        MD_FENCE,
        "",
        "Authorized live smoke:",
        "",
        MD_FENCE + "bash",
        commands["live"],
        MD_FENCE,
        "",
        "## Runtime identity",
        "",
        MD_FENCE + "json",
        json.dumps(runtime["dependencies"], indent=2, sort_keys=True),
        MD_FENCE,
        "",
        "## Five-role outcomes",
        "",
        f"Attempted primary calls: **{attempted}**; retries: **0**; fallback calls: **0**.",
        "",
        "| Role | Outcome | HTTP | Latency ms | Requested model | Observed model | Usage | Finish |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- |",
    ]
    for result in results:
        value = result.to_dict()
        lines.append(
            "| {role} | {outcome} | {status} | {latency} | {requested} | {observed} | {usage} | {finish} |".format(
                role=result.contract.role,
                outcome=result.outcome,
                status=_cell(result.status_code),
                latency=_cell(result.latency_ms),
                requested=result.contract.model,
                observed=_cell(value["observed_model"]),
                usage=_cell(value["usage"]),
                finish=_cell(value["finish_reason"]),
            )
        )

    lines.extend(["", "## Contracts, sources, and reasoning controls", ""])
    for result in results:
        contract = result.contract
        value = result.to_dict()
        lines.extend(
            [
                f"### {contract.role}",
                "",
                f"- Outcome: `{result.outcome}`; validation: `{value['validation']['status']}`.",
                f"- Documented version: `{contract.documented_version}`.",
                f"- Overview: {contract.source.overview_url}",
                f"- API reference: {contract.source.api_reference_url}",
                f"- Accessed: `{contract.source.accessed_on}`; overview update: `{contract.source.overview_updated_at}`; API update: `{contract.source.api_reference_updated_at}`.",
                f"- Method/route: `{contract.method} {contract.url}`.",
                f"- Available controls: `{json.dumps(dict(contract.controls), sort_keys=True)}`.",
                f"- Reasoning observed: `{json.dumps(value['reasoning'], sort_keys=True)}`.",
                f"- Validation findings: `{json.dumps(value['validation'], sort_keys=True)}`.",
                f"- Error: `{json.dumps(value['error'], sort_keys=True)}`.",
                f"- Fallback: `{json.dumps(value['fallback'], sort_keys=True)}`.",
                f"- Sanitized artifact: [{artifact_paths[contract.role].name}](model_responses/{artifact_paths[contract.role].name}).",
                "",
            ]
        )

    lines.extend(
        [
            "## Answer JSON and source discrepancies",
            "",
            "Super VL answer used `response_format.type=json_schema`, `reasoning_effort=none`, and the strict PRD-shaped smoke schema. Its role outcome above states whether returned content parsed and validated. This is one shape sample, not production citation-quality evidence.",
            "",
            "Lightning API-reference descriptive text mentions Nano while the exact request schema/example identifies Lightning; the request retained `nvidia/nemotron-3.5-lightning-30b-a3b`. Its overview version is `1.0-preview (08/11/2026)`.",
            "",
            "Super VL overview text still says early access while Model Version says GA. This label discrepancy is not treated as withdrawal or an automatic fallback.",
            "",
            "Ultra structured output is documented unsupported; verifier JSON was prompted and manually parsed without Markdown-fence stripping or repair. `max_tokens=2048` is an overall completion cap, not a dedicated reasoning-budget field.",
            "",
            "## Offline check output",
            "",
            MD_FENCE + "text",
            redact(offline_log, secrets=secrets),
            MD_FENCE,
            "",
            "## Offline replay output",
            "",
            MD_FENCE + "text",
            redact(replay_log, secrets=secrets),
            MD_FENCE,
            "",
            "## SHA-256 inventory",
            "",
            "| Artifact | SHA-256 |",
            "| --- | --- |",
        ]
    )
    for role, path in artifact_paths.items():
        _assert_secret_free(path.read_text(encoding="utf-8"), secrets)
        lines.append(f"| `model_responses/{path.name}` | `{artifact_sha256(path)}` |")
    lines.extend(
        [
            "",
            "## Secret/header review and limitations",
            "",
            "Artifacts were reloaded and checked for configured secrets after recursive redaction. Only transport-allowlisted response headers were eligible for persistence; request headers and environment were never included.",
            "",
            "Smoke numeric values are not production configuration or PRD-derived latency SLOs. Tiny fixture vectors do not establish native dimensions. One live sample does not establish quality, score calibration, capacity, token limits, production concurrency, endpoint terms, privacy terms, or D-P0-02 resolution. Failed and not-attempted roles block P0-T04 completion pending primary evidence or separately authorized fallback evidence.",
            "",
        ]
    )
    report = redact("\n".join(lines), secrets=secrets)
    _assert_secret_free(report, secrets)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    _assert_secret_free(report_path.read_text(encoding="utf-8"), secrets)
    return report_path
```

- [ ] **Step 4: Run GREEN evidence tests and checkpoint**

```bash
conda run -n cv python -m pytest tests/test_nim_evidence.py tests/test_nim_gateway.py -q
conda run -n cv python -m ruff check apps/api/nim_gateway tests/test_nim_evidence.py
conda run -n cv python -c "from pathlib import Path; from scripts.check import scan_for_whitespace; assert not scan_for_whitespace([Path('apps/api/nim_gateway/evidence.py')])"
```

Expected: all selected tests pass; Ruff and whitespace scan report no errors. No live files are written outside pytest temporary directories. Do not commit.

---

### Task 8: Offline-Default Smoke CLI and Live Preflight

**Files:**
- Create: `apps/api/smoke_models.py`
- Modify: `apps/api/nim_gateway/evidence.py`
- Test: `tests/test_smoke_models.py`

**Interfaces:**
- Produces: `main(argv: Sequence[str] | None = None) -> int`.
- Replay command: `conda run -n cv python -m apps.api.smoke_models`.
- Live command: `conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml`.
- Live reads only `proof/P0/t04_offline_check.log` and `proof/P0/t04_replay.log` as prior-check evidence; their success markers are mandatory.

- [ ] **Step 1: Write failing CLI tests**

Create `tests/test_smoke_models.py`:

```python
import json
from pathlib import Path

import pytest

from apps.api import smoke_models
from apps.api.nim_gateway.transport import LIVE_REASON, FixtureSender

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"
SECRET = "cli-unit-test-secret"


class FakeLiveSender:
    instances = []

    def __init__(self, settings):
        self.settings = settings
        self.calls = []
        self.fixtures = FixtureSender(FIXTURES)
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return None

    def send(self, request):
        self.calls.append(request.role)
        return self.fixtures.send(request)


def test_default_replay_has_five_passes_without_live_credentials(monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)

    assert smoke_models.main([]) == 0

    output = capsys.readouterr().out
    assert "Offline replay passed; five roles; zero hosted calls." in output
    assert SECRET not in output
    assert [line.split(":")[0] for line in output.splitlines()[:5]] == ["embed", "rerank", "rewrite", "answer", "verify"]


def test_live_rejects_tracked_config_before_sender_construction(monkeypatch, capsys):
    constructed = False

    def forbidden_sender(settings):
        nonlocal constructed
        constructed = True
        raise AssertionError("sender must not be constructed")

    monkeypatch.setattr(smoke_models, "HttpxSender", forbidden_sender)
    assert smoke_models.main(["--live", "--settings", "config/settings.yaml"]) == 2
    assert constructed is False
    assert "storage/" in capsys.readouterr().err


def prepare_live_files(monkeypatch, tmp_path):
    config = tmp_path / "p0-t04-live.yaml"
    config.write_text("environment: development\nfixtures_only: false\ndevelopment_user_id: dev-local\nlog_level: INFO\n", encoding="utf-8")
    offline = tmp_path / "offline.log"
    replay = tmp_path / "replay.log"
    offline.write_text("Offline checks passed; no hosted model procedure was invoked.\n", encoding="utf-8")
    replay.write_text(
        "embed: passed\nrerank: passed\nrewrite: passed\nanswer: passed\nverify: passed\nOffline replay passed; five roles; zero hosted calls.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(smoke_models, "LIVE_SETTINGS_ROOT", tmp_path)
    monkeypatch.setattr(smoke_models, "OFFLINE_LOG", offline)
    monkeypatch.setattr(smoke_models, "REPLAY_LOG", replay)
    monkeypatch.setattr(smoke_models, "LIVE_OUTPUT", tmp_path / "responses")
    monkeypatch.setattr(smoke_models, "LIVE_REPORT", tmp_path / "hosted_smoke.md")
    monkeypatch.setattr(smoke_models, "_git_sha", lambda: "test-sha")
    monkeypatch.setattr(smoke_models, "_git_dirty", lambda: True)
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", LIVE_REASON)
    return config


def test_gated_live_path_runs_five_primary_calls_and_persists_proof(monkeypatch, tmp_path):
    config = prepare_live_files(monkeypatch, tmp_path)
    FakeLiveSender.instances = []
    monkeypatch.setattr(smoke_models, "HttpxSender", FakeLiveSender)

    assert smoke_models.main(["--live", "--settings", str(config)]) == 0

    assert FakeLiveSender.instances[0].calls == ["embed", "rerank", "rewrite", "answer", "verify"]
    artifacts = sorted((tmp_path / "responses").glob("*.json"))
    assert len(artifacts) == 5
    assert all(json.loads(path.read_text(encoding="utf-8"))["outcome"] == "passed" for path in artifacts)
    report = (tmp_path / "hosted_smoke.md").read_text(encoding="utf-8")
    assert "Attempted primary calls: **5**" in report
    assert "Working tree dirty: `True`" in report
    assert SECRET not in report


def test_missing_successful_offline_log_blocks_all_calls(monkeypatch, tmp_path, capsys):
    config = prepare_live_files(monkeypatch, tmp_path)
    (tmp_path / "offline.log").write_text("failed\n", encoding="utf-8")
    FakeLiveSender.instances = []
    monkeypatch.setattr(smoke_models, "HttpxSender", FakeLiveSender)

    assert smoke_models.main(["--live", "--settings", str(config)]) == 2

    assert FakeLiveSender.instances == []
    assert "offline check evidence" in capsys.readouterr().err
```

- [ ] **Step 2: Run RED CLI tests**

```bash
conda run -n cv python -m pytest tests/test_smoke_models.py -q
```

Expected: FAIL during import because `apps.api.smoke_models` does not exist.

- [ ] **Step 3: Add dirty-state reporting to evidence**

In `write_live_report`, insert immediately after the Git SHA metadata line:

```python
        f"Working tree dirty: `{runtime.get('git_dirty', 'not recorded')}`",
```

This prevents an uncommitted live implementation from being described as clean code at the recorded HEAD.

- [ ] **Step 4: Implement CLI and mandatory preflight**

Create `apps/api/smoke_models.py`:

```python
"""Replay five synthetic NIM roles by default; live use is a separate explicit procedure."""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from apps.api.config import ConfigurationError, Settings, load_settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import ContractError, load_contracts
from apps.api.nim_gateway.evidence import write_live_report, write_role_result
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import (
    LIVE_REASON,
    FixtureSender,
    HttpxSender,
    assert_p0_t04_live_allowed,
)
from apps.api.observability import redact

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim"
LIVE_SETTINGS_ROOT = ROOT / "storage"
LIVE_OUTPUT = ROOT / "proof/P0/model_responses"
LIVE_REPORT = ROOT / "proof/P0/hosted_smoke.md"
OFFLINE_LOG = ROOT / "proof/P0/t04_offline_check.log"
REPLAY_LOG = ROOT / "proof/P0/t04_replay.log"
OFFLINE_COMMAND = "set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/t04_offline_check.log"
REPLAY_COMMAND = (
    "set -o pipefail; conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/t04_replay.log"
)
LIVE_COMMAND = (
    "CITERAG_ALLOW_LIVE_NIM=true "
    "CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' "
    "conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml"
)
OFFLINE_SUCCESS = "Offline checks passed; no hosted model procedure was invoked."
REPLAY_SUCCESS = "Offline replay passed; five roles; zero hosted calls."


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="run the separately authorized five-primary-call procedure")
    parser.add_argument("--settings", type=Path, default=ROOT / "config/settings.yaml")
    return parser


def _secrets(settings: Settings) -> tuple[str, ...]:
    return (settings.nim_api_key,) if settings.nim_api_key else ()


def _print_summary(results) -> None:
    for result in results:
        print(f"{result.contract.role}: {result.outcome}")


def _git_sha() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _git_dirty() -> bool:
    result = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return bool(result.stdout.strip())


def _runtime() -> dict[str, object]:
    dependencies = {
        name: version(name)
        for name in ["anyio", "certifi", "h11", "httpcore", "httpx", "idna", "PyYAML", "typing_extensions"]
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "git_sha": _git_sha(),
        "git_dirty": _git_dirty(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
        "dependencies": dependencies,
    }


def _read_successful_logs() -> tuple[str, str]:
    offline = OFFLINE_LOG.read_text(encoding="utf-8") if OFFLINE_LOG.is_file() else ""
    replay = REPLAY_LOG.read_text(encoding="utf-8") if REPLAY_LOG.is_file() else ""
    if OFFLINE_SUCCESS not in offline:
        raise ValueError(f"Missing successful offline check evidence in {OFFLINE_LOG}")
    if REPLAY_SUCCESS not in replay or not all(f"{role}: passed" in replay for role in ["embed", "rerank", "rewrite", "answer", "verify"]):
        raise ValueError(f"Missing successful five-role replay evidence in {REPLAY_LOG}")
    return offline, replay


def _load_live_settings(path: Path) -> Settings:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    assert_p0_t04_live_allowed(settings)
    return settings


def _replay() -> int:
    settings = load_settings(ROOT / "config/settings.yaml", environ={})
    if not settings.fixtures_only:
        raise ConfigurationError("Offline replay requires tracked fixtures_only: true")
    results = run_primary_roles(load_contracts(), FixtureSender(FIXTURES), reason="offline replay")
    _print_summary(results)
    passed = all(result.outcome == "passed" for result in results)
    if passed:
        print(REPLAY_SUCCESS)
    return 0 if passed else 1


def _live(settings_path: Path) -> int:
    settings = _load_live_settings(settings_path)
    offline_log, replay_log = _read_successful_logs()
    catalog = load_contracts()
    secrets = _secrets(settings)

    def persist(result) -> None:
        write_role_result(result, LIVE_OUTPUT, secrets=secrets)

    with HttpxSender(settings) as sender:
        results = run_primary_roles(
            catalog,
            sender,
            secrets=secrets,
            reason=LIVE_REASON,
            on_result=persist,
        )
    artifacts = {result.contract.role: LIVE_OUTPUT / f"{result.contract.role}.json" for result in results}
    write_live_report(
        results,
        artifacts,
        LIVE_REPORT,
        commands={"offline": OFFLINE_COMMAND, "replay": REPLAY_COMMAND, "live": LIVE_COMMAND},
        runtime=_runtime(),
        offline_log=offline_log,
        replay_log=replay_log,
        secrets=secrets,
    )
    _print_summary(results)
    print(f"Report: {LIVE_REPORT}")
    return 0 if all(result.outcome == "passed" for result in results) else 2


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _live(args.settings) if args.live else _replay()
    except (ConfigurationError, ContractError, HostedCallError, OSError, ValueError) as exc:
        key = os.environ.get("NVIDIA_API_KEY")
        message = redact(str(exc), secrets=(key,) if key else ())
        print(f"ERROR: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run GREEN CLI tests and direct replay**

```bash
conda run -n cv python -m pytest tests/test_smoke_models.py tests/test_nim_evidence.py -q
conda run -n cv python -m ruff check apps/api apps/worker tests/test_smoke_models.py
conda run -n cv python -m apps.api.smoke_models
```

Expected: all selected tests pass; Ruff reports no errors; direct replay prints five `passed` roles and `Offline replay passed; five roles; zero hosted calls.` without credentials. Do not run `--live` yet. Do not commit.

---

### Task 9: Documentation and Complete Offline Gate

**Files:**
- Create: `apps/api/nim_gateway/README.md`
- Modify: `TASKS.md:73-82`
- Create: `proof/P0/t04_offline_check.log`
- Create: `proof/P0/t04_replay.log`

**Interfaces:**
- Produces successful log markers required by `smoke_models.py` live preflight.
- No hosted call is permitted in this task.

- [ ] **Step 1: Document one replay path and one live path**

Create `apps/api/nim_gateway/README.md`:

~~~markdown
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
~~~

- [ ] **Step 2: Mark only evidence-backed offline steps**

After contracts and gateway checks pass, check P0-T04 step boxes 1 and 2 in `TASKS.md`. Leave live/fallback boxes 3 and 4 unchecked and status `in_progress`.

- [ ] **Step 3: Verify locked runtime and dependency consistency before live flags**

```bash
conda run -n cv python scripts/bootstrap.py --check-only
conda run -n cv python -c "from importlib.metadata import version; expected={'anyio':'4.15.1','certifi':'2026.10.23','h11':'0.16.0','httpcore':'1.0.9','httpx':'0.28.1','idna':'3.20','typing_extensions':'4.16.0'}; actual={name:version(name) for name in expected}; assert actual==expected,(actual,expected); print(actual)"
conda run -n cv python -m pip check
```

Expected: Python `3.12.15`, Node `24.13.0`, npm `11.6.2`; exact dependency dictionary matches. `pip check` must show no HTTPX/AnyIO dependency breakage. If unrelated pre-existing Conda conflicts appear, preserve their exact output in the report and do not claim to have fixed them; investigate any new HTTPX-related conflict before continuing.

- [ ] **Step 4: Run full offline check and capture required log**

Ensure `CITERAG_ALLOW_LIVE_NIM` is not enabled in the launching environment, then run from Bash:

```bash
set -o pipefail
conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/t04_offline_check.log
```

Expected: Ruff passes, all pytest tests pass under socket blocking, secret/whitespace/browser/diff checks pass, final line `Offline checks passed; no hosted model procedure was invoked.`

- [ ] **Step 5: Run direct replay and capture required log**

```bash
set -o pipefail
conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/t04_replay.log
```

Expected: five `passed` lines followed by `Offline replay passed; five roles; zero hosted calls.` and exit 0. No `NVIDIA_API_KEY` is needed or printed.

- [ ] **Step 6: Recheck repository hygiene after logs**

```bash
git diff --check
conda run -n cv python -c "from pathlib import Path; from scripts.check import scan_for_secrets,scan_for_whitespace; paths=[Path('apps/api/nim_gateway/README.md'),Path('docs/superpowers/specs/2026-12-01-p0-t04-hosted-smoke-design.md'),Path('docs/superpowers/plans/2026-12-02-p0-t04-hosted-smoke.md')]; assert not scan_for_secrets(paths); assert not scan_for_whitespace(paths); print('plan/spec/README hygiene passed')"
```

Expected: no diff errors; `plan/spec/README hygiene passed`. Review `git status --short` for intended P0-T04 files only. Do not commit and do not run live until user confirms local key readiness.

---

### Task 10: One Authorized Live Run and Independent Proof Verification

**Files:**
- Create: `storage/p0-t04-live.yaml` (ignored, local only)
- Create: `proof/P0/model_responses/{embed,rerank,rewrite,answer,verify}.json`
- Create: `proof/P0/hosted_smoke.md`
- Create: `proof/P0/verify_hosted_smoke.py`
- Create: `proof/P0/t04_live_verification.log`
- Modify: `TASKS.md:73-84`

**Interfaces:**
- Consumes: successful Task 9 logs and locally supplied `NVIDIA_API_KEY`.
- Produces: exactly five explicit role outcomes, at most five attempted primary calls, sanitized artifacts, and independent verification output.
- No fallback/retry interface is invoked.

- [ ] **Step 1: Confirm credential readiness without reading or printing the key**

Pause after Task 9. Tell user to set `NVIDIA_API_KEY` locally in the environment used by this session and confirm readiness; never ask them to paste it. After confirmation, run only:

```bash
conda run -n cv python -c "import os; assert os.environ.get('NVIDIA_API_KEY'), 'NVIDIA_API_KEY is absent; zero hosted calls made'; print('NVIDIA_API_KEY present')"
```

Expected: `NVIDIA_API_KEY present`. If absent, stop with zero hosted calls; do not print environment contents.

- [ ] **Step 2: Create ignored local live config**

Verify `storage/` is ignored, then create `storage/p0-t04-live.yaml`:

```yaml
environment: development
fixtures_only: false
development_user_id: dev-local
log_level: INFO
```

```bash
git check-ignore -v storage/p0-t04-live.yaml
```

Expected: Git reports the `storage/` ignore rule. Never create a tracked live override or modify `config/settings.yaml`.

- [ ] **Step 3: Run the authorized procedure once**

From Bash at repository root:

```bash
CITERAG_ALLOW_LIVE_NIM=true CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml
```

Expected: serial embed/rerank/rewrite/answer/verify outcomes, five JSON artifacts, and `proof/P0/hosted_smoke.md`. Exit 0 only if all five primary roles pass. A provider failure gives nonzero exit with evidence; 401/403/429 marks later roles `not_attempted`.

**Stop authorization after this command.** If any provider request was sent, do not execute the live command again without new user authorization—even if a role failed. A preflight failure with evidence of zero sends may be corrected without consuming a model retry, but preserve that distinction.

- [ ] **Step 4: Write independent offline proof verifier**

Create `proof/P0/verify_hosted_smoke.py`:

```python
"""Independently verify P0-T04 artifacts without opening sockets or reading provider credentials."""

import json
import os
import re
from pathlib import Path

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.evidence import artifact_sha256
from apps.api.nim_gateway.roles import validate_response
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, LIVE_REASON
from scripts.check import scan_for_secrets, scan_for_whitespace

ROOT = Path(__file__).resolve().parents[2]
RESPONSES = ROOT / "proof/P0/model_responses"
REPORT = ROOT / "proof/P0/hosted_smoke.md"
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")


def main():
    expected_requests = build_smoke_requests(load_contracts())
    results = {}
    for role in ROLE_NAMES:
        path = RESPONSES / f"{role}.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        assert value["schema_version"] == 1 and value["task"] == "P0-T04"
        assert value["role"] == role and value["reason"] == LIVE_REASON
        assert value["outcome"] in {"passed", "failed", "not_attempted"}
        assert value["fallback"]["executed"] is False
        assert set(value["response_headers"]) <= ALLOWED_RESPONSE_HEADERS
        if value["outcome"] == "not_attempted":
            assert value["request"] is None and value["status_code"] is None
            assert value["error"]["kind"] == "not_attempted"
        else:
            expected = expected_requests[role]
            assert value["request"] == {"method": expected.method, "url": expected.url, "body": expected.body}
            assert value["requested_model"] == expected.model
            assert value["latency_ms"] is not None and value["latency_ms"] >= 0
            if value["outcome"] == "passed":
                assert 200 <= value["status_code"] < 300
                validate_response(role, value["response_body"])
            else:
                assert value["error"] is not None
        results[role] = value

    attempted = sum(value["outcome"] != "not_attempted" for value in results.values())
    assert attempted <= 5
    report = REPORT.read_text(encoding="utf-8")
    assert f"Attempted primary calls: **{attempted}**" in report
    hashes = dict(re.findall(r"\| `model_responses/(\w+\.json)` \| `([0-9a-f]{64})` \|", report))
    assert set(hashes) == {f"{role}.json" for role in ROLE_NAMES}
    for filename, expected_hash in hashes.items():
        assert artifact_sha256(RESPONSES / filename) == expected_hash

    proof_paths = [REPORT, *(RESPONSES / f"{role}.json" for role in ROLE_NAMES)]
    assert not scan_for_secrets(proof_paths)
    assert not scan_for_whitespace(proof_paths)
    key = os.environ.get("NVIDIA_API_KEY")
    for path in proof_paths:
        text = path.read_text(encoding="utf-8")
        assert not UNREDACTED_BEARER.search(text), f"Unredacted bearer value in {path.name}"
        if key:
            assert key not in text, f"Configured credential in {path.name}"
    print(f"Verified {len(results)} role outcomes; attempted primary calls: {attempted}; retries/fallback calls: 0")
    print("Request shapes, response validators, allowlisted headers, links, hashes, and secret scans passed")
    for role, value in results.items():
        print(f"{role}: {value['outcome']}; HTTP {value['status_code']}; latency_ms {value['latency_ms']}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Run independent verification and routine secret scans**

```bash
set -o pipefail
conda run -n cv python proof/P0/verify_hosted_smoke.py 2>&1 | tee proof/P0/t04_live_verification.log
git diff --check
conda run -n cv python -c "from pathlib import Path; from scripts.check import scan_for_secrets; paths=[Path('proof/P0/hosted_smoke.md'),*Path('proof/P0/model_responses').glob('*.json')]; findings=scan_for_secrets(paths); assert not findings,findings; print('live proof secret scan passed')"
```

Expected: five explicit outcomes, attempted count no greater than five, zero fallback/retry calls, valid request/response shapes for passed roles, matching hashes, and no secret/whitespace findings. If verification fails, preserve evidence and mark task blocked; do not rerun live calls.

- [ ] **Step 6: Set honest task status and run final offline check**

If all five primaries passed and verification succeeded:

- Check P0-T04 step boxes 3 and 4.
- Change `Proof (planned)` to `Proof`, linking `hosted_smoke.md`, `model_responses/`, and `t04_live_verification.log`.
- Set status `in_review`, not `done`: acceptance evidence exists, but repository rules require committed proof and no commit is authorized.
- Leave D-P0-02 open and do not claim production limits/quality/terms.

If any primary failed or was not attempted:

- Set status `blocked`, preserve failing/not-attempted outcomes and fallback triggers, and leave completion boxes unchecked.
- Request separate fallback or rerun authorization if needed; do not claim acceptance.

Then ensure live opt-in is not set in the routine environment and run:

```bash
conda run -n cv python scripts/check.py
```

Expected: all routine checks pass with live opt-in disabled. Any source/proof failure must be fixed without editing sanitized provider evidence to hide a failure; regenerated proof may come only from already recorded sanitized artifacts, not new calls.

- [ ] **Step 7: Stop at P0-T04 review gate**

Summarize exact offline results, live attempted count, five outcomes, latency/status/model/JSON/reasoning findings, fallback triggers, secret/hash verification, and current `in_review` or `blocked` status. State explicitly that no commit/push occurred and no commit is authorized. Do not start P0-T05.

---
