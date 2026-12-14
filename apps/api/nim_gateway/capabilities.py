"""Measure P0-T05 embedding/rerank contracts through existing typed boundaries."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal, Protocol

from apps.api.nim_gateway.contracts import ModelContract
from apps.api.nim_gateway.roles import (
    RequestSpec,
    ResponseValidationError,
    ValidatedResponse,
    validate_embed_response,
    validate_rerank_response,
)

NATIVE_EMBED_DIMENSION = 4096
HOSTED_INPUT_LIMIT = 10240
HOSTED_INPUT_CHAR_LIMIT = 65536
_CHAR_EFFICIENT_UNIT_CANDIDATES = (
    "a", "I", "to", "of", "is", "it", "in", "on", "at", "an", "as", "or", "we", "be", "by",
    "do", "go", "he", "if", "me", "my", "no", "so", "up", "us", "am", "the", "and", "for",
    "are", "not", "you", "all", "can", "her", "was", "one", "our", "out", "day", "get",
    "has", "him", "his", "how", "man", "new", "now", "old", "see", "two", "way", "who",
)


def select_char_efficient_unit(
    tokenizer: EmbedTokenizer,
    *,
    input_type: Literal["query", "passage"],
    max_chars_per_token: float = 6.0,
) -> str:
    """Pick a verified additive unit whose characters-per-token stays below the hosted char cap."""
    input_type = _input_type(input_type)
    if not isinstance(max_chars_per_token, (int, float)) or max_chars_per_token <= 0:
        raise ValueError("max_chars_per_token must be positive")
    for unit in _CHAR_EFFICIENT_UNIT_CANDIDATES:
        if not isinstance(unit, str) or not unit or unit != unit.strip():
            continue
        try:
            unit_raw = tokenizer.raw_count(unit)
            if unit_raw <= 0:
                continue
            one = tokenizer.templated_count(unit, input_type=input_type)
            two = tokenizer.templated_count(_joined(unit, 2), input_type=input_type)
            unit_templated = two - one
            if unit_templated <= 0:
                continue
            if (len(unit) + 1) / unit_templated > max_chars_per_token:
                continue
            ok = True
            for count in (1, 2, 4):
                text = _joined(unit, count)
                if tokenizer.raw_count(text) != count * unit_raw:
                    ok = False
                    break
                if tokenizer.templated_count(text, input_type=input_type) != one + (count - 1) * unit_templated:
                    ok = False
                    break
            if ok:
                return unit
        except ValueError:
            continue
    raise ValueError("No verified char-efficient repeatable token unit is available")
MAX_HOSTED_CALLS = 31
MIN_LIVE_START_INTERVAL_SECONDS = 1.6
LIVE_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
PINNED_TOKENIZER_REVISION = "bb53a521a740a113625b1d24794af5aefd2dfea7"
PINNED_TOKENIZER_REPOSITORY = "nvidia/Nemotron-3.5-Embed-8B-BF16"
TOKENIZER_ASSET_NAMES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "chat_template.jinja",
    "processor_config.json",
    "config.json",
    "source.json",
)
PROBE_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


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


def _check_role(contract: ModelContract, role: Literal["embed", "rerank"]) -> None:
    if contract.role != role:
        raise ValueError(f"Expected {role} contract, got {contract.role}")


def _request(contract: ModelContract, role: Literal["embed", "rerank"], body: dict[str, Any]) -> RequestSpec:
    _check_role(contract, role)
    return RequestSpec(role=role, model=contract.model, method=contract.method, url=contract.url, body=body)


def build_embed_batch_request(
    contract: ModelContract,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"] = "passage",
    truncate: Literal["NONE", "END"] | None = None,
) -> RequestSpec:
    _check_role(contract, "embed")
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
    _check_role(contract, "rerank")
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


class EmbedTokenizer(Protocol):
    def raw_count(self, text: str) -> int: ...

    def templated_count(self, text: str, *, input_type: str) -> int: ...

    def repeat_unit(self) -> str: ...

    def metadata(self) -> dict[str, Any]: ...


def _input_type(value: str) -> Literal["query", "passage"]:
    if value not in {"query", "passage"}:
        raise ValueError("input_type must be query or passage")
    return value


def _integer(value: Any, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    return value


def _hosted_total(usage: Mapping[str, Any]) -> int:
    if not isinstance(usage, Mapping):
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    value = usage.get("total_tokens")
    if type(value) is not int or value < 0:
        raise ResponseValidationError("usage.total_tokens must be a nonnegative integer")
    return value


def calibrate_hosted_delta(
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    *,
    input_type: Literal["query", "passage"],
    usage: Mapping[str, Any],
    known_delta: int | None = None,
) -> int:
    input_type = _input_type(input_type)
    texts = _texts(texts, "texts")
    hosted_total = _hosted_total(usage)
    if known_delta is None and len(texts) != 1:
        raise ValueError("Initial hosted-delta calibration requires exactly one input")
    if known_delta is not None:
        _integer(known_delta, "known_delta")

    local_total = sum(tokenizer.templated_count(text, input_type=input_type) for text in texts)
    if known_delta is None:
        delta = hosted_total - local_total
    else:
        delta = known_delta
    expected_total = local_total + delta * len(texts)
    if hosted_total != expected_total:
        raise ResponseValidationError(
            "hosted token usage does not match sum(local_templated) + delta * input_count: "
            f"hosted={hosted_total}, expected={expected_total}, delta={delta}, inputs={len(texts)}"
        )
    return delta


def _joined(unit: str, count: int) -> str:
    return " ".join([unit] * count)


def build_boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
    unit: str | None = None,
    max_chars: int | None = None,
) -> str:
    input_type = _input_type(input_type)
    _integer(target_hosted_tokens, "target_hosted_tokens")
    _integer(hosted_delta, "hosted_delta")
    target_local = target_hosted_tokens - hosted_delta
    if unit is None:
        unit = tokenizer.repeat_unit()
    if max_chars is not None:
        _integer(max_chars, "max_chars")
        if max_chars < 1:
            raise ValueError("max_chars must be positive")
    if not isinstance(unit, str) or not unit or unit != unit.strip():
        raise ValueError("repeat_unit must be one nonempty whitespace-trimmed token unit")

    unit_raw = tokenizer.raw_count(unit)
    one_templated = tokenizer.templated_count(unit, input_type=input_type)
    two_templated = tokenizer.templated_count(_joined(unit, 2), input_type=input_type)
    unit_templated = two_templated - one_templated
    if unit_raw <= 0 or unit_templated <= 0:
        raise ValueError("repeat_unit must have positive raw and templated token increments")

    for count in (1, 2, 4):
        text = _joined(unit, count)
        if tokenizer.raw_count(text) != count * unit_raw:
            raise ValueError("Tokenizer does not provide a repeatable token unit for raw counts")
        expected = one_templated + (count - 1) * unit_templated
        if tokenizer.templated_count(text, input_type=input_type) != expected:
            raise ValueError("Tokenizer does not provide a repeatable token unit for templated counts")

    increments, remainder = divmod(target_local - one_templated, unit_templated)
    repetitions = increments + 1
    if repetitions < 1 or remainder:
        raise ValueError("Cannot construct exact boundary from the verified token unit")
    text = _joined(unit, repetitions)
    if tokenizer.raw_count(text) != repetitions * unit_raw:
        raise ValueError("Final raw token count differs from exact boundary prediction")
    if tokenizer.templated_count(text, input_type=input_type) != target_local:
        raise ValueError("Final templated token count differs from exact boundary prediction")
    if target_local + hosted_delta != target_hosted_tokens:
        raise ValueError("Final hosted token prediction differs from exact boundary target")
    if max_chars is not None and len(text) > max_chars:
        raise ValueError(
            f"Boundary text is {len(text)} characters, exceeding the {max_chars}-character hosted input cap"
        )
    return text


def _asset_hashes(asset_dir: Path) -> dict[str, str]:
    if not asset_dir.is_dir() or asset_dir.is_symlink():
        raise ValueError("Tokenizer asset directory must be a real local directory")
    source_path = asset_dir / "source.json"
    if not source_path.is_file() or source_path.is_symlink():
        raise ValueError("Tokenizer source.json must be a local regular file")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    if source != {"repo_id": PINNED_TOKENIZER_REPOSITORY, "revision": PINNED_TOKENIZER_REVISION}:
        raise ValueError("Tokenizer source repository or revision differs from the pinned contract")

    hashes = {}
    for name in TOKENIZER_ASSET_NAMES:
        path = asset_dir / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or non-regular tokenizer asset: {name}")
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _id_count(ids: Any, label: str) -> int:
    if not isinstance(ids, list):
        tolist = getattr(ids, "tolist", None)
        if not callable(tolist):
            raise ValueError(f"{label} must return one flat input_ids list")
        ids = tolist()
    if len(ids) == 1 and isinstance(ids[0], list):
        ids = ids[0]
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        raise ValueError(f"{label} must return one flat input_ids list")
    return len(ids)


class HuggingFaceEmbedTokenizer:
    def __init__(self, processor: Any, asset_hashes: dict[str, str]) -> None:
        self._processor = processor
        self._asset_hashes = dict(asset_hashes)
        self._repeat_unit: str | None = None

    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        ids = self._processor.tokenizer.encode(text, add_special_tokens=False)
        return _id_count(ids, "Raw tokenizer")

    def templated_count(self, text: str, *, input_type: str) -> int:
        input_type = _input_type(input_type)
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        conversation = [
            {"role": "system", "content": f"{input_type}:"},
            {"role": "user", "content": [{"type": "text", "text": text}]},
        ]
        encoded = self._processor.apply_chat_template(
            conversation,
            tokenize=True,
            return_dict=True,
            return_tensors=None,
            add_special_tokens=False,
        )
        if not isinstance(encoded, Mapping):
            raise ValueError("Templated tokenizer must return a mapping")
        return _id_count(encoded.get("input_ids"), "Templated tokenizer")

    def repeat_unit(self) -> str:
        if self._repeat_unit is not None:
            return self._repeat_unit
        for unit in ("document", "token", "passage", "a"):
            try:
                unit_raw = self.raw_count(unit)
                if unit_raw <= 0:
                    continue
                for input_type in ("query", "passage"):
                    one = self.templated_count(unit, input_type=input_type)
                    two = self.templated_count(_joined(unit, 2), input_type=input_type)
                    unit_templated = two - one
                    if unit_templated <= 0:
                        raise ValueError("Non-positive templated unit increment")
                    for count in (1, 2, 4):
                        text = _joined(unit, count)
                        if self.raw_count(text) != count * unit_raw:
                            raise ValueError("Non-additive raw unit")
                        expected = one + (count - 1) * unit_templated
                        if self.templated_count(text, input_type=input_type) != expected:
                            raise ValueError("Non-additive templated unit")
                self._repeat_unit = unit
                return unit
            except ValueError:
                continue
        raise ValueError("No verified repeatable token unit is available")

    def metadata(self) -> dict[str, Any]:
        unit = self.repeat_unit()
        return {
            "repo_id": PINNED_TOKENIZER_REPOSITORY,
            "revision": PINNED_TOKENIZER_REVISION,
            "local_files_only": True,
            "trust_remote_code": False,
            "add_special_tokens": False,
            "conversation": {
                "system_content": "query: or passage:",
                "user_content": [{"type": "text", "text": "input text"}],
            },
            "asset_sha256": dict(self._asset_hashes),
            "dependencies": {
                name: version(name) for name in ("transformers", "tokenizers", "huggingface_hub")
            },
            "repeat_unit": unit,
            "repeat_unit_raw_count": self.raw_count(unit),
            "template_counts": {
                input_type: {
                    "empty": self.templated_count("", input_type=input_type),
                    "one_unit": self.templated_count(unit, input_type=input_type),
                }
                for input_type in ("query", "passage")
            },
        }


def _artifact_measurement(artifact: Mapping[str, Any]) -> dict[str, Any] | None:
    outcome = artifact["outcome"]
    status = artifact["status_code"]
    if outcome == "passed":
        if type(status) is not int or not 200 <= status < 300:
            raise ValueError("Passed artifact requires a successful HTTP status")
        body = artifact["request"]["body"]
        if "input" in body:
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"])
            )
        else:
            measurement = measure_rerank_response(
                artifact["response_body"], expected_count=len(body["passages"])
            )
        if measurement.observed_model is not None and measurement.observed_model != artifact["request"]["model"]:
            raise ValueError("Artifact observed model differs from its request model")
        expected = measurement_validation_data(measurement)
        if artifact["validation"] != expected:
            raise ValueError("Artifact validation metadata differs from raw response measurement")
        return expected
    if outcome == "anticipated_rejection":
        if artifact["budget_slot"] not in {4, 5, 6, 8, 11} or status not in {400, 413, 422}:
            raise ValueError("Anticipated rejection appears outside its allowed probe context")
    elif outcome != "failed":
        raise ValueError("Unknown probe outcome")
    return None


def _summary_observation(
    artifact: Mapping[str, Any], validation: Mapping[str, Any] | None
) -> dict[str, Any]:
    return {
        "outcome": artifact["outcome"],
        "status_code": artifact["status_code"],
        "usage": copy.deepcopy((validation or {}).get("usage")),
        "dimensions": (validation or {}).get("dimensions"),
        "in_input_order": (validation or {}).get("in_input_order"),
    }


def _summary_complete(
    by_slot: Mapping[int, Mapping[str, Any]], largest_successful_batch: int | None
) -> bool:
    if largest_successful_batch is None or largest_successful_batch < 4:
        return False
    required = [1, 2, 3, 7, 9, 10, *range(12, 32)]
    if any(by_slot.get(slot, {}).get("outcome") != "passed" for slot in required):
        return False
    if by_slot.get(8, {}).get("outcome") != "anticipated_rejection":
        return False
    if by_slot.get(11, {}).get("outcome") not in {"passed", "anticipated_rejection"}:
        return False

    rejected = False
    for slot in (4, 5, 6):
        artifact = by_slot.get(slot)
        if rejected:
            if artifact is not None:
                return False
        elif artifact is None or artifact["outcome"] == "failed":
            return False
        elif artifact["outcome"] == "anticipated_rejection":
            rejected = True
    return True


def summarize_capability_artifacts(
    artifacts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if len(artifacts) > MAX_HOSTED_CALLS:
        raise ValueError("Capability summary exceeds the 31-call budget")
    by_slot = {}
    batch_outcomes = {}
    token_boundaries = {}
    rerank_capacity = {"30": None, "31": None}
    logits = []
    largest_successful_batch = None
    previous_slot = 0

    for sequence, artifact in enumerate(artifacts, 1):
        if not isinstance(artifact, Mapping):
            raise ValueError("Capability artifact must be a mapping")
        if artifact["sequence"] != sequence:
            raise ValueError("Capability artifact sequence must be contiguous")
        slot = artifact["budget_slot"]
        if type(slot) is not int or not 1 <= slot <= MAX_HOSTED_CALLS or slot <= previous_slot:
            raise ValueError("Capability artifact budget slots must be unique and increasing")
        if artifact["probe_id"] != PROBE_IDS[slot - 1]:
            raise ValueError("Capability artifact stable probe ID differs from budget slot")
        previous_slot = slot
        by_slot[slot] = artifact
        validation = _artifact_measurement(artifact)

        if slot <= 6:
            batch_outcomes[artifact["probe_id"]] = _summary_observation(artifact, validation)
            if artifact["outcome"] == "passed":
                largest_successful_batch = int(artifact["probe_id"].rsplit("-", 1)[1])
        elif 7 <= slot <= 9:
            token_boundaries[artifact["probe_id"]] = _summary_observation(artifact, validation)
        elif slot in {10, 11}:
            rerank_capacity[str(30 if slot == 10 else 31)] = _summary_observation(
                artifact, validation
            )
        if validation is not None and "rankings" in validation:
            logits.extend(item["logit"] for item in validation["rankings"])

    return {
        "batch_outcomes": batch_outcomes,
        "largest_successful_batch": largest_successful_batch,
        "token_boundaries": token_boundaries,
        "rerank_capacity": rerank_capacity,
        "observed_logit_min": min(logits) if logits else None,
        "observed_logit_max": max(logits) if logits else None,
        "attempted_calls": len(artifacts),
        "complete": _summary_complete(by_slot, largest_successful_batch),
    }


def load_pinned_embed_tokenizer(asset_dir: Path) -> EmbedTokenizer:
    asset_dir = Path(asset_dir)
    hashes = _asset_hashes(asset_dir)
    from transformers import AutoProcessor

    processor = AutoProcessor.from_pretrained(
        str(asset_dir),
        revision=PINNED_TOKENIZER_REVISION,
        local_files_only=True,
        trust_remote_code=False,
    )
    return HuggingFaceEmbedTokenizer(processor, hashes)


class FixtureEmbedTokenizer:
    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        return len(text.split())

    def templated_count(self, text: str, *, input_type: str) -> int:
        _input_type(input_type)
        return self.raw_count(text) + 2

    def repeat_unit(self) -> str:
        return "token"

    def metadata(self) -> dict[str, Any]:
        return {"kind": "fixture_whitespace", "template_overhead": 2, "repeat_unit": "token"}
