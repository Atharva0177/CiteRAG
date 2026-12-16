# P0-T05 Request and Response Contract Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 3–5 of the final plan. Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generalize existing validators, add bounded request builders, and produce strict input-indexed measurements without changing P0-T04 defaults or accepting malformed provider responses.

**Architecture:** Extend `roles.py` rather than duplicate validators. Put multi-input request construction and measurement in `capabilities.py`; reuse `RequestSpec`, `ValidatedResponse`, finite-number checks, and existing contract models/routes. Keep artifact-level aggregation in the later evidence task; this fragment supplies the raw validation mappings it consumes.

**Tech Stack:** Python 3.13 standard library, Conda `cv`, pytest, existing typed NIM contracts and validators.

## Global Constraints

- Execute only after Tasks 1–2 and final-plan approval; work inline in Conda `cv`.
- Default calls remain `validate_embed_response(body, expected_count=1)` and `validate_rerank_response(body, expected_count=2)`.
- Preserve P0-T04 request builders, dispatcher behavior, fixtures, reports, and immutable proof.
- Embed requests omit `dimensions`, use native float output, and default to contract `truncate=NONE`; `END` is available only for the explicit boundary probe.
- Reject empty/whitespace text, empty batches, non-string entries, invalid flags, invalid counts, non-finite values, inconsistent dimensions, duplicate/missing indices, and ascending rerank logits.
- Never assume response-array order equals input order. Preserve response order and separately map vectors by original index.
- Rerank indices cover every original candidate exactly once; raw logits remain non-increasing and adjacent equal logits are recorded as ties.
- Every successful live embed measurement passes `expected_dimension=4096`; `None` is reserved for tiny offline fixtures.
- No hosted calls, commits, pushes, PRs, production chunking, retrieval integration, or later-task work.
- Coverage: SC-03, SC-07, SC-08, SC-10, SC-11, SC-12, SC-13, SC-14, and SC-47. SC-30 aggregation consumes these measurements in Step 9.

---

### Task 3: Generalize embed and rerank validators while preserving defaults

**Files:**
- Modify: `apps/api/nim_gateway/roles.py:103-164`
- Create: `tests/test_p0_t05_capabilities.py`
- Regression: `tests/test_nim_roles.py`, `tests/test_nim_gateway.py`, `tests/test_nim_fixtures.py`

**Interfaces:**
- Consumes: existing `_object`, `_list`, `_number`, `_observed_model`, `_usage`, `ResponseValidationError`, and `ValidatedResponse`.
- Produces:

```python
def validate_embed_response(
    body: Mapping[str, Any], *, expected_count: int = 1
) -> ValidatedResponse:
    ...  # data = {"indices": response_order_indices, "dimensions": consistent_dimension}


def validate_rerank_response(
    body: Mapping[str, Any], *, expected_count: int = 2
) -> ValidatedResponse:
    ...  # data = {"rankings": response_order_rankings, "tied_index_pairs": adjacent_equal_index_pairs}
```

- [ ] **Step 1: Write failing count, ordering, tie, and malformed-response tests**

Create `tests/test_p0_t05_capabilities.py` with:

