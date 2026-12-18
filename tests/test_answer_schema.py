"""P4-T01 grounded answer prompt + schema contract — offline, zero hosted calls.

Covers (TASKS.md P4-T01, PRD §6/§7.5 FR-GEN-1/3, §10, D-F03/D-F07):
- the versioned answer prompt files exist, carry a ``# version:`` header, and
  instruct: answer only from labeled C1–C8 context, abstain on insufficiency,
  every factual sentence is a ``claim`` with a cited chunk ID and a verbatim
  quote of at most 25 words, ``connective`` sentences carry no facts/IDs/quote;
- the schema validator enforces the exact answer JSON shape (PRD §10 / D-F07)
  and rejects: missing or extra claim evidence, factual connectives, quotes
  over 25 words, unknown sentence types, malformed paragraphs, and unsupported
  abstention combinations;
- the request body builder traces to the frozen roles.answer settings
  (nemotron-3.5-super-vl-120b-a12b, reasoning off, temperature at/near 0) and
  records the PRD-named fallback for model changes.

Network is blocked by conftest; nothing here spends hosted quota.
"""
from __future__ import annotations

import json

import pytest

from apps.api.schemas.answer import (
    AnswerSchemaError,
    validate_answer_payload,
)
from apps.api.services.answer import (
    build_answer_body,
    load_answer_prompt,
    load_answer_settings,
    parse_answer_output,
)

REPO_PROMPT_V1 = "config/prompts/answer_v1.txt"
REPO_PROMPT_STRICT = "config/prompts/answer_strict_v1.txt"


def claim(text: str = "The GPU accelerates the metric.", chunk_ids=("C1",),
          quote: str = "GPU accelerates the metric.") -> dict:
    return {"text": text, "type": "claim", "chunk_ids": list(chunk_ids), "quote": quote}


def connective(text: str = "Here is the detail.") -> dict:
    return {"text": text, "type": "connective", "chunk_ids": [], "quote": None}


def valid_payload() -> dict:
    return {
        "abstain": False,
        "abstain_reason": None,
        "summary": "The GPU accelerates the metric.",
        "paragraphs": [[claim(), connective(), claim("Also cited.", ("C2", "C3"))]],
    }


# ---------------------------------------------------------------- prompt files


def test_prompt_files_exist_and_are_versioned():
    for path in (REPO_PROMPT_V1, REPO_PROMPT_STRICT):
        prompt = load_answer_prompt(path)
        assert prompt.version
        assert prompt.template.strip()


def test_answer_prompt_states_grounded_contract():
    prompt = load_answer_prompt(REPO_PROMPT_V1)
    body = prompt.template
    lowered = body.lower()
    # FR-GEN-1: answer only from labeled context; abstain on insufficiency.
    assert "c1" in lowered and "c8" in lowered
    assert "abstain" in lowered
    # FR-GEN-3 / D-F07: quote limits.
    assert "25" in body
    # claim/connective semantics (D-F07).
    assert "claim" in lowered and "connective" in lowered
    # exact JSON shape (PRD §10).
    assert "json" in lowered


def test_strict_prompt_is_distinct_and_versioned():
    base = load_answer_prompt(REPO_PROMPT_V1)
    strict = load_answer_prompt(REPO_PROMPT_STRICT)
    assert strict.version != base.version
    assert strict.template.strip() != base.template.strip()


def test_prompt_missing_version_header_raises(tmp_path):
    path = tmp_path / "prompt.txt"
    path.write_text("no header here", encoding="utf-8")
    with pytest.raises(Exception):
        load_answer_prompt(path)


# ------------------------------------------------------- settings from models.yaml


def test_answer_settings_trace_to_frozen_models_config():
    settings = load_answer_settings()
    assert settings.model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert settings.temperature <= 0.1  # temperature at/near 0 (D-F03)
    assert settings.reasoning_off  # reasoning off (D-F03)
    assert settings.fallback_model == "llama-3.3-nemotron-super-49b-v1.5"


# ------------------------------------------------------------- request body shape


def test_build_answer_body_frozen_fields():
    settings = load_answer_settings()
    prompt = load_answer_prompt(REPO_PROMPT_V1)
    body = build_answer_body(
        "What accelerates the metric?",
        [("C1", "GPU accelerates the metric.")],
        prompt=prompt,
        settings=settings,
    )
    assert body["model"] == settings.model
    assert body["temperature"] == settings.temperature
    assert body["max_tokens"] == settings.max_tokens
    assert body["stream"] is False
    assert body["reasoning_effort"] == settings.reasoning_effort
    assert settings.reasoning_off  # reasoning off (D-F03)
    system = body["messages"][0]
    assert system["role"] == "system" and system["content"] == prompt.template
    user = body["messages"][-1]["content"]
    assert "What accelerates the metric?" in user
    assert "C1: GPU accelerates the metric." in user


