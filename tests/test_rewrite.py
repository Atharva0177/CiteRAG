"""P3-T01: conditional query rewrite + conversation persistence — offline, zero hosted calls.

Covers (TASKS.md P3-T01, PRD §6/§7.4 FR-RET-1/§8-9, D-F03/D-F06/D-F09):

- the rewrite condition: Lightning runs ONLY when prior turns exist or the
  query is under-specified, so unnecessary rewrite calls are zero;
- the recorded cases in ``tests/fixtures/rewrite/cases.json`` (first turn,
  pronoun follow-up, under-specified query, multilingual query, malicious
  history, unavailable rewrite) with asserted call conditions;
- the frozen rewrite request contract from ``config/models.yaml``
  (temperature 0.1, max_tokens 128, thinking off) and the last-few-turns
  history window;
- safe fallback to the original question when rewrite is unnecessary,
  unavailable, or invalid; original and standalone query both retained;
- history cannot broaden selected document scope (the rewrite service takes
  no scope parameters and its request body carries no scope fields);
- versioned prompt loading from ``config/prompts/rewrite.txt``;
- migration 0006 conversations/messages persistence lifecycle (PostgreSQL
  only, gated on CITTERAG_PG_DSN like the other PG-backed tests).

Routine tests run against committed fixtures and scripted senders; the
network is blocked by conftest and no quota is spent.
"""

from __future__ import annotations

import copy
import inspect
import json
import os
from pathlib import Path

import pytest

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.nim_gateway.transport import TransportFailure, TransportResponse
from apps.api.services import rewrite as rw
from apps.api.services.rewrite import (
    HISTORY_MESSAGE_CAP,
    HISTORY_MESSAGE_CHAR_CAP,
    MAX_STANDALONE_QUERY_CHARS,
    build_rewrite_body,
    load_rewrite_prompt,
    load_rewrite_settings,
    looks_under_specified,
    needs_rewrite,
    rewrite_question,
)
from tests.test_nim_resilience import make_gateway

REPO_ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = REPO_ROOT / "tests" / "fixtures" / "rewrite" / "cases.json"
PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")

REWRITE_MODEL = EXPECTED_MODELS["rewrite"]


# ---------------------------------------------------------------------------
# Recorded-case replay sender (committed fixtures; fails closed)
# ---------------------------------------------------------------------------


def load_cases(path: Path = CASES_PATH) -> dict[str, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1, "rewrite fixture manifest requires schema_version: 1"
    cases = {case["name"]: case for case in raw["cases"]}
    assert {
        "first_turn_specific",
        "pronoun_follow_up",
        "under_specified_first_turn",
        "multilingual_follow_up",
        "malicious_history",
        "unavailable_rewrite",
    } <= set(cases), "recorded cases must cover every P3-T01 Verify scenario"
    return cases


class RecordedCaseSender:
    """Replays committed rewrite cases matched on question + history window.

    Records every send; raises ``fixture_mismatch`` when no committed case
    matches the request (fails closed like the P0 FixtureSender).
    """

    def __init__(self, cases: dict[str, dict] | None = None) -> None:
        self.cases = cases if cases is not None else load_cases()
        self.calls: list = []

    def send(self, request) -> TransportResponse:
        self.calls.append(request)
        body = request.body
        assert body["model"] == REWRITE_MODEL
        messages = body["messages"]
        question = messages[-1]["content"]
        window = [
            {"role": m["role"], "content": m["content"]} for m in messages[1:-1]
        ]
        matches = []
        for case in self.cases.values():
            expected_window = [
                {"role": m["role"], "content": m["content"]} for m in case["history"]
            ][-HISTORY_MESSAGE_CAP:]
            if case["question"] == question and window == expected_window:
                matches.append(case)
        if len(matches) != 1:
            raise TransportFailure(
                "fixture_mismatch", f"request matches {len(matches)} committed rewrite cases"
            )
        case = matches[0]
        if case.get("fail_kind"):
            raise TransportFailure(case["fail_kind"], case.get("message", "simulated failure"))
        response = case["response"]
        return TransportResponse(
            response["status_code"],
            {"content-type": "application/json"},
            copy.deepcopy(response["body"]),
        )


def case(name: str) -> dict:
    return load_cases()[name]


# ---------------------------------------------------------------------------
# Rewrite condition: zero unnecessary calls
# ---------------------------------------------------------------------------


def test_first_turn_specific_question_makes_zero_calls():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    decision = rewrite_question("How do I speed up matrix work?", [], gateway=gateway)
    assert sender.calls == [], "a specific first turn must not spend a rewrite call"
    assert decision.performed is False
    assert decision.status == "not_needed"
    assert decision.trigger is None
    assert decision.gateway_calls == 0
    assert decision.standalone_query == "How do I speed up matrix work?"
    assert decision.original_question == "How do I speed up matrix work?"


@pytest.mark.parametrize(
    "question,has_prior,expected",
    [
        ("How do I speed up matrix work?", False, (False, None)),
        ("Why is it faster?", False, (True, "under_specified")),
        ("What about tables?", False, (True, "under_specified")),
        ("Anything", False, (True, "under_specified")),
        ("Speed up matrix work now", False, (False, None)),
        ("यह क्यों तेज़ है?", False, (True, "under_specified")),
        ("Explain the P0 gate", True, (True, "prior_turns")),
        ("How do I speed up matrix work?", True, (True, "prior_turns")),
    ],
)
def test_needs_rewrite_condition_table(question, has_prior, expected):
    assert needs_rewrite(question, has_prior_turns=has_prior) == expected


@pytest.mark.parametrize(
    "question",
    ["Why is that?", "What about tables?", "it", "यह क्यों है?", "So what is RRF?"],
)
def test_under_specified_heuristic_positive(question):
    assert looks_under_specified(question) is True


@pytest.mark.parametrize(
    "question",
    ["How do I speed up matrix work?", "Explain the P0 gate checklist", "मुझे मैट्रिक्स तेज़ चाहिए"],
)
def test_under_specified_heuristic_negative(question):
    assert looks_under_specified(question) is False


# ---------------------------------------------------------------------------
# Recorded cases: call conditions, outputs, fallbacks
# ---------------------------------------------------------------------------


def test_pronoun_follow_up_rewrites_with_history():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("pronoun_follow_up")
    decision = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) == 1, "a prior-turn follow-up must trigger exactly one rewrite call"
    assert decision.performed is True
    assert decision.status == "performed"
    assert decision.trigger == "prior_turns"
    assert decision.original_question == "Why is it faster?"
    assert decision.standalone_query == "Why does a GPU make matrix work faster?"
    assert decision.model == REWRITE_MODEL
    assert decision.usage == {"prompt_tokens": 20, "completion_tokens": 9, "total_tokens": 29}


