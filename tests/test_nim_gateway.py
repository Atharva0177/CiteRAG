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
        if request.role == "verify" and failure == "bare-array":
            message = response.body["choices"][0]["message"]
            message["content"] = json.dumps(json.loads(message["content"])["results"])
            response.body["usage"]["provider_note"] = f"Bearer {SECRET}"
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
    assert [result.outcome for result in results] == [
        "passed",
        "failed",
        "not_attempted",
        "not_attempted",
        "not_attempted",
    ]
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


def test_invalid_verify_content_preserves_envelope_metadata_without_passing():
    sender = MixedSender({"verify": "bare-array"})
    result = run_primary_roles(load_contracts(), sender, secrets=(SECRET,))[4]

    value = result.to_dict()
    assert SECRET not in json.dumps(value)
    assert "[REDACTED]" in value["usage"]["provider_note"]
    assert result.outcome == "failed"
    assert result.error["kind"] == "schema_mismatch"
    assert value["observed_model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert value["finish_reason"] == "stop"
    assert value["usage"]["completion_tokens_details"]["reasoning_tokens"] == 4
    assert value["reasoning"] == {
        "message_fields_present": ["reasoning_content"],
        "usage_reasoning_tokens": 4,
    }
    assert value["validation"]["model_match"] is True
    assert result.fallback["triggered"] is False


def test_verify_timeout_records_qwen_fallback_without_executing_it():
    sender = MixedSender({"verify": TransportFailure("timeout", "Hosted request timed out")})
    results = run_primary_roles(load_contracts(), sender)

    assert len(sender.calls) == 5
    assert results[4].outcome == "failed"
    assert results[4].fallback["triggered"] is True
    assert results[4].fallback["fallback_model"] == "qwen/qwen4-35b-a3b"
    assert results[4].fallback["reason"] == (
        "Nemotron-3.5-Lightning-30B-A3B timed out or was rate limited; "
        "review qwen/qwen4-35b-a3b with a lower claim batch size"
    )
    assert results[4].fallback["executed"] is False


def test_response_model_alias_is_flagged_not_rewritten_or_hidden():
    sender = MixedSender({"embed": "alias"})
    result = run_primary_roles(load_contracts(), sender)[0]

    assert result.outcome == "passed"
    assert result.to_dict()["requested_model"] == "nvidia/nemotron-3.5-embed-8b"
    assert result.to_dict()["observed_model"] == "provider/model-alias"
    assert result.to_dict()["validation"]["model_match"] is False
    assert "response model differs from requested model" in result.to_dict()["validation"]["warnings"]
