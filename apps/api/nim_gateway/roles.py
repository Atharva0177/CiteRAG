"""Allowlisted P0 request builders and strict synthetic/live response validators."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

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


def _expected_count(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("expected_count must be a positive integer")
    return value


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
            "content": (
                "Return one answer JSON object using only the supplied context. "
                "Follow response_format. Do not add Markdown."
            ),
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
                "Evaluate the two claims against the supplied context. Return raw JSON only as one object with "
                'exactly this structure: {"results":[{"claim_index":0,"verdict":"supported",'
                '"reason":"one-line reason"},{"claim_index":1,"verdict":"unsupported",'
                '"reason":"one-line reason"}]}. Do not return a top-level array. Each result requires claim_index, '
                "verdict (supported, partial, unsupported), and a one-line reason."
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
            "chat_template_kwargs": {"enable_thinking": contract.request["enable_thinking"]},
            "stream": False,
        },
    )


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


def extract_response_metadata(role: Role, body: Mapping[str, Any]) -> dict[str, Any]:
    """Read response-envelope metadata without accepting or repairing role content."""
    if role in {"rewrite", "answer", "verify"}:
        _, model, usage, finish, reasoning = _chat_parts(body)
    else:
        body = _object(body, f"{role} response")
        model = _observed_model(body)
        usage = _usage(body)
        finish = None
        reasoning = {}
    return {
        "observed_model": model,
        "usage": usage,
        "finish_reason": finish,
        "reasoning": reasoning,
    }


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