```python
import math

import pytest

from apps.api.nim_gateway.roles import (
    ResponseValidationError,
    validate_embed_response,
    validate_rerank_response,
)


def _entry(index, dimension=2):
    return {"index": index, "embedding": [float(index), 1.0][:dimension]}


@pytest.mark.parametrize("count", [1, 2, 4, 8, 16, 32])
def test_embed_validator_accepts_expected_count_and_preserves_response_order(count):
    entries = [_entry(index) for index in reversed(range(count))]

    result = validate_embed_response({"data": entries}, expected_count=count)

    assert result.data == {
        "indices": list(reversed(range(count))),
        "dimensions": 2,
    }


def test_embed_default_retains_exact_p0_t04_data_shape():
    result = validate_embed_response({"data": [_entry(0)]})

    assert result.data == {"indices": [0], "dimensions": 2}


@pytest.mark.parametrize(
    ("entries", "match"),
    [
        ([_entry(0)], "exactly 2"),
        ([_entry(0), _entry(0)], "unique"),
        ([_entry(0), _entry(2)], "original input index"),
        ([_entry(0), {"index": True, "embedding": [1.0, 2.0]}], "original input index"),
        ([_entry(0), {"index": 1, "embedding": []}], "must not be empty"),
        ([_entry(0), {"index": 1, "embedding": [1.0]}], "consistent dimension"),
        ([_entry(0), {"index": 1, "embedding": [math.inf, 0.0]}], "finite"),
    ],
)
def test_embed_validator_rejects_count_index_dimension_and_number_defects(entries, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_embed_response({"data": entries}, expected_count=2)


@pytest.mark.parametrize("count", [1, 2, 6, 30, 31])
def test_rerank_validator_accepts_expected_counts_and_original_indices(count):
    rankings = [{"index": index, "logit": float(index + 1)} for index in reversed(range(count))]

    result = validate_rerank_response({"rankings": rankings}, expected_count=count)

    assert result.data["rankings"] == rankings
    assert result.data["tied_index_pairs"] == []


def test_rerank_validator_allows_adjacent_ties_and_records_original_index_pairs():
    result = validate_rerank_response(
        {"rankings": [{"index": 2, "logit": 3.0}, {"index": 0, "logit": 3.0}, {"index": 1, "logit": -1.0}]},
        expected_count=3,
    )

    assert result.data["tied_index_pairs"] == [[2, 0]]


@pytest.mark.parametrize(
    ("rankings", "match"),
    [
        ([{"index": 0, "logit": 1.0}], "exactly 2"),
        ([{"index": 0, "logit": 2.0}, {"index": 0, "logit": 1.0}], "unique"),
        ([{"index": 0, "logit": 2.0}, {"index": 2, "logit": 1.0}], "original input index"),
        ([{"index": 0, "logit": -1.0}, {"index": 1, "logit": 1.0}], "descending"),
        ([{"index": 0, "logit": math.nan}, {"index": 1, "logit": 1.0}], "finite"),
    ],
)
def test_rerank_validator_rejects_count_index_order_and_number_defects(rankings, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_rerank_response({"rankings": rankings}, expected_count=2)


@pytest.mark.parametrize("count", [0, -1, True, 1.5])
def test_validators_reject_invalid_expected_count_before_reading_entries(count):
    with pytest.raises(ValueError, match="expected_count"):
        validate_embed_response({}, expected_count=count)
    with pytest.raises(ValueError, match="expected_count"):
        validate_rerank_response({}, expected_count=count)
```

- [ ] **Step 2: Run new tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: failures show `TypeError` for unexpected `expected_count`; tie and multi-count assertions cannot pass with fixed one/two-entry validators. Existing P0-T04 tests are not changed to create GREEN.

- [ ] **Step 3: Add positive-count validation and generalize embeddings**

Add this private helper beside the other validation helpers:

```python
def _expected_count(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("expected_count must be a positive integer")
    return value
```

Replace `validate_embed_response` with:

```python
def validate_embed_response(
    body: Mapping[str, Any], *, expected_count: int = 1
) -> ValidatedResponse:
    expected_count = _expected_count(expected_count)
    body = _object(body, "embed response")
    entries = _list(body.get("data"), "data")
    if len(entries) != expected_count:
        raise ResponseValidationError(f"data must contain exactly {expected_count} embeddings")

    indices = []
    dimensions = None
    for position, value in enumerate(entries):
        entry = _object(value, f"data[{position}]")
        index = entry.get("index")
        if type(index) is not int or not 0 <= index < expected_count:
            raise ResponseValidationError("embedding index must be an original input index")
        indices.append(index)
        vector = _list(entry.get("embedding"), f"data[{position}].embedding")
        if not vector:
            raise ResponseValidationError("embedding must not be empty")
        if dimensions is None:
            dimensions = len(vector)
        elif len(vector) != dimensions:
            raise ResponseValidationError("embeddings must have a consistent dimension")
        for component, item in enumerate(vector):
            _number(item, f"data[{position}].embedding[{component}]")

    if len(set(indices)) != expected_count or set(indices) != set(range(expected_count)):
        raise ResponseValidationError("embedding indices must be unique and cover every original input index")
    assert dimensions is not None
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"indices": indices, "dimensions": dimensions},
    )
```

- [ ] **Step 4: Generalize rerank validation and record ties**

Replace `validate_rerank_response` with:

```python
def validate_rerank_response(
    body: Mapping[str, Any], *, expected_count: int = 2
) -> ValidatedResponse:
    expected_count = _expected_count(expected_count)
    body = _object(body, "rerank response")
    entries = _list(body.get("rankings"), "rankings")
    if len(entries) != expected_count:
        raise ResponseValidationError(f"rankings must contain exactly {expected_count} results")

    rankings = []
    for position, value in enumerate(entries):
        entry = _object(value, f"rankings[{position}]")
        index = entry.get("index")
        if type(index) is not int or not 0 <= index < expected_count:
            raise ResponseValidationError("ranking index must be an original input index")
        rankings.append({"index": index, "logit": _number(entry.get("logit"), f"rankings[{position}].logit")})

    indices = {entry["index"] for entry in rankings}
    if len(indices) != expected_count or indices != set(range(expected_count)):
        raise ResponseValidationError("ranking indices must be unique and cover every original input index")
    if any(left["logit"] < right["logit"] for left, right in zip(rankings, rankings[1:])):
        raise ResponseValidationError("rankings must use descending logit order")
    tied_index_pairs = [
        [left["index"], right["index"]]
        for left, right in zip(rankings, rankings[1:])
        if left["logit"] == right["logit"]
    ]
    return ValidatedResponse(
        observed_model=_observed_model(body),
        usage=_usage(body),
        finish_reason=None,
        reasoning={},
        data={"rankings": rankings, "tied_index_pairs": tied_index_pairs},
    )
```

Do not change `validate_response`; its default dispatch remains P0-T04-compatible.

- [ ] **Step 5: Run focused GREEN and existing role regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_nim_roles.py
conda run -n cv python -m ruff check apps/api/nim_gateway/roles.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Existing exact embed data assertion still passes, and existing rerank ranking assertions ignore only the additive tie field.

- [ ] **Step 6: Run gateway/fixture/verifier regressions and inspect scope**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_nim_gateway.py tests/test_nim_fixtures.py tests/test_nim_evidence.py \
  tests/test_smoke_models.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests and both offline proof verifiers exit 0. Original Ultra retains four passes/one strict verifier failure; current Mistral retains five passes. No proof bytes change.

---

### Task 4: Add exact multi-input request builders and pre-transport rejection

**Files:**
- Create: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Consumes: `ModelContract`, `RequestSpec`, and contract request options.
- Produces:

```python
def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...


def build_rerank_candidates_request(
    contract: ModelContract,
    query: str,
    passages: Sequence[str],
    *,
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec: ...
```

- [ ] **Step 1: Add failing exact-request and local-rejection tests**

Add these imports before the existing `roles` import, preserving Ruff/isort order:

```python
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REVISION,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
```

Append:

```python
def test_capability_constants_match_approved_procedure():
    assert NATIVE_EMBED_DIMENSION == 4096
    assert HOSTED_INPUT_LIMIT == 10240
    assert MAX_HOSTED_CALLS == 31
    assert MIN_LIVE_START_INTERVAL_SECONDS == 1.6
    assert LIVE_REASON == "P0-T05 embedding/rerank contract and multilingual quality measurement"
    assert PINNED_TOKENIZER_REVISION == "bb53a521a740a113625b1d24794af5aefd2dfea7"


def test_embed_batch_builder_preserves_native_flags_and_strips_text():
    contract = load_contracts().for_role("embed")

    request = build_embed_batch_request(contract, [" first passage ", "second passage"])

    assert request.role == "embed"
    assert request.model == "nvidia/nemotron-3.5-embed-8b"
    assert request.method == "POST"
    assert request.url == "https://integrate.api.nvidia.com/v1/embeddings"
    assert request.body == {
        "input": ["first passage", "second passage"],
        "model": contract.model,
        "input_type": "passage",
        "modality": "text",
        "encoding_format": "float",
        "truncate": "NONE",
    }
    assert "dimensions" not in request.body

    query_end = build_embed_batch_request(contract, ["question"], input_type="query", truncate="END")
    assert query_end.body["input_type"] == "query"
    assert query_end.body["truncate"] == "END"


def test_rerank_candidate_builder_uses_existing_route_and_all_candidates():
    contract = load_contracts().for_role("rerank")
    passages = [f"candidate {index}" for index in range(30)]

    request = build_rerank_candidates_request(contract, " relevant query ", passages)

    assert request.role == "rerank"
    assert request.url == "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    assert request.body == {
        "model": contract.model,
        "query": {"text": "relevant query"},
        "passages": [{"text": text} for text in passages],
        "truncate": "NONE",
    }


class RecordingSender:
    def __init__(self):
        self.requests = []

    def send(self, request):
        self.requests.append(request)


def test_invalid_builders_raise_before_any_transport_send():
    catalog = load_contracts()
    embed = catalog.for_role("embed")
    rerank = catalog.for_role("rerank")
    factories = [
        lambda: build_embed_batch_request(embed, []),
        lambda: build_embed_batch_request(embed, "not-a-batch"),
        lambda: build_embed_batch_request(embed, ["valid", " "]),
        lambda: build_embed_batch_request(embed, ["valid", 7]),
        lambda: build_embed_batch_request(embed, ["valid"], input_type="image"),
        lambda: build_embed_batch_request(embed, ["valid"], truncate="TRUNCATE"),
        lambda: build_rerank_candidates_request(rerank, " ", ["passage"]),
        lambda: build_rerank_candidates_request(rerank, "query", []),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid", None]),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid"], truncate="TRUNCATE"),
        lambda: build_embed_batch_request(rerank, ["valid"]),
        lambda: build_rerank_candidates_request(embed, "query", ["valid"]),
    ]

    for factory in factories:
        sender = RecordingSender()
        with pytest.raises(ValueError):
            sender.send(factory())
        assert sender.requests == []
```

