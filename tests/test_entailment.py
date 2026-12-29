"""P4-T04: batched entailment verification (FR-VER-3, D-F08 stage 3).

One batched verify call per answer carries every claim that survived the
structural + quote gate (P4-T03), with the frozen ``roles.verify`` settings
(Nemotron-3.5-Lightning-30B-A3B — the measured-latency switch from
qwen/qwen4-35b-a3b recorded in D-P5-04, itself the D-P4-02 switch from GLM
5.3-flash). Invalid verifier output is terminal (no repair budget for the
verifier); transport failures follow the gateway's qwen fallback, and a
failed fallback triggers one bounded module-level retry round at the
configured lower claim batch size. Fail-closed: a claim without a validated
verdict can never display as supported.

Zero hosted calls: every test injects a scripted gateway or none at all.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from apps.api.nim_gateway.resilience import CallResult
from apps.api.schemas.answer import AnswerPayload, AnswerSentence
from apps.api.verifier.entailment import (
    DEFAULT_CLAIM_BATCH_SIZE,
    ClaimEntailment,
    VerifyConfigError,
    VerifyPromptError,
    build_verify_body,
    build_verify_claims,
    load_verify_prompt,
    load_verify_settings,
    verify_config_identity,
    verify_entailment,
)
from apps.api.verifier.schemas import (
    VERDICTS,
    VerifierSchemaError,
    parse_verify_output,
)

FIXTURES = Path(__file__).parent / "fixtures" / "verify"

CHUNK_C1 = (
    "The Atlas Sensor Hub supports up to 32 registered sensor channels. "
    "The buffer retains up to 30 days of data at the default sampling "
    "interval for 32 channels."
)
QUOTE_0 = "The Atlas Sensor Hub supports up to 32 registered sensor channels."
QUOTE_1 = "The buffer retains up to 30 days of data at the default sampling interval."

FALLBACK_MODEL = "qwen/qwen4-35b-a3b"
FALLBACK_EXECUTED = {
    "triggered": True,
    "fallback_model": FALLBACK_MODEL,
    "reason": "timeout or HTTP 429",
    "executed": True,
    "latency_ms": 50.0,
}


def fixed_clock() -> datetime:
    return datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def sentence(text: str, quote: str | None, chunk_ids: tuple[str, ...] = ("C1",)) -> AnswerSentence:
    return AnswerSentence(text=text, type="claim", chunk_ids=chunk_ids, quote=quote)


def payload_of(*sentences: AnswerSentence) -> AnswerPayload:
    return AnswerPayload(
        abstain=False,
        abstain_reason=None,
        summary="summary",
        paragraphs=(tuple(sentences),),
    )


def three_claims() -> AnswerPayload:
    """Claims 0/1 quote C1 verbatim; claim 2 quotes C1 but contradicts it."""
    return payload_of(
        sentence("The Atlas Sensor Hub supports up to 32 registered sensor channels.", QUOTE_0),
        sentence("The buffer retains up to 30 days of data at the default sampling interval.", QUOTE_1),
        sentence("The hub supports 64 registered channels.", QUOTE_0),
    )


class ScriptedGateway:
    """Duck-typed gateway: returns scripted CallResults, then raises."""

    def __init__(self, results: list[CallResult]) -> None:
        self._results = list(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, role: str, body: dict[str, Any]) -> CallResult:
        assert role == "verify", f"entailment must only call role 'verify', got {role!r}"
        if not self._results:
            raise AssertionError("unexpected extra gateway call (budget exhausted)")
        self.calls.append((role, body))
        return self._results.pop(0)


def chat_result(
    content: str | None,
    *,
    ok: bool = True,
    error: dict[str, Any] | None = None,
    status_code: int | None = None,
    latency_ms: float = 12.5,
    fallback: dict[str, Any] | None = None,
) -> CallResult:
    body = {"choices": [{"message": {"content": content}}]} if content is not None else {"choices": []}
    return CallResult(
        ok=ok,
        status_code=status_code if status_code is not None else (200 if ok else 504),
        body=body,
        attempts=1,
        cache_hit=False,
        latency_ms=latency_ms,
        error=error,
        fallback=fallback,
    )


def failed_result(fallback: dict[str, Any] | None = None) -> CallResult:
    return chat_result(
        None,
        ok=False,
        error={"kind": "timeout", "message": "upstream timeout"},
        fallback=fallback,
    )


def single_verdict(index: int, verdict: str = "supported") -> str:
    return json.dumps(
        {"results": [{"claim_index": index, "verdict": verdict, "reason": "checked against C1"}]}
    )


# -- prompt ------------------------------------------------------------------


def test_prompt_is_versioned_and_comments_stay_out_of_body():
    prompt = load_verify_prompt()
    assert prompt.version == "p4-t04-verify-v2"
    assert prompt.template.strip()
    assert not any(line.lstrip().startswith("#") for line in prompt.template.splitlines())
    # The prompt demands the exact verifier JSON shape.
    assert "claim_index" in prompt.template
    for verdict in VERDICTS:
        assert verdict in prompt.template


def test_prompt_v2_removes_the_hardcoded_example_index_anchor():
    # D-P5-05 (084 root cause): Lightning echoed the literal example index 0
    # from the v1 prompt when the batch did not start at claim 0. The v2
    # example uses a placeholder, and the sent indices are the only authority.
    prompt = load_verify_prompt()
    assert '"claim_index": 0' not in prompt.template
    assert "<INDEX>" in prompt.template
    assert "Sent claim indices" in prompt.template


def test_prompt_missing_version_header_raises(tmp_path):
    bad = tmp_path / "noversion.txt"
    bad.write_text("Evaluate claims. Return JSON.", encoding="utf-8")
    with pytest.raises(VerifyPromptError):
        load_verify_prompt(bad)


# -- frozen settings ----------------------------------------------------------


def test_settings_trace_frozen_verify_role():
    settings = load_verify_settings()
    assert settings.model == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert settings.max_tokens == 2048
    assert settings.enable_thinking is False
    assert settings.fallback_model == FALLBACK_MODEL
    assert settings.fallback_claim_batch_size == 2


def test_settings_default_batch_size_when_key_absent(tmp_path):
    raw = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    del raw["roles"]["verify"]["fallback"]["claim_batch_size"]
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    settings = load_verify_settings(path)
    assert settings.fallback_claim_batch_size == DEFAULT_CLAIM_BATCH_SIZE


def test_settings_reject_invalid_batch_size(tmp_path):
    raw = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    raw["roles"]["verify"]["fallback"]["claim_batch_size"] = 0
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(VerifyConfigError):
        load_verify_settings(path)


def test_settings_reject_non_boolean_enable_thinking(tmp_path):
    raw = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    raw["roles"]["verify"]["request"]["enable_thinking"] = "false"
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(VerifyConfigError):
        load_verify_settings(path)


def test_config_identity_traces_every_frozen_field():
    prompt = load_verify_prompt()
    settings = load_verify_settings()
    identity = verify_config_identity(prompt.version, settings)
    assert identity == {
        "prompt_version": "p4-t04-verify-v2",
        "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "max_tokens": 2048,
        "enable_thinking": False,
        "fallback_model": FALLBACK_MODEL,
        "fallback_claim_batch_size": 2,
    }


# -- request body -------------------------------------------------------------


def test_body_contract_matches_frozen_p0_verify_wire_format():
    payload = three_claims()
    claim_results = _stage3_claims(payload)
    body = build_verify_body(
        claim_results, prompt=load_verify_prompt(), settings=load_verify_settings()
    )
    assert set(body) == {"model", "messages", "max_tokens", "chat_template_kwargs", "stream"}
    assert body["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert body["max_tokens"] == 2048
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stream"] is False
    system, user = body["messages"]
    assert system["role"] == "system"
    assert "claim_index" in system["content"]
    # All claims together, with quoted evidence and cited chunk text.
    assert "C1: " + CHUNK_C1 in user["content"]
    for index in (0, 1, 2):
        assert f"{index}. " in user["content"]
    assert QUOTE_0 in user["content"]
    assert "The hub supports 64 registered channels." in user["content"]
    # D-P5-05: the exact sent indices are enumerated so the model copies them.
    assert "Sent claim indices: 0, 1, 2" in user["content"]


def test_body_sent_indices_reflect_quote_stage_subsets():
    # The 084 exposure: claim 0 dropped at the quote stage, batch sent [1].
    # The sent-indices line must list exactly the claims actually sent.
    payload = payload_of(
        sentence("Bad quote claim.", "The buffer flies to the moon."),
        sentence("Good claim.", QUOTE_1),
    )
    verified = _verified_results(payload)
    claims = build_verify_claims(verified, payload, {"C1": CHUNK_C1})
    assert [c.claim_index for c in claims] == [1]
    body = build_verify_body(
        claims, prompt=load_verify_prompt(), settings=load_verify_settings()
    )
    user_content = body["messages"][1]["content"]
    assert "Sent claim indices: 1" in user_content


def test_build_verify_claims_skips_quote_stage_failures():
    payload = payload_of(
        sentence("Good claim.", QUOTE_0),
        sentence("Bad quote claim.", "The buffer flies to the moon."),
    )
    claims = build_verify_claims(_verified_results(payload), payload, {"C1": CHUNK_C1})
    assert [c.claim_index for c in claims] == [0]
    assert claims[0].quote == QUOTE_0
    assert claims[0].chunk_texts == (("C1", CHUNK_C1),)


# -- strict verifier output validation -----------------------------------------


def _verified_results(payload: AnswerPayload):
    from apps.api.verifier.structural import verify_answer_claims

    return verify_answer_claims(payload, context_labels=["C1"], chunks_by_label={"C1": CHUNK_C1})


def _stage3_claims(payload: AnswerPayload):
    return build_verify_claims(_verified_results(payload), payload, {"C1": CHUNK_C1})


def test_parse_accepts_all_verdicts():
    verdicts = parse_verify_output(fixture("all_verdicts.json"), expected_indices=[0, 1, 2])
    assert [v.verdict for v in verdicts] == ["supported", "partial", "unsupported"]
    assert all(v.reason.strip() for v in verdicts)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("omitted_claims.json", [0, 1, 2]),   # claim 1 omitted -> coverage gap
        ("duplicate_claims.json", [0, 1, 2]),  # index 0 twice, index 2 missing
        ("out_of_range_claims.json", [0, 1, 2]),  # index 7 not in this answer
        ("invalid_verdict.json", [0, 1]),      # verdict "probably" not allowed
        ("string_index_claims.json", [0]),     # claim_index must be int
        ("extra_entry_key.json", [0]),         # exact entry fields only
        ("extra_root_key.json", [0]),          # exact root fields only
        ("missing_reason.json", [0]),          # reason must be non-empty
        ("multiline_reason.json", [0]),        # reason must be one line
        ("invalid_json.txt", [0]),             # truncated JSON
    ],
)
def test_parse_rejects_contract_violations(name, expected):
    with pytest.raises(VerifierSchemaError):
        parse_verify_output(fixture(name), expected_indices=expected)


def test_parse_rejects_missing_content():
    with pytest.raises(VerifierSchemaError):
        parse_verify_output(None, expected_indices=[0])


# -- orchestration: happy paths ------------------------------------------------


def test_normal_path_makes_one_batched_call_with_all_claims():
    gateway = ScriptedGateway([chat_result(fixture("all_verdicts.json"))])
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "ok"
    assert decision.gateway_calls == 1
    assert len(gateway.calls) == 1
    user_content = gateway.calls[0][1]["messages"][1]["content"]
    for index in (0, 1, 2):
        assert f"{index}. " in user_content
    by_index = {e.claim_index: e for e in decision.entailments}
    assert [by_index[i].status for i in (0, 1, 2)] == ["supported", "partial", "unsupported"]
    assert by_index[0].verdict == "supported"
    assert by_index[0].stage == "entailment"
    assert by_index[0].reason == "claim matches the C1 quote verbatim"
    # Persisted audit: model, raw output, latency, no fallback.
    record = decision.record
    assert record["task"] == "P4-T04"
    assert record["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert record["prompt_version"] == "p4-t04-verify-v2"
    assert "claim_index" in record["raw_output"]
    assert record["fallback"] is None
    assert record["calls"][0]["ok"] is True
    assert record["calls"][0]["latency_ms"] == 12.5
    assert decision.fallback is None


def test_gateway_fallback_success_is_audited():
    gateway = ScriptedGateway(
        [chat_result(fixture("all_verdicts.json"), fallback=dict(FALLBACK_EXECUTED))]
    )
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "ok"
    assert decision.gateway_calls == 1  # the gateway executed the fallback internally
    assert decision.fallback == FALLBACK_EXECUTED
    assert decision.record["fallback"] == FALLBACK_EXECUTED
    assert len(decision.record["fallback_rounds"]) == 0  # no module-level round needed


def test_all_quote_failures_make_zero_gateway_calls():
    payload = payload_of(
        sentence("Bad one.", "The buffer flies to the moon."),
        sentence("Bad two.", "Nothing matches this quote at all."),
        sentence("Bad three.", "Also completely unsupported text."),
    )
    gateway = ScriptedGateway([])  # any call would raise
    decision = verify_entailment(
        payload,
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "ok"
    assert decision.gateway_calls == 0
    assert all(e.status == "unsupported" and e.stage == "quote" for e in decision.entailments)
    assert all(e.verdict is None for e in decision.entailments)


def test_mixed_quote_failures_only_send_surviving_claims_with_original_indices():
    payload = payload_of(
        sentence("The Atlas Sensor Hub supports up to 32 registered sensor channels.", QUOTE_0),
        sentence("Bad quote claim.", "The buffer flies to the moon."),
        sentence("The hub supports 64 registered channels.", QUOTE_0),
    )
    gateway = ScriptedGateway([chat_result(fixture("omitted_claims.json"))])
    decision = verify_entailment(
        payload,
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "ok"
    assert decision.gateway_calls == 1
    user_content = gateway.calls[0][1]["messages"][1]["content"]
    assert "0. " in user_content and "2. " in user_content
    assert "1. " not in user_content  # quote-stage failure never reaches entailment
    by_index = {e.claim_index: e for e in decision.entailments}
    assert [e.claim_index for e in decision.entailments] == [0, 1, 2]
    assert by_index[0].status == "supported"
    assert by_index[1].status == "unsupported"
    assert by_index[1].stage == "quote"
    assert by_index[1].verdict is None
    assert by_index[2].status == "unsupported"  # verifier verdict, quote stage passed


# -- orchestration: invalid verifier output (terminal, no repair) ---------------


def test_invalid_verifier_output_is_terminal_without_repair():
    gateway = ScriptedGateway([chat_result(fixture("omitted_claims.json"))])
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "failed"
    assert decision.gateway_calls == 1  # no repair budget for the verifier
    assert all(e.status == "unavailable" for e in decision.entailments)
    assert all(e.verdict is None for e in decision.entailments)
    assert "claim" in decision.record["error_message"].lower()


def test_invalid_json_output_is_terminal():
    gateway = ScriptedGateway([chat_result(fixture("invalid_json.txt"))])
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "failed"
    assert decision.gateway_calls == 1
    assert "invalid JSON" in decision.record["error_message"]


# -- orchestration: transport failures + Lightning fallback ---------------------


def test_failed_fallback_triggers_one_lower_batch_size_round():
    payload = three_claims()
    gateway = ScriptedGateway(
        [
            failed_result(fallback=dict(FALLBACK_EXECUTED)),
            chat_result(single_verdict(0)),
            chat_result(single_verdict(1, "partial")),
            chat_result(single_verdict(2, "unsupported")),
        ]
    )
    decision = verify_entailment(
        payload,
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        claim_batch_size=1,  # lower than the frozen full-batch size
        clock=fixed_clock,
    )
    assert decision.status == "ok"
    assert decision.gateway_calls == 4  # 1 full batch + 3 single-claim batches
    assert len(gateway.calls) == 4
    # Each batch body carries only its own claims, original indices preserved.
    # calls[1..3] are the single-claim batches for claims 0, 1, 2.
    assert "1. " not in gateway.calls[1][1]["messages"][1]["content"]
    assert "1. " in gateway.calls[2][1]["messages"][1]["content"]
    assert "2. " in gateway.calls[3][1]["messages"][1]["content"]
    by_index = {e.claim_index: e for e in decision.entailments}
    assert [by_index[i].status for i in (0, 1, 2)] == ["supported", "partial", "unsupported"]
    rounds = decision.record["fallback_rounds"]
    assert [r["claim_indices"] for r in rounds] == [[0], [1], [2]]
    assert all(r["ok"] for r in rounds)
    assert decision.fallback == FALLBACK_EXECUTED


def test_lower_batch_round_failure_leaves_claims_unavailable():
    gateway = ScriptedGateway(
        [
            failed_result(fallback=dict(FALLBACK_EXECUTED)),
            failed_result(),
            failed_result(),
        ]
    )
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )  # frozen default batch size 2 -> batches [0,1] and [2]
    assert decision.status == "unavailable"
    assert decision.gateway_calls == 3
    assert all(e.status == "unavailable" and e.verdict is None for e in decision.entailments)
    assert len(decision.record["fallback_rounds"]) == 2


def test_transport_failure_without_fallback_does_not_retry():
    gateway = ScriptedGateway([failed_result(fallback=None)])
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=gateway,
        clock=fixed_clock,
    )
    assert decision.status == "unavailable"
    assert decision.gateway_calls == 1  # no fallback triggered -> no retry round
    assert all(e.status == "unavailable" for e in decision.entailments)


def test_no_gateway_is_unavailable_with_zero_calls():
    decision = verify_entailment(
        three_claims(),
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        gateway=None,
        clock=fixed_clock,
    )
    assert decision.status == "unavailable"
    assert decision.gateway_calls == 0
    assert all(e.status == "unavailable" for e in decision.entailments)


# -- audit record ----------------------------------------------------------------


def test_record_redacts_secrets_and_is_deterministic():
    secret = "SECRET-VERIFY-9f3"
    content = json.dumps(
        {
            "results": [
                {"claim_index": 0, "verdict": "supported", "reason": f"matches C1 near {secret}"}
            ]
        }
    )
    kwargs = dict(
        context_labels=["C1"],
        chunks_by_label={"C1": CHUNK_C1},
        clock=fixed_clock,
        secrets=(secret,),
    )
    gateway_a = ScriptedGateway([chat_result(content)])
    gateway_b = ScriptedGateway([chat_result(content)])
    payload = payload_of(sentence("The Atlas Sensor Hub supports up to 32 registered sensor channels.", QUOTE_0))
    decision_a = verify_entailment(payload, gateway=gateway_a, **kwargs)
    decision_b = verify_entailment(payload, gateway=gateway_b, **kwargs)
    dumped_a = json.dumps(decision_a.record, sort_keys=True)
    dumped_b = json.dumps(decision_b.record, sort_keys=True)
    assert dumped_a == dumped_b
    assert secret not in dumped_a
    assert "[REDACTED]" in dumped_a
    assert decision_a.record["created_at"] == "2026-12-18T12:00:00.000Z"


def test_entailment_status_vocabulary_is_closed():
    """ClaimEntailment.status vocabulary is closed (T05 consumes exactly these)."""
    from apps.api.verifier.entailment import ENTAILMENT_STATUSES

    assert set(ENTAILMENT_STATUSES) == {"supported", "partial", "unsupported", "unavailable"}
    for status in ENTAILMENT_STATUSES:
        entry = ClaimEntailment(
            claim_index=0,
            stage="entailment",
            quote_ok=True,
            quote_reason=None,
            verdict=None,
            reason=None,
            status=status,
        )
        assert entry.status == status