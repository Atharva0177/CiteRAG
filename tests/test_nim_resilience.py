"""P2-T05: resilient NIM gateway controls — offline, zero hosted calls.

Covers the D-F10 hosted-call control: one central call path enforcing
measured per-model limits (token buckets, embed batch/char caps from the
frozen config), bounded exponential backoff with jitter, per-model circuit
breakers, concurrency caps, deterministic content-keyed caching, executed
PRD-named fallbacks with reason/latency audit, and secret redaction.

Every test runs offline against scripted/recorded senders; the network is
never used and no quota is spent.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from apps.api.nim_gateway.contracts import EXPECTED_ROUTES, FALLBACK_MODELS, request_contract_violation
from apps.api.nim_gateway.rate_limit import CallLedger
from apps.api.nim_gateway.resilience import (
    CallResult,
    GatewayControls,
    HostedCallGateway,
    load_gateway_controls,
)
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.nim_gateway.transport import TransportFailure, TransportResponse

REPO_ROOT = Path(__file__).resolve().parents[1]
MODELS_YAML = REPO_ROOT / "config" / "models.yaml"
EMBED_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "nim" / "embed.json"
FIXED_NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)

ANSWER_FALLBACK = "llama-3.3-nemotron-super-49b-v1.5"
VERIFY_FALLBACK = "nvidia/nemotron-3.5-lightning-30b-a3b"


def make_controls(**overrides) -> GatewayControls:
    base = dict(
        schema_version=1,
        token_bucket_capacity=40.0,
        token_bucket_refill_per_second=0.6667,
        retry_max_attempts=4,
        retry_base_delay_seconds=0.0,
        retry_max_delay_seconds=0.0,
        retry_jitter_ratio=0.25,
        breaker_failure_threshold=2,
        breaker_recovery_seconds=30.0,
        min_start_interval_seconds=1.6,
        max_concurrency=4,
        embed_batch_limit=32,
        embed_safe_max_chars=60000,
        answer_fallback_model=ANSWER_FALLBACK,
        verify_fallback_model=VERIFY_FALLBACK,
    )
    base.update(overrides)
    return GatewayControls(**base)


def embed_body(model: str = "nvidia/nemotron-3.5-embed-8b") -> dict:
    return {
        "model": model,
        "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
        "usage": {"prompt_tokens": 2, "total_tokens": 2},
    }


def ok_response(body=None, model: str = "nvidia/nemotron-3.5-embed-8b") -> TransportResponse:
    return TransportResponse(200, {"content-type": "application/json"}, body or embed_body(model))


class ScriptedSender:
    """Offline sender: replays a scripted list of responses/failures; records calls."""

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls: list = []
        self.max_in_flight = 0
        self._in_flight = 0
        self._lock = threading.Lock()

    def send(self, request) -> TransportResponse:
        self.calls.append(request)
        with self._lock:
            self._in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self._in_flight)
        try:
            if not self.script:
                raise AssertionError("sender script exhausted")
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            if callable(step):
                return step(request)
            return step
        finally:
            with self._lock:
                self._in_flight -= 1


class ContractCheckingSender:
    """Scripted sender that first applies the real transport contract validation.

    The offline suite's ScriptedSender bypasses HttpxSender's pre-HTTP checks,
    which is how the live 2026-12-19 fallback-contract bug stayed invisible:
    D-F03 fallback RequestSpecs carry the fallback model, which the transport
    contract rejected as contract_mismatch before any HTTP was sent.
    """

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls: list = []

    def send(self, request) -> TransportResponse:
        violation = request_contract_violation(request)
        if violation is not None:
            raise TransportFailure("contract_mismatch", violation)
        self.calls.append(request)
        if not self.script:
            raise AssertionError("sender script exhausted")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def make_gateway(sender, controls=None, *, secrets=(), delays=None) -> HostedCallGateway:
    return HostedCallGateway(
        sender,
        controls=controls or make_controls(),
        secrets=secrets,
        ledger=CallLedger(clock=lambda: FIXED_NOW),
        sleeper=(delays.append if delays is not None else lambda _s: None),
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )


# ---------------------------------------------------------------------------
# Versioned gateway controls (frozen config, no invented values)
# ---------------------------------------------------------------------------


def test_load_gateway_controls_reads_frozen_config():
    controls = load_gateway_controls(MODELS_YAML)
    assert controls.token_bucket_capacity == 40.0
    assert controls.retry_max_attempts == 4
    assert controls.retry_base_delay_seconds == 0.5
    assert controls.retry_max_delay_seconds == 8.0
    assert controls.retry_jitter_ratio == 0.25
    assert controls.breaker_failure_threshold == 10
    assert controls.breaker_recovery_seconds == 30.0
    assert controls.min_start_interval_seconds == 1.6
    assert controls.max_concurrency >= 1
    assert controls.embed_batch_limit == 32  # largest observed batch (D-P0-04/P0-T08)
    assert controls.embed_safe_max_chars == 60000  # frozen safe char margin
    assert controls.answer_fallback_model == ANSWER_FALLBACK
    assert controls.verify_fallback_model == VERIFY_FALLBACK


def test_load_gateway_controls_missing_file_raises(tmp_path):
    with pytest.raises((OSError, ValueError)):
        load_gateway_controls(tmp_path / "absent.yaml")


def test_load_gateway_controls_missing_key_raises(tmp_path):
    broken = yaml.safe_load(MODELS_YAML.read_text(encoding="utf-8"))
    del broken["gateway"]["concurrency"]
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(broken), encoding="utf-8")
    with pytest.raises(ValueError):
        load_gateway_controls(path)


def test_gateway_controls_are_immutable():
    controls = make_controls()
    with pytest.raises(Exception):
        controls.max_concurrency = 99  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Central call path + measured embed batch/char enforcement
# ---------------------------------------------------------------------------


def test_call_success_replays_recorded_fixture_and_records_ledger():
    fixture = json.loads(EMBED_FIXTURE.read_text(encoding="utf-8"))
    body = fixture["response"]["body"]
    sender = ScriptedSender([TransportResponse(200, {"content-type": "application/json"}, body)])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": ["What makes a citation verifiable?"], "input_type": "query"})
    assert result.ok
    assert result.body == body
    assert result.cache_hit is False
    entries = gateway.ledger.to_list()
    assert len(entries) == 1
    assert entries[0]["outcome"] == "passed"
    assert entries[0]["role"] == "embed"
    assert entries[0]["model"] == "nvidia/nemotron-3.5-embed-8b"


def test_embed_batch_over_measured_limit_rejected_without_send():
    sender = ScriptedSender([])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": [f"text {i}" for i in range(33)]})
    assert not result.ok
    assert result.error is not None and result.error["kind"] == "batch_limit"
    assert "32" in result.error["message"]
    assert sender.calls == []


def test_embed_batch_at_measured_limit_allowed():
    sender = ScriptedSender([ok_response()])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": [f"text {i}" for i in range(32)]})
    assert result.ok
    assert len(sender.calls) == 1


def test_embed_input_over_safe_char_cap_rejected_without_send():
    sender = ScriptedSender([])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": ["a" * 60001]})
    assert not result.ok
    assert result.error is not None and result.error["kind"] == "char_limit"
    assert sender.calls == []


def test_conflicting_model_in_body_rejected_without_send():
    sender = ScriptedSender([])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"model": "some/other-model", "input": ["x"]})
    assert not result.ok
    assert result.error is not None and result.error["kind"] == "contract_mismatch"
    assert sender.calls == []


def test_unknown_role_rejected():
    gateway = make_gateway(ScriptedSender([]))
    with pytest.raises(ValueError):
        gateway.call("embedd", {"input": ["x"]})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Deterministic content-keyed caching (zero quota on hits)
# ---------------------------------------------------------------------------


def test_identical_request_served_from_cache_without_second_send():
    sender = ScriptedSender([ok_response()])
    gateway = make_gateway(sender)
    first = gateway.call("embed", {"input": ["same text"]})
    second = gateway.call("embed", {"input": ["same text"]})
    assert first.ok and second.ok
    assert second.cache_hit is True
    assert second.body == first.body
    assert len(sender.calls) == 1
    assert any(entry["outcome"] == "cache_hit" for entry in gateway.ledger.to_list())


def test_cache_key_is_canonical_ignoring_body_key_order():
    sender = ScriptedSender([ok_response(), ok_response()])
    gateway = make_gateway(sender)
    first = gateway.call("rerank", {"query": "q", "candidates": ["a", "b"]})
    second = gateway.call("rerank", {"candidates": ["a", "b"], "query": "q"})
    assert first.ok and second.ok
    assert second.cache_hit is True
    assert len(sender.calls) == 1


def test_different_content_is_a_cache_miss():
    sender = ScriptedSender([ok_response(), ok_response()])
    gateway = make_gateway(sender)
    first = gateway.call("embed", {"input": ["one"]})
    second = gateway.call("embed", {"input": ["two"]})
    assert first.ok and second.ok
    assert first.cache_hit is False and second.cache_hit is False
    assert len(sender.calls) == 2


def test_failed_response_is_never_cached():
    failure = TransportResponse(400, {}, {"error": {"message": "bad input"}})
    sender = ScriptedSender([failure, ok_response()])
    gateway = make_gateway(sender)
    first = gateway.call("embed", {"input": ["x"]})
    second = gateway.call("embed", {"input": ["x"]})
    assert not first.ok
    assert second.ok and second.cache_hit is False
    assert len(sender.calls) == 2


# ---------------------------------------------------------------------------
# Bounded retries, per-model breakers, concurrency cap
# ---------------------------------------------------------------------------


def test_retry_storm_is_bounded_to_max_attempts():
    throttled = TransportResponse(429, {}, {"error": {"message": "Rate limit exceeded"}})
    sender = ScriptedSender([throttled, throttled, throttled, throttled])
    controls = make_controls(retry_base_delay_seconds=0.5, retry_max_delay_seconds=8.0)
    delays: list[float] = []
    gateway = make_gateway(sender, controls, delays=delays)
    result = gateway.call("embed", {"input": ["x"]})
    assert not result.ok
    assert result.status_code == 429
    assert len(sender.calls) == 4  # exactly max_attempts, never more
    entry = gateway.ledger.to_list()[-1]
    assert entry["retry_count"] == 3
    assert entry["outcome"] == "retry_exhausted"


def test_backoff_sequence_is_exponential_and_bounded():
    throttled = TransportResponse(429, {}, {"error": {"message": "slow down"}})
    sender = ScriptedSender([throttled, throttled, throttled, ok_response()])
    controls = make_controls(retry_base_delay_seconds=0.5, retry_max_delay_seconds=8.0)
    delays: list[float] = []
    gateway = make_gateway(sender, controls, delays=delays)
    result = gateway.call("embed", {"input": ["x"]})
    assert result.ok
    assert delays == [0.5, 1.0, 2.0]  # rand=0.5 → zero jitter; capped by max_delay


def test_retry_after_header_wins_over_backoff():
    throttled = TransportResponse(429, {"retry-after": "2"}, {"error": {"message": "slow down"}})
    sender = ScriptedSender([throttled, throttled, ok_response()])
    controls = make_controls(retry_base_delay_seconds=0.5, retry_max_delay_seconds=8.0)
    delays: list[float] = []
    gateway = make_gateway(sender, controls, delays=delays)
    result = gateway.call("embed", {"input": ["x"]})
    assert result.ok
    assert all(delay >= 2.0 for delay in delays)


def test_breaker_opens_per_model_and_isolates_other_models():
    bad = TransportResponse(400, {}, {"error": {"message": "nope"}})
    sender = ScriptedSender([bad, bad, ok_response()])
    gateway = make_gateway(sender)
    first = gateway.call("embed", {"input": ["a"]})
    second = gateway.call("embed", {"input": ["b"]})
    assert not first.ok and not second.ok
    third = gateway.call("embed", {"input": ["c"]})
    assert not third.ok
    assert third.error is not None and third.error["kind"] == "circuit_open"
    assert len(sender.calls) == 2  # breaker blocked the third send
    # A different model keeps its own closed breaker: no cross-model leakage.
    rerank_ok = TransportResponse(
        200, {}, {"model": "nvidia/nemotron-3.5-rerank-8b", "results": [{"index": 0}]}
    )
    sender.script.append(rerank_ok)
    other = gateway.call("rerank", {"query": "q", "candidates": ["a"]})
    assert other.ok
    assert any(entry["outcome"] == "circuit_open" for entry in gateway.ledger.to_list())


def test_concurrency_cap_limits_in_flight_calls():
    def slow_ok(_request):
        time.sleep(0.02)
        return ok_response()

    sender = ScriptedSender([slow_ok] * 8)
    gateway = make_gateway(sender, make_controls(max_concurrency=4))
    results: list[CallResult] = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        outcome = gateway.call("embed", {"input": [f"text {i}"]})
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(results) == 8
    assert all(result.ok for result in results)
    assert len(sender.calls) == 8
    assert sender.max_in_flight <= 4


# ---------------------------------------------------------------------------
# Executed PRD-named fallbacks with reason/latency audit (D-F03)
# ---------------------------------------------------------------------------


def test_answer_404_executes_named_fallback_with_audit():
    gone = TransportResponse(404, {}, {"error": {"message": "model not found"}})
    fallback_body = {
        "model": ANSWER_FALLBACK,
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"total_tokens": 5},
    }
    sender = ScriptedSender([gone, ok_response(fallback_body, ANSWER_FALLBACK)])
    gateway = make_gateway(sender)
    result = gateway.call("answer", {"messages": [{"role": "user", "content": "hi"}]})
    assert result.ok
    assert result.fallback is not None
    assert result.fallback["triggered"] is True
    assert result.fallback["executed"] is True
    assert result.fallback["fallback_model"] == ANSWER_FALLBACK
    assert result.fallback["reason"]
    assert result.fallback["latency_ms"] >= 0.0
    fallback_request = sender.calls[1]
    assert fallback_request.model == ANSWER_FALLBACK
    assert fallback_request.url == EXPECTED_ROUTES["answer"]
    assert fallback_request.body["model"] == ANSWER_FALLBACK
    ledger_models = {entry["model"] for entry in gateway.ledger.to_list()}
    assert {"nvidia/nemotron-3.5-super-vl-120b-a12b", ANSWER_FALLBACK} <= ledger_models


def test_verify_timeout_exhaustion_falls_back_to_lightning():
    timeouts = [TransportFailure("timeout", "Hosted request timed out")] * 4
    fallback_body = {
        "model": VERIFY_FALLBACK,
        "choices": [{"message": {"content": "verified"}}],
        "usage": {"total_tokens": 7},
    }
    sender = ScriptedSender([*timeouts, ok_response(fallback_body, VERIFY_FALLBACK)])
    gateway = make_gateway(sender)
    result = gateway.call("verify", {"messages": [{"role": "user", "content": "check claims"}]})
    assert result.ok
    assert result.fallback is not None and result.fallback["executed"] is True
    assert result.fallback["fallback_model"] == VERIFY_FALLBACK
    assert len(sender.calls) == 5  # 4 bounded attempts + 1 fallback call


def test_fallback_requests_survive_real_transport_contract_validation():
    """Regression: D-F03 fallbacks must pass the same contract HttpxSender enforces.

    Live run 4 (2026-12-19): glm-5.3-flash verify timed out 4x180s, the
    Lightning fallback was rejected in 0.047ms as contract_mismatch, and the
    bounded retry round died the same way. ScriptedSender cannot catch this
    class of bug; this sender validates every request first.
    """
    timeouts = [TransportFailure("timeout", "Hosted request timed out")] * 4
    fallback_body = {
        "model": VERIFY_FALLBACK,
        "choices": [{"message": {"content": "verified"}}],
        "usage": {"total_tokens": 7},
    }
    sender = ContractCheckingSender([*timeouts, ok_response(fallback_body, VERIFY_FALLBACK)])
    gateway = make_gateway(sender)
    result = gateway.call("verify", {"messages": [{"role": "user", "content": "check claims"}]})
    assert result.ok
    assert result.fallback is not None and result.fallback["executed"] is True
    assert result.fallback["fallback_model"] == VERIFY_FALLBACK
    assert len(sender.calls) == 5


def test_frozen_fallback_models_are_contract_approved():
    controls = load_gateway_controls(MODELS_YAML)
    assert controls.answer_fallback_model in FALLBACK_MODELS["answer"]
    assert controls.verify_fallback_model in FALLBACK_MODELS["verify"]


def test_contract_rejects_fallback_model_under_wrong_role():
    # Lightning is approved for verify only; the same model under answer must fail.
    violation = request_contract_violation(
        RequestSpec(
            role="answer",
            model=VERIFY_FALLBACK,
            method="POST",
            url=EXPECTED_ROUTES["answer"],
            body={"model": VERIFY_FALLBACK},
        )
    )
    assert violation is not None


def test_fallback_failure_is_reported_with_audit_never_silent():
    gone = TransportResponse(404, {}, {"error": {"message": "model not found"}})
    sender = ScriptedSender([gone, gone])
    gateway = make_gateway(sender)
    result = gateway.call("answer", {"messages": [{"role": "user", "content": "hi"}]})
    assert not result.ok
    assert result.fallback is not None
    assert result.fallback["executed"] is True
    assert result.fallback["reason"]
    assert "latency_ms" in result.fallback
    assert result.error is not None


def test_fallback_failure_keeps_primary_error_and_audits_fallback_error():
    """Regression (2026-12-21): the primary diagnostic was masked by the
    fallback's error. A verify call whose four bounded attempts all timed
    out and whose Lightning fallback then returned HTTP 410 recorded only
    the fallback error — the timeout that triggered the fallback (and the
    reason for it) was lost, and ``error`` disagreed with the reported
    ``status_code``. The primary error must survive; the fallback's own
    failure must be audited on the fallback record."""
    timeouts = [TransportFailure("timeout", "Hosted request timed out")] * 4
    gone = TransportResponse(410, {}, {"error": {"message": "gone"}})
    sender = ScriptedSender([*timeouts, gone])
    gateway = make_gateway(sender)
    result = gateway.call("verify", {"messages": [{"role": "user", "content": "check claims"}]})
    assert not result.ok
    assert result.fallback is not None and result.fallback["executed"] is True
    # The primary error survives and is consistent with the reported status.
    assert result.error is not None and result.error["kind"] == "timeout"
    assert result.status_code is None  # a timed-out attempt has no HTTP status
    # The fallback's own failure is audited on the fallback record.
    assert result.fallback["status_code"] == 410
    assert result.fallback["error"]["kind"] == "http_error"


def test_no_fallback_for_roles_without_prd_named_fallback():
    bad = TransportResponse(400, {}, {"error": {"message": "bad input"}})
    sender = ScriptedSender([bad])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": ["x"]})
    assert not result.ok
    assert result.fallback is None


# ---------------------------------------------------------------------------
# Secret redaction (D-F10: keys never logged, sensitive payloads redacted)
# ---------------------------------------------------------------------------


def test_secrets_redacted_from_bodies_errors_and_ledger():
    secret = "sk-secret-123"
    bad = TransportResponse(
        400,
        {"x-ratelimit-remaining": "0"},
        {"error": {"message": f"Invalid API key {secret}"}},
    )
    sender = ScriptedSender([bad])
    gateway = make_gateway(sender, secrets=(secret,))
    result = gateway.call("embed", {"input": ["x"]})
    assert not result.ok
    dumped = json.dumps(
        {"body": result.body, "error": result.error, "ledger": gateway.ledger.to_list()},
        ensure_ascii=False,
    )
    assert secret not in dumped


def test_ledger_records_only_allowlisted_headers():
    response = TransportResponse(
        200,
        {"content-type": "application/json", "authorization": "Bearer sk-live", "x-ratelimit-remaining": "39"},
        embed_body(),
    )
    sender = ScriptedSender([response])
    gateway = make_gateway(sender)
    result = gateway.call("embed", {"input": ["x"]})
    assert result.ok
    entry = gateway.ledger.to_list()[-1]
    assert set(entry["rate_limit_headers"]) <= {"x-ratelimit-remaining"}
    assert "sk-live" not in json.dumps(gateway.ledger.to_list())


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_replayed_scenarios_produce_identical_ledgers():
    def build():
        bad = TransportResponse(429, {"retry-after": "1"}, {"error": {"message": "slow"}})
        sender = ScriptedSender([bad, bad, ok_response()])
        gateway = make_gateway(sender, delays=[])
        gateway.call("embed", {"input": ["x"]})
        gateway.call("embed", {"input": ["x"]})  # cache hit
        return gateway.ledger.to_list()

    assert build() == build()