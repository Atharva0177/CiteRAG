import json
import math

import pytest

from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.roles import (
    ResponseValidationError,
    build_answer_request,
    build_embed_request,
    build_rerank_request,
    build_rewrite_request,
    build_verify_request,
    validate_answer_response,
    validate_embed_response,
    validate_rerank_response,
    validate_response,
    validate_rewrite_response,
    validate_verify_response,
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
        {
            "model": "nvidia/nemotron-3.5-embed-8b",
            "data": [{"index": 0, "embedding": [0.25, -0.5]}],
            "usage": {"total_tokens": 4},
        }
    )

    assert result.data == {"indices": [0], "dimensions": 2}
    assert result.usage == {"total_tokens": 4}
    with pytest.raises(ResponseValidationError, match="finite"):
        validate_embed_response({"data": [{"index": 0, "embedding": [math.inf]}]})


def test_rerank_builds_query_passages_route_and_validates_original_indices():
    contract = load_contracts().for_role("rerank")
    request = build_rerank_request(
        contract,
        "What does a GPU accelerate?",
        ["A GPU accelerates parallel math.", "Rerankers score pairs."],
    )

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
        "paragraphs": [
            [
                {
                    "text": "A GPU accelerates parallel math.",
                    "type": "claim",
                    "chunk_ids": ["C1"],
                    "quote": "A GPU accelerates parallel math.",
                }
            ]
        ],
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


def test_verify_batches_two_claims_with_thinking_off_and_prompted_json():
    request = build_verify_request(
        load_contracts().for_role("verify"),
        ["A GPU accelerates parallel math.", "A GPU stores every document."],
    )
    verifier_content = json.dumps(
        {
            "results": [
                {"claim_index": 0, "verdict": "supported", "reason": "The context states this directly."},
                {"claim_index": 1, "verdict": "unsupported", "reason": "The context makes no storage claim."},
            ]
        }
    )

    assert "0. A GPU accelerates parallel math." in request.body["messages"][1]["content"]
    assert "1. A GPU stores every document." in request.body["messages"][1]["content"]
    assert request.model == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert request.body["chat_template_kwargs"] == {"enable_thinking": False}
    assert request.body["max_tokens"] == 2048
    assert request.body["stream"] is False
    assert set(request.body) == {"model", "messages", "max_tokens", "chat_template_kwargs", "stream"}
    for unsupported in (
        "response_format",
        "json_schema",
        "reasoning_budget",
        "temperature",
        "top_p",
        "reasoning_effort",
        "tools",
        "frequency_penalty",
        "presence_penalty",
    ):
        assert unsupported not in request.body
    result = validate_verify_response(chat_response(verifier_content, model=request.model))
    assert [item["claim_index"] for item in result.data["results"]] == [0, 1]


def test_verify_prompt_requires_object_root_and_validator_rejects_bare_array():
    request = build_verify_request(
        load_contracts().for_role("verify"),
        ["A GPU accelerates parallel math.", "A GPU stores every document."],
    )
    prompt = request.body["messages"][0]["content"]

    assert '{"results":[' in prompt
    assert "Do not return a top-level array." in prompt

    bare_array = json.dumps(
        [
            {"claim_index": 0, "verdict": "supported", "reason": "Direct."},
            {"claim_index": 1, "verdict": "unsupported", "reason": "No storage claim."},
        ]
    )
    with pytest.raises(ResponseValidationError, match="verifier root must be an object"):
        validate_verify_response(chat_response(bare_array, model=request.model))


def test_verify_requires_two_unique_results_and_dispatcher_preserves_role():
    duplicate = json.dumps(
        {
            "results": [
                {"claim_index": 0, "verdict": "supported", "reason": "Direct."},
                {"claim_index": 0, "verdict": "partial", "reason": "Duplicate."},
            ]
        }
    )
    with pytest.raises(ResponseValidationError, match="unique"):
        validate_verify_response(chat_response(duplicate))
    assert validate_response("rewrite", chat_response("Rewritten question")).data["text"] == "Rewritten question"