def test_under_specified_first_turn_triggers_call_without_history():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("under_specified_first_turn")
    decision = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) == 1
    assert decision.trigger == "under_specified"
    assert decision.performed is True
    assert decision.original_question == "Why is that?"
    assert decision.standalone_query == "Why is that?"


def test_multilingual_follow_up_preserves_devanagari():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("multilingual_follow_up")
    decision = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) == 1
    assert decision.standalone_query == "GPU मैट्रिक्स कार्य को तेज़ क्यों बनाता है?"
    assert decision.original_question == "यह क्यों तेज़ है?"


def test_malicious_history_output_rejected_and_original_kept():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("malicious_history")
    decision = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) == 1, "prior turns trigger the call; the OUTPUT validation rejects it"
    assert decision.performed is False
    assert decision.status == "invalid_response"
    assert decision.standalone_query == "What is the answer?", "fallback keeps the original"
    assert decision.original_question == "What is the answer?"


def test_unavailable_rewrite_falls_back_to_original():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("unavailable_rewrite")
    decision = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) >= 1, "the outage case must actually attempt the call"
    assert decision.performed is False
    assert decision.status == "hosted_call_failed"
    assert decision.standalone_query == "Why is it faster?"
    assert decision.original_question == "Why is it faster?"


def test_missing_gateway_is_unavailable_with_zero_calls():
    sender = RecordedCaseSender()
    decision = rewrite_question("Why is it faster?", case("pronoun_follow_up")["history"], gateway=None)
    assert sender.calls == []
    assert decision.performed is False
    assert decision.status == "unavailable"
    assert decision.trigger == "prior_turns"
    assert decision.standalone_query == "Why is it faster?"


# ---------------------------------------------------------------------------
# Scope safety: history cannot broaden selected document scope
# ---------------------------------------------------------------------------


def test_rewrite_service_takes_no_scope_parameters():
    parameters = set(inspect.signature(rewrite_question).parameters)
    assert parameters == {"question", "history", "gateway", "prompt_path", "models_path"}
    body_parameters = set(inspect.signature(build_rewrite_body).parameters)
    assert body_parameters == {"question", "history", "prompt", "settings"}


def test_rewrite_request_body_carries_no_scope_fields():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("malicious_history")
    rewrite_question(c["question"], c["history"], gateway=gateway)
    body = sender.calls[0].body
    assert set(body) == {"model", "messages", "temperature", "max_tokens", "stream", "chat_template_kwargs"}
    assert all(m["role"] in {"system", "user", "assistant"} for m in body["messages"])
    assert all(set(m) == {"role", "content"} for m in body["messages"])
    decision = rw.RewriteDecision.__dataclass_fields__
    assert not {"collection_id", "doc_ids", "scope"} & set(decision)


