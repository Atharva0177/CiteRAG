import json
import math
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from apps.api.config import Settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import EXPECTED_ROUTES, ROLE_NAMES, load_contracts
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import (
    LIVE_REASON,
    FixtureSender,
    HttpxSender,
    TransportFailure,
    assert_live_reason,
    assert_p0_t04_live_allowed,
)

SECRET = "unit-test-secret-value"
P0_T05_REASON = "P0-T05 embedding/rerank contract and multilingual quality measurement"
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


def test_expected_reason_gate_preserves_default_and_accepts_explicit_procedure():
    assert_p0_t04_live_allowed(settings())
    assert_live_reason(settings())

    p0_t05 = settings(live_call_reason=P0_T05_REASON)
    assert_live_reason(p0_t05, expected_reason=P0_T05_REASON)

    with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        assert_p0_t04_live_allowed(p0_t05)
    with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        assert_live_reason(settings(), expected_reason=P0_T05_REASON)


def test_sender_uses_explicit_reason_and_denies_mismatch_before_handler():
    calls = []

    def handler(request):
        calls.append(request)
        return success_handler(request)

    with HttpxSender(
        settings(live_call_reason=P0_T05_REASON),
        expected_reason=P0_T05_REASON,
        transport=httpx.MockTransport(handler),
    ) as sender:
        assert sender.send(embed_request()).status_code == 200
    assert len(calls) == 1

    with HttpxSender(
        settings(),
        expected_reason=P0_T05_REASON,
        transport=httpx.MockTransport(handler),
    ) as sender:
        with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
            sender.send(embed_request())

    with HttpxSender(
        settings(live_call_reason=P0_T05_REASON),
        transport=httpx.MockTransport(handler),
    ) as sender:
        with pytest.raises(HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
            sender.send(embed_request())
    assert len(calls) == 1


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


def test_live_sender_accepts_exact_lightning_verifier_contract():
    request = build_smoke_requests(load_contracts())["verify"]

    def verify_handler(http_request):
        assert http_request.url == httpx.URL(request.url)
        assert json.loads(http_request.content)["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
        return httpx.Response(
            200,
            json={
                "model": request.model,
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
            },
        )

    sender = HttpxSender(settings(), transport=httpx.MockTransport(verify_handler))
    result = sender.send(request)

    assert result.status_code == 200
    assert result.body["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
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


def test_approved_fallback_model_reaches_handler_for_its_role():
    # D-F03 named fallbacks share the role's route; the transport contract
    # must approve them. Live run 4 (2026-12-19): the gateway's Lightning
    # verify fallback was rejected as contract_mismatch before any HTTP,
    # killing the designed resilience path.
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    sender = HttpxSender(settings(), transport=httpx.MockTransport(handler))
    for role, model in (
        ("answer", "llama-3.3-nemotron-super-49b-v1.5"),
        ("verify", "qwen/qwen4-35b-a3b"),
    ):
        request = RequestSpec(
            role=role,
            model=model,
            method="POST",
            url=EXPECTED_ROUTES[role],
            body={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 64},
        )
        response = sender.send(request)
        assert response.status_code == 200
    assert len(seen) == 2
    sender.close()


def test_fallback_model_under_wrong_role_never_reaches_handler():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    sender = HttpxSender(settings(), transport=httpx.MockTransport(handler))
    request = RequestSpec(
        role="verify",
        model="llama-3.3-nemotron-super-49b-v1.5",  # approved for answer only
        method="POST",
        url=EXPECTED_ROUTES["verify"],
        body={"model": "llama-3.3-nemotron-super-49b-v1.5"},
    )
    with pytest.raises(TransportFailure) as failure:
        sender.send(request)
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