The test deliberately performs construction inside `sender.send(factory())`: any builder failure occurs before `send` receives a request. No real `Sender` or socket is used.

- [ ] **Step 2: Run builder tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: collection fails with `ModuleNotFoundError: No module named 'apps.api.nim_gateway.capabilities'`.

- [ ] **Step 3: Implement constants, local validation, and exact builders**

Create `apps/api/nim_gateway/capabilities.py` with:

```python
"""Measure P0-T05 embedding/rerank contracts through existing typed boundaries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from apps.api.nim_gateway.contracts import ModelContract
from apps.api.nim_gateway.roles import RequestSpec

NATIVE_EMBED_DIMENSION = 4096
HOSTED_INPUT_LIMIT = 10240
MAX_HOSTED_CALLS = 31
MIN_LIVE_START_INTERVAL_SECONDS = 1.6
LIVE_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
PINNED_TOKENIZER_REVISION = "bb53a521a740a113625b1d24794af5aefd2dfea7"


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _texts(values: Sequence[str], label: str) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValueError(f"{label} must be a non-empty sequence of strings")
    if not values:
        raise ValueError(f"{label} must not be empty")
    return [_text(value, f"{label}[{index}]") for index, value in enumerate(values)]


def _truncate(contract: ModelContract, value: Literal["NONE", "END"] | None) -> str:
    selected = contract.request["truncate"] if value is None else value
    if selected not in {"NONE", "END"}:
        raise ValueError("truncate must be NONE or END")
    return selected


def _request(contract: ModelContract, role: Literal["embed", "rerank"], body: dict[str, Any]) -> RequestSpec:
    if contract.role != role:
        raise ValueError(f"Expected {role} contract, got {contract.role}")
    return RequestSpec(role=role, model=contract.model, method=contract.method, url=contract.url, body=body)


def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec:
    texts = _texts(texts, "texts")
    if input_type not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    options = contract.request
    return _request(
        contract,
        "embed",
        {
            "input": texts,
            "model": contract.model,
            "input_type": input_type,
            "modality": options["modality"],
            "encoding_format": options["encoding_format"],
            "truncate": _truncate(contract, truncate),
        },
    )


def build_rerank_candidates_request(
    contract: ModelContract,
    query: str,
    passages: Sequence[str],
    *,
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec:
    query = _text(query, "query")
    passages = _texts(passages, "passages")
    return _request(
        contract,
        "rerank",
        {
            "model": contract.model,
            "query": {"text": query},
            "passages": [{"text": text} for text in passages],
            "truncate": _truncate(contract, truncate),
        },
    )
```

No batch/candidate hard maximum is hardcoded: the executor must be able to probe 32 embeddings and 31 rerank candidates. Budget and anticipated-rejection policy remain executor responsibilities.

- [ ] **Step 4: Run builder tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_capability_constants_match_approved_procedure \
  tests/test_p0_t05_capabilities.py::test_embed_batch_builder_preserves_native_flags_and_strips_text \
  tests/test_p0_t05_capabilities.py::test_rerank_candidate_builder_uses_existing_route_and_all_candidates \
  tests/test_p0_t05_capabilities.py::test_invalid_builders_raise_before_any_transport_send
```

Expected: four tests pass with zero failures.

- [ ] **Step 5: Run complete contract test file and lint**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_nim_roles.py tests/test_nim_transport.py
conda run -n cv python -m ruff check apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Existing P0-T04 builders and transport defaults remain unchanged.

- [ ] **Step 6: Inspect builder scope**

Run:

```bash
git diff --check
git diff -- apps/api/nim_gateway/roles.py apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: only generalized validators, additive capability module, and focused tests. No CLI, executor, tokenizer download, fixture, proof, or live configuration appears in this task.