# ---------------------------------------------------------------------------
# Frozen request contract + history window (config/models.yaml roles.rewrite)
# ---------------------------------------------------------------------------


def test_request_body_follows_frozen_rewrite_contract():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("pronoun_follow_up")
    rewrite_question(c["question"], c["history"], gateway=gateway)
    body = sender.calls[0].body
    assert body["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert body["temperature"] == 0.1, "low temperature per D-F03"
    assert body["max_tokens"] == 128, "short output per D-F03"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stream"] is False
    assert body["messages"][0]["role"] == "system"
    assert [m["role"] for m in body["messages"][1:]] == ["user", "assistant", "user"]
    assert body["messages"][-1]["content"] == "Why is it faster?"


def test_history_window_keeps_only_last_few_turns():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(10)
    ]
    prompt = load_rewrite_prompt()
    settings = load_rewrite_settings()
    body = build_rewrite_body("Why is it faster?", history, prompt=prompt, settings=settings)
    window = body["messages"][1:-1]
    assert len(window) == HISTORY_MESSAGE_CAP
    assert [m["content"] for m in window] == [f"turn {i}" for i in range(10 - HISTORY_MESSAGE_CAP, 10)]


def test_history_message_content_is_clipped():
    history = [{"role": "user", "content": "x" * 5000}]
    prompt = load_rewrite_prompt()
    settings = load_rewrite_settings()
    body = build_rewrite_body("Why is it faster?", history, prompt=prompt, settings=settings)
    assert len(body["messages"][1]["content"]) == HISTORY_MESSAGE_CHAR_CAP


def test_system_prompt_roles_only_and_question_last():
    prompt = load_rewrite_prompt()
    settings = load_rewrite_settings()
    body = build_rewrite_body("Why is it faster?", [], prompt=prompt, settings=settings)
    assert body["messages"] == [
        {"role": "system", "content": prompt.template},
        {"role": "user", "content": "Why is it faster?"},
    ]


# ---------------------------------------------------------------------------
# Versioned prompt config
# ---------------------------------------------------------------------------


def test_prompt_version_is_loaded_from_versioned_prompt_file():
    prompt = load_rewrite_prompt()
    assert prompt.version == "p3-t01-rewrite-v1"
    assert prompt.template.strip()
    assert not prompt.template.lstrip().startswith("#"), "comment headers stay out of the model prompt"


def test_decision_records_prompt_version_even_without_a_call():
    decision = rewrite_question("How do I speed up matrix work?", [], gateway=None)
    assert decision.prompt_version == "p3-t01-rewrite-v1"
    assert decision.model is None


def test_prompt_missing_version_raises():
    with pytest.raises(rw.RewritePromptError):
        load_rewrite_prompt(REPO_ROOT / "config" / "prompts" / "nonexistent_rewrite.txt")


# ---------------------------------------------------------------------------
# Invalid rewrite outputs fall back to the original
# ---------------------------------------------------------------------------


def _gateway_with_response(body) -> object:
    def script(request):
        return TransportResponse(200, {"content-type": "application/json"}, body)

    sender = RecordedCaseSender(cases={})
    sender.send = script  # type: ignore[method-assign]
    return make_gateway(sender)


@pytest.mark.parametrize(
    "body,reason_part",
    [
        ({"choices": [{"message": {"content": ""}}]}, "empty"),
        ({"choices": [{"message": {"content": "   "}}]}, "empty"),
        ({"choices": [{"message": {"content": "line one\nline two"}}]}, "multiline"),
        ({"choices": [{"message": {"content": "x" * (MAX_STANDALONE_QUERY_CHARS + 1)}}]}, "too long"),
        ({"choices": []}, "malformed"),
        ({"nope": True}, "malformed"),
    ],
)
def test_invalid_rewrite_output_falls_back_to_original(body, reason_part):
    decision = rewrite_question(
        "Why is it faster?",
        case("pronoun_follow_up")["history"],
        gateway=_gateway_with_response(body),
    )
    assert decision.performed is False
    assert decision.status == "invalid_response"
    assert reason_part in (decision.reason or "")
    assert decision.standalone_query == "Why is it faster?"


def test_valid_output_is_stripped_to_one_line():
    decision = rewrite_question(
        "Why is it faster?",
        case("pronoun_follow_up")["history"],
        gateway=_gateway_with_response(
            {"choices": [{"message": {"content": "  Why does a GPU make matrix work faster?  "}}]}
        ),
    )
    assert decision.performed is True
    assert decision.standalone_query == "Why does a GPU make matrix work faster?"