def test_build_answer_body_strict_variant_uses_strict_prompt():
    settings = load_answer_settings()
    strict_prompt = load_answer_prompt(REPO_PROMPT_STRICT)
    body = build_answer_body(
        "Question?",
        [("C1", "text")],
        prompt=strict_prompt,
        settings=settings,
        strict=True,
    )
    assert body["messages"][0]["content"] == strict_prompt.template


# ------------------------------------------------------------------- schema rules


def test_valid_payload_passes():
    payload = validate_answer_payload(valid_payload())
    assert payload.abstain is False
    assert len(payload.paragraphs) == 1


def test_claim_without_chunk_ids_rejected():
    payload = valid_payload()
    payload["paragraphs"][0][0]["chunk_ids"] = []
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_claim_without_quote_rejected():
    payload = valid_payload()
    payload["paragraphs"][0][0]["quote"] = None
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_connective_with_evidence_is_factual_and_rejected():
    payload = valid_payload()
    payload["paragraphs"][0][1]["chunk_ids"] = ["C2"]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    payload = valid_payload()
    payload["paragraphs"][0][1]["quote"] = "some text"
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_connective_text_mentioning_chunk_id_rejected():
    # TASKS P4-T01 step 2: connectives contain no facts, IDs, or quote.
    payload = valid_payload()
    payload["paragraphs"][0][1]["text"] = "As shown in C3, the detail follows."
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # a legitimate transition passes even with similar-looking words
    payload = valid_payload()
    payload["paragraphs"][0][1]["text"] = "The cost section covers pricing."
    validate_answer_payload(payload)


def test_quote_over_25_words_rejected_and_25_allowed():
    payload = valid_payload()
    payload["paragraphs"][0][0]["quote"] = " ".join(f"w{i}" for i in range(26))
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    payload = valid_payload()
    payload["paragraphs"][0][0]["quote"] = " ".join(f"w{i}" for i in range(25))
    validate_answer_payload(payload)


def test_unknown_sentence_type_rejected():
    payload = valid_payload()
    payload["paragraphs"][0][0]["type"] = "fact"
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_malformed_paragraphs_rejected():
    # paragraphs not a list of lists
    payload = valid_payload()
    payload["paragraphs"] = [claim()]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # sentence not a dict
    payload = valid_payload()
    payload["paragraphs"] = [["not-a-dict"]]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # empty sentence text
    payload = valid_payload()
    payload["paragraphs"][0][0]["text"] = "  "
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # empty inner paragraph
    payload = valid_payload()
    payload["paragraphs"] = [[]]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_unknown_and_missing_keys_rejected():
    payload = valid_payload()
    payload["extra_top"] = 1
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    payload = valid_payload()
    del payload["summary"]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    payload = valid_payload()
    payload["paragraphs"][0][0]["extra"] = 1
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


def test_unsupported_abstention_combinations_rejected():
    # abstain without a reason
    payload = valid_payload()
    payload["abstain"] = True
    payload["abstain_reason"] = None
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # abstain=false but a reason present
    payload = valid_payload()
    payload["abstain_reason"] = "not enough context"
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # abstain=true carrying answer prose
    payload = valid_payload()
    payload["abstain"] = True
    payload["abstain_reason"] = "The context does not cover this."
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)
    # a valid abstention passes
    payload = {
        "abstain": True,
        "abstain_reason": "The context does not cover this.",
        "summary": "",
        "paragraphs": [],
    }
    validate_answer_payload(payload)


def test_malformed_chunk_id_rejected():
    payload = valid_payload()
    payload["paragraphs"][0][0]["chunk_ids"] = ["chunk-0000"]
    with pytest.raises(AnswerSchemaError):
        validate_answer_payload(payload)


# ------------------------------------------------------------------ parse output


def test_parse_answer_output_accepts_valid_json():
    content = json.dumps(valid_payload())
    payload = parse_answer_output(content)
    assert payload.summary


def test_parse_answer_output_rejects_syntax_and_schema_errors():
    with pytest.raises(AnswerSchemaError):
        parse_answer_output("{not json")
    bad = valid_payload()
    del bad["abstain"]
    with pytest.raises(AnswerSchemaError):
        parse_answer_output(json.dumps(bad))


def test_parse_answer_output_never_executes_content():
    # A payload embedding code must be treated as inert data, not evaluated.
    hostile = valid_payload()
    hostile["summary"] = "__import__('os').system('echo hacked')"
    payload = parse_answer_output(json.dumps(hostile))
    assert payload.summary.startswith("__import__")