---

### Task 5: Measure strict responses by original input index and serialize validation metadata

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Consumes: generalized validators from Task 3.
- Produces:

```python
@dataclass(frozen=True)
class EmbeddingMeasurement:
    vectors_by_input: tuple[tuple[float, ...], ...]
    response_indices: tuple[int, ...]
    dimensions: int
    in_input_order: bool
    usage: dict[str, Any] | None
    observed_model: str | None


def measure_embed_response(
    body: Mapping[str, Any], *, expected_count: int, expected_dimension: int | None = None
) -> EmbeddingMeasurement: ...


def measure_rerank_response(body: Mapping[str, Any], *, expected_count: int) -> ValidatedResponse: ...


def measurement_validation_data(
    measurement: EmbeddingMeasurement | ValidatedResponse,
) -> dict[str, Any]: ...
```

- [ ] **Step 1: Add failing input-order, native-dimension, tie, and serialization tests**

Replace the Task 4 capability import block with the complete import list:

```python
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REVISION,
    EmbeddingMeasurement,
    build_embed_batch_request,
    build_rerank_candidates_request,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
)
```

Append:

```python
def test_embed_measurement_reorders_vectors_by_original_index_not_response_position():
    body = {
        "model": "nvidia/nemotron-3.5-embed-8b",
        "data": [
            {"index": 1, "embedding": [1, 0]},
            {"index": 0, "embedding": [0, 1]},
        ],
        "usage": {"total_tokens": 8},
    }

    result = measure_embed_response(body, expected_count=2, expected_dimension=2)

    assert result.vectors_by_input == ((0.0, 1.0), (1.0, 0.0))
    assert result.response_indices == (1, 0)
    assert result.in_input_order is False
    assert result.dimensions == 2
    assert result.usage == {"total_tokens": 8}
    assert result.observed_model == body["model"]
    assert measurement_validation_data(result) == {
        "indices": [1, 0],
        "dimensions": 2,
        "in_input_order": False,
        "usage": {"total_tokens": 8},
        "observed_model": body["model"],
    }


def test_embed_measurement_enforces_native_dimension_when_required():
    body = {"data": [{"index": 0, "embedding": [0.0] * NATIVE_EMBED_DIMENSION}]}

    result = measure_embed_response(
        body, expected_count=1, expected_dimension=NATIVE_EMBED_DIMENSION
    )
    assert result.dimensions == 4096

    with pytest.raises(ResponseValidationError, match="expected dimension 4096"):
        measure_embed_response(
            {"data": [{"index": 0, "embedding": [0.0, 1.0]}]},
            expected_count=1,
            expected_dimension=NATIVE_EMBED_DIMENSION,
        )


def test_rerank_measurement_exposes_rankings_ties_and_detached_metadata():
    body = {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "usage": {"total_tokens": 12},
    }

    result = measure_rerank_response(body, expected_count=2)
    validation = measurement_validation_data(result)

    assert validation == {
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "tied_index_pairs": [[1, 0]],
        "usage": {"total_tokens": 12},
        "observed_model": body["model"],
    }
    validation["rankings"][0]["logit"] = 99
    validation["usage"]["total_tokens"] = 99
    assert result.data["rankings"][0]["logit"] == 2
    assert result.usage == {"total_tokens": 12}


def test_measurement_serializer_rejects_non_rerank_validated_response():
    from apps.api.nim_gateway.roles import ValidatedResponse

    invalid = ValidatedResponse(None, None, None, {}, {"text": "not a ranking"})
    with pytest.raises(ValueError, match="rerank measurement"):
        measurement_validation_data(invalid)
```

- [ ] **Step 2: Run measurement tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py
```

Expected: collection fails because `EmbeddingMeasurement` and measurement functions do not exist.

- [ ] **Step 3: Implement measurement dataclass and strict measurement functions**

Update the module imports to:

```python
import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from apps.api.nim_gateway.contracts import ModelContract
from apps.api.nim_gateway.roles import (
    RequestSpec,
    ResponseValidationError,
    ValidatedResponse,
    validate_embed_response,
    validate_rerank_response,
)
```

Keep `from __future__ import annotations` as the first non-docstring statement. Append:

```python
@dataclass(frozen=True)
class EmbeddingMeasurement:
    vectors_by_input: tuple[tuple[float, ...], ...]
    response_indices: tuple[int, ...]
    dimensions: int
    in_input_order: bool
    usage: dict[str, Any] | None
    observed_model: str | None