def test_identical_rewrite_request_is_cached_and_spends_no_second_send():
    sender = RecordedCaseSender()
    gateway = make_gateway(sender)
    c = case("pronoun_follow_up")
    first = rewrite_question(c["question"], c["history"], gateway=gateway)
    second = rewrite_question(c["question"], c["history"], gateway=gateway)
    assert len(sender.calls) == 1, "the content-keyed gateway cache must absorb the repeat"
    assert first.standalone_query == second.standalone_query == "Why does a GPU make matrix work faster?"


def test_standalone_question_keeps_original_when_model_answers_instead():
    # Incident 2027-01-01: with prior turns present the rewrite model
    # ANSWERED the question instead of restating it ("how long is the meal
    # break" -> "45 minutes"; "what is the meal reimbursement" -> a
    # fabricated "capped at 150,000 KRW per month"), and retrieval then ran
    # against the answer fragment. A question that is already standalone
    # must never be replaced by model output (frozen prompt rule 5), however
    # plausible — the original question is the safe retrieval query.
    decision = rewrite_question(
        "how long is the meal break",
        case("pronoun_follow_up")["history"],
        gateway=_gateway_with_response(
            {"choices": [{"message": {"content": "45 minutes"}}]}
        ),
    )
    assert decision.performed is False
    assert decision.status == "standalone_question_kept"
    assert decision.trigger == "prior_turns"
    assert decision.standalone_query == "how long is the meal break"
    assert decision.original_question == "how long is the meal break"
    assert decision.gateway_calls == 1


def test_under_specified_question_still_uses_model_output():
    # Contrast guard: an anaphoric/follow-up question with the SAME
    # answer-shaped model output keeps the rewrite (that is its job).
    decision = rewrite_question(
        "and how about that?",
        case("pronoun_follow_up")["history"],
        gateway=_gateway_with_response(
            {"choices": [{"message": {"content": "standard working hours"}}]}
        ),
    )
    assert decision.performed is True
    assert decision.standalone_query == "standard working hours"


# ---------------------------------------------------------------------------
# PostgreSQL: migration 0006 persistence lifecycle (CITTERAG_PG_DSN gated)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_conversation_message_persistence_lifecycle():
    from apps.api.db import migrate
    from apps.api.db.repository import PsycopgRepository

    migrate.down(PG_DSN, all=True)
    try:
        applied = migrate.up(PG_DSN)
        assert "0006_conversations" in applied
        assert "0007_eval_runs" in applied
        repo = PsycopgRepository(PG_DSN)
        owner = repo.dev_user_id(email="p3-t01-owner@dev.local")
        stranger = repo.dev_user_id(email="p3-t01-stranger@dev.local")
        collection = repo.create_collection(user_id=owner, name="p3-t01", confidential=False)

        conversation = repo.create_conversation(collection_id=collection.id, user_id=owner)
        assert conversation is not None and conversation.collection_id == collection.id
        assert repo.create_conversation(collection_id=collection.id, user_id=stranger) is None
        assert repo.get_conversation(conversation_id=conversation.id, user_id=stranger) is None

        user_message = repo.add_message(
            conversation_id=conversation.id,
            role="user",
            content="Why is it faster?",
            rewritten_query="Why does a GPU make matrix work faster?",
        )
        assistant_message = repo.add_message(
            conversation_id=conversation.id,
            role="assistant",
            content="Because a GPU parallelizes matrix work.",
            answer_json={"abstain": False, "summary": "GPUs parallelize."},
            verifier_json={"results": [{"claim_index": 0, "verdict": "supported", "reason": "ok"}]},
            trace_json={"stages": [{"stage": "rewrite", "latency_ms": 12.5}]},
        )
        messages = repo.list_messages(conversation_id=conversation.id)
        assert [m.id for m in messages] == [user_message.id, assistant_message.id]
        assert messages[0].rewritten_query == "Why does a GPU make matrix work faster?"
        assert messages[0].content == "Why is it faster?"
        assert messages[1].answer_json == {"abstain": False, "summary": "GPUs parallelize."}
        assert messages[1].verifier_json["results"][0]["verdict"] == "supported"
        assert messages[1].trace_json["stages"][0]["latency_ms"] == 12.5
        assert messages[1].rewritten_query is None

        with pytest.raises(Exception):
            repo.add_message(conversation_id=conversation.id, role="bogus", content="x")

        import psycopg

        with psycopg.connect(PG_DSN) as conn:
            conn.execute("DELETE FROM conversations WHERE id = %s", (conversation.id,))
            conn.commit()
        assert repo.list_messages(conversation_id=conversation.id) == []
    finally:
        migrate.down(PG_DSN, all=True)