def measure_embed_response(
    body: Mapping[str, Any],
    *,
    expected_count: int,
    expected_dimension: int | None = None,
) -> EmbeddingMeasurement:
    validated = validate_embed_response(body, expected_count=expected_count)
    dimensions = validated.data["dimensions"]
    if expected_dimension is not None:
        if type(expected_dimension) is not int or expected_dimension < 1:
            raise ValueError("expected_dimension must be a positive integer or None")
        if dimensions != expected_dimension:
            raise ResponseValidationError(
                f"embedding dimension {dimensions} does not match expected dimension {expected_dimension}"
            )

    response_indices = tuple(entry["index"] for entry in body["data"])
    vectors = {
        entry["index"]: tuple(float(component) for component in entry["embedding"])
        for entry in body["data"]
    }
    return EmbeddingMeasurement(
        vectors_by_input=tuple(vectors[index] for index in range(expected_count)),
        response_indices=response_indices,
        dimensions=dimensions,
        in_input_order=response_indices == tuple(range(expected_count)),
        usage=copy.deepcopy(validated.usage),
        observed_model=validated.observed_model,
    )


def measure_rerank_response(body: Mapping[str, Any], *, expected_count: int) -> ValidatedResponse:
    return validate_rerank_response(body, expected_count=expected_count)


def measurement_validation_data(
    measurement: EmbeddingMeasurement | ValidatedResponse,
) -> dict[str, Any]:
    if isinstance(measurement, EmbeddingMeasurement):
        return {
            "indices": list(measurement.response_indices),
            "dimensions": measurement.dimensions,
            "in_input_order": measurement.in_input_order,
            "usage": copy.deepcopy(measurement.usage),
            "observed_model": measurement.observed_model,
        }
    if set(measurement.data) != {"rankings", "tied_index_pairs"}:
        raise ValueError("ValidatedResponse is not a rerank measurement")
    return {
        "rankings": copy.deepcopy(measurement.data["rankings"]),
        "tied_index_pairs": copy.deepcopy(measurement.data["tied_index_pairs"]),
        "usage": copy.deepcopy(measurement.usage),
        "observed_model": measurement.observed_model,
    }
```

Validation metadata excludes embedding vectors because raw sanitized response bodies already preserve them. `vectors_by_input` remains in memory for dense ranking; no response-position guessing is permitted.

- [ ] **Step 4: Run measurement tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_embed_measurement_reorders_vectors_by_original_index_not_response_position \
  tests/test_p0_t05_capabilities.py::test_embed_measurement_enforces_native_dimension_when_required \
  tests/test_p0_t05_capabilities.py::test_rerank_measurement_exposes_rankings_ties_and_detached_metadata \
  tests/test_p0_t05_capabilities.py::test_measurement_serializer_rejects_non_rerank_validated_response
```

Expected: four tests pass with zero failures.

- [ ] **Step 5: Run all request/response and P0-T04 regressions**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py tests/test_nim_contracts.py tests/test_nim_roles.py \
  tests/test_nim_transport.py tests/test_nim_gateway.py tests/test_nim_fixtures.py \
  tests/test_nim_evidence.py tests/test_smoke_models.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/roles.py apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; Ruff reports no errors. Routine tests open no sockets and require no Transformers/tokenizer package.

- [ ] **Step 6: Reverify proof and review contract diff**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
git status --short
```

Expected: both independent offline verifiers exit 0; no proof file changed. Work remains uncommitted. Later tasks must call `measure_embed_response(..., expected_dimension=NATIVE_EMBED_DIMENSION)` for every live success and `None` only for tiny replay vectors.

## Fragment verification checklist

- Expected counts, unique original indices, finite values, equal dimensions, descending logits, and ties satisfy SC-11 through SC-13.
- Exact native request fields, rerank route, query/passage flags, and truncation controls satisfy SC-07 and SC-08.
- Local malformed-input rejection occurs before transport and satisfies SC-14 and SC-47 without extra hosted invalid-input calls.
- Input-index vector mapping and live 4096-dimension enforcement satisfy SC-03 and SC-12.
- Detached validation mappings provide Step 9 inputs for observed-logit aggregation without inferring calibration.
- No artifact summarizer, tokenizer implementation, fixture generator, executor, CLI, evidence writer, live call, commit, push, or downstream integration is introduced here.
