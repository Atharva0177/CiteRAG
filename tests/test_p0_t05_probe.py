import json
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_CHAR_LIMIT,
    MIN_LIVE_START_INTERVAL_SECONDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.transport import TransportFailure, TransportResponse
from apps.api.probe_model_capabilities import (
    ProbeExecutor,
    ProbeFixtureSender,
    _boundary_text,
    run_procedure,
    run_remaining_procedure,
)
from packages.eval.p0_multilingual import load_corpus, load_queries

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
CAPACITY_REJECTIONS = frozenset({400, 413, 422})


class StubSender:
    def __init__(self, *responses):
        self._responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class OverrideSender:
    def __init__(self, override):
        self.base = ProbeFixtureSender(FIXTURES)
        self.override = override
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        response = self.override(request)
        return self.base.send(request) if response is None else response


def _dataset():
    return load_corpus(FIXTURES / "corpus.jsonl"), load_queries(FIXTURES / "queries.jsonl")


def _error_response(status):
    return TransportResponse(
        status,
        {"content-type": "application/json"},
        {"error": {"message": "Synthetic injected failure", "type": "invalid_request_error"}},
    )


def _offline_executor(sender):
    def forbidden_sleep(_):
        raise AssertionError("Offline replay must not sleep")

    return ProbeExecutor(sender, live=False, sleep=forbidden_sleep)


def _embed_request(count=1):
    return build_embed_batch_request(
        load_contracts().for_role("embed"),
        [f"probe input {index}" for index in range(count)],
        input_type="passage",
        truncate="NONE",
    )


def _rerank_request(count=30):
    return build_rerank_candidates_request(
        load_contracts().for_role("rerank"),
        "probe query",
        [f"candidate {index}" for index in range(count)],
        truncate="NONE",
    )


def _embed_response(count=1, *, status=200, dimensions=2, total=None):
    body = {
        "model": "nvidia/nemotron-3.5-embed-8b",
        "data": [
            {"index": index, "embedding": [float(index + 1)] * dimensions}
            for index in range(count)
        ],
        "usage": {"total_tokens": total if total is not None else count * 4},
    }
    return TransportResponse(status, {"content-type": "application/json"}, body)


def _rerank_response(count=30, *, status=200):
    body = {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "rankings": [{"index": index, "logit": float(count - index)} for index in range(count)],
    }
    return TransportResponse(status, {"content-type": "application/json"}, body)


def test_call_validation_and_terminal_stop_happen_before_transport():
    sender = StubSender(_embed_response())
    executor = ProbeExecutor(sender, live=False)

    with pytest.raises(ValueError, match="budget slot"):
        executor.call("embed-batch-01", 0, _embed_request(), kind="embed", expected_count=1)
    with pytest.raises(ValueError, match="stable probe ID"):
        executor.call("embed-batch-02", 1, _embed_request(), kind="embed", expected_count=1)
    with pytest.raises(ValueError, match="positive"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=0)
    with pytest.raises(ValueError, match="kind"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="rerank", expected_count=1)
    assert sender.requests == []
    assert executor.results == ()


def test_optional_slot_gap_preserves_budget_and_contiguous_attempt_sequence():
    sender = StubSender(_rerank_response(30), _embed_response(4))
    executor = ProbeExecutor(sender, live=False)

    first = executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    second = executor.call(
        "quality-passages-01", 12, _embed_request(4), kind="embed", expected_count=4
    )

    assert (first.sequence, first.budget_slot) == (1, 10)
    assert (second.sequence, second.budget_slot) == (2, 12)
    assert first.outcome == second.outcome == "passed"
    assert first.to_dict()["retry_count"] == 0
    assert first.to_dict()["fallback_executed"] is False


def test_live_send_starts_are_at_least_1_6_seconds_apart():
    now = [10.0]
    sleeps = []

    def sleep(duration):
        sleeps.append(duration)
        now[0] += duration

    sender = StubSender(_rerank_response(30), _rerank_response(31))
    executor = ProbeExecutor(
        sender,
        live=True,
        monotonic_clock=lambda: now[0],
        sleep=sleep,
    )
    executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    executor.call("rerank-capacity-31", 11, _rerank_request(31), kind="rerank", expected_count=31)

    assert sleeps == [MIN_LIVE_START_INTERVAL_SECONDS]
    assert now[0] >= 10.0 + MIN_LIVE_START_INTERVAL_SECONDS
    assert len(sender.requests) == 2


def test_offline_replay_never_sleeps():
    def forbidden_sleep(_):
        raise AssertionError("Offline replay must not sleep")

    sender = StubSender(_rerank_response(30), _rerank_response(31))
    executor = ProbeExecutor(sender, live=False, sleep=forbidden_sleep)
    executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    executor.call("rerank-capacity-31", 11, _rerank_request(31), kind="rerank", expected_count=31)
    assert len(sender.requests) == 2


@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_and_rate_limit_statuses_stop_all_later_calls(status):
    persisted = []
    sender = StubSender(_embed_response(status=status), _embed_response())
    executor = ProbeExecutor(sender, live=False, on_result=persisted.append)

    result = executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)

    assert result.outcome == "failed"
    assert result.stop_after is True
    assert result.sequence == 1
    assert persisted == [result]
    with pytest.raises(RuntimeError, match="stopped"):
        executor.call("embed-batch-02", 2, _embed_request(2), kind="embed", expected_count=2)
    assert len(sender.requests) == 1
    assert len(executor.results) == 1


def test_anticipated_status_requires_explicit_probe_context():
    allowed = ProbeExecutor(StubSender(_embed_response(status=413)), live=False)
    result = allowed.call(
        "embed-token-10241-none",
        8,
        _embed_request(),
        kind="embed",
        expected_count=1,
        anticipated_statuses=frozenset({400, 413, 422}),
    )
    assert result.outcome == "anticipated_rejection"
    assert result.stop_after is False

    denied_sender = StubSender(_embed_response(status=413))
    denied = ProbeExecutor(denied_sender, live=False)
    with pytest.raises(ValueError, match="anticipated probe context"):
        denied.call(
            "embed-token-10240-none",
            7,
            _embed_request(),
            kind="embed",
            expected_count=1,
            anticipated_statuses=frozenset({400, 413, 422}),
        )
    assert denied_sender.requests == []
    result = denied.call("embed-token-10240-none", 7, _embed_request(), kind="embed", expected_count=1)
    assert result.outcome == "failed"
    assert result.stop_after is True


def test_transport_failure_is_persisted_and_recursively_redacted():
    sender = StubSender(
        TransportFailure(
            "timeout",
            "Bearer fixture-secret",
            body={"authorization": "fixture-secret", "nested": [{"message": "Bearer fixture-secret"}]},
        )
    )
    executor = ProbeExecutor(sender, live=False, secrets=("fixture-secret",))
    result = executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)

    assert result.outcome == "failed"
    assert result.error["kind"] == "timeout"
    serialized = json.dumps(result.to_dict())
    assert "fixture-secret" not in serialized
    assert "Bearer [REDACTED]" in serialized


def test_successful_overlimit_response_is_contract_contradiction_and_stops():
    executor = ProbeExecutor(StubSender(_embed_response(total=10241)), live=False)
    result = executor.call(
        "embed-token-10241-none",
        8,
        _embed_request(),
        kind="embed",
        expected_count=1,
        anticipated_statuses=frozenset({400, 413, 422}),
        stop_on_success=True,
    )

    assert result.outcome == "failed"
    assert result.error["kind"] == "contract_contradiction"
    assert result.measurement is not None
    assert result.stop_after is True


def test_live_embed_requires_and_enforces_4096_dimensions():
    sender = StubSender(_embed_response(dimensions=2))
    executor = ProbeExecutor(sender, live=True)
    with pytest.raises(ValueError, match="4096"):
        executor.call("embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1)
    assert sender.requests == []

    result = executor.call(
        "embed-batch-01", 1, _embed_request(), kind="embed", expected_count=1, expected_dimension=4096
    )
    assert result.outcome == "failed"
    assert result.error["kind"] == "response_validation"
    assert len(sender.requests) == 1


def test_complete_fixture_replay_runs_31_serial_probes_and_all_quality_queries():
    sender = ProbeFixtureSender(FIXTURES)
    executor = _offline_executor(sender)
    passages, queries = _dataset()

    outcome = run_procedure(executor, FixtureEmbedTokenizer(), passages, queries, expected_dimension=None)

    assert outcome.complete is True
    assert outcome.error is None
    assert outcome.contract.hosted_delta == 1
    assert outcome.contract.largest_successful_batch == 32
    assert outcome.contract.batch_four_passed is True
    assert outcome.contract.rerank_30_passed is True
    assert len(outcome.results) == 31
    assert [item.sequence for item in outcome.results] == list(range(1, 32))
    assert [item.budget_slot for item in outcome.results] == list(range(1, 32))
    assert outcome.results[7].outcome == "anticipated_rejection"
    assert all(item.outcome == "passed" for item in outcome.results[:7] + outcome.results[8:])
    assert len(outcome.quality.outcomes) == 12
    assert set(outcome.quality.language_summaries) == {"en", "hi", "mr"}
    assert all(summary["n"] == 4 for summary in outcome.quality.language_summaries.values())
    assert any(item["outcome"] == "gold_not_retrieved" for item in outcome.quality.outcomes)
    assert sum(item.probe_id.startswith("quality-rerank-") for item in outcome.results) == 12

    with pytest.raises(ValueError, match="budget is exhausted"):
        executor.call(
            outcome.results[-1].probe_id,
            31,
            outcome.results[-1].request,
            kind="rerank",
            expected_count=6,
        )
    assert len(executor.results) == 31


def test_upper_batch_rejection_stops_ladder_but_preserves_stable_later_slots():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 8 and texts[0].startswith("contract passage"):
            return _error_response(413)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is True
    assert outcome.contract.largest_successful_batch == 4
    slots = [item.budget_slot for item in outcome.results]
    assert 5 not in slots and 6 not in slots
    assert slots[:7] == [1, 2, 3, 4, 7, 8, 9]
    assert [item.sequence for item in outcome.results] == list(range(1, len(outcome.results) + 1))
    assert len(outcome.quality.outcomes) == 12


def test_required_batch_four_rejection_blocks_all_later_phases():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 4 and texts[0].startswith("contract passage"):
            return _error_response(413)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert outcome.contract is None
    assert [item.budget_slot for item in outcome.results] == [1, 2, 3]
    assert outcome.results[-1].outcome == "failed"


def test_successful_10241_none_stops_before_end_or_capacity_calls():
    def override(request):
        if request.body.get("truncate") == "NONE" and len(request.body.get("input", [])) == 1:
            text = request.body["input"][0]
            if text == " ".join(["token"] * 10238):
                return _embed_response(1, total=10241)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == list(range(1, 9))
    assert outcome.results[-1].error["kind"] == "contract_contradiction"


def test_rerank_30_failure_stops_before_31_or_quality():
    def override(request):
        if len(request.body.get("passages", [])) == 30:
            return _error_response(503)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == list(range(1, 11))
    assert outcome.contract is None


def test_hosted_delta_mismatch_stops_before_next_batch():
    def override(request):
        texts = request.body.get("input", [])
        if len(texts) == 2 and texts[0].startswith("contract passage"):
            return _embed_response(2, total=999)
        return None

    sender = OverrideSender(override)
    executor = _offline_executor(sender)
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == [1, 2]
    assert "hosted token usage" in outcome.error
    with pytest.raises(RuntimeError, match="stopped"):
        executor.call("embed-batch-04", 3, _embed_request(4), kind="embed", expected_count=4)
    assert len(sender.requests) == 2
    assert len(executor.results) == 2


class CharExpensiveTokenizer:
    """Whitespace tokenizer whose default repeat unit costs ~9 chars/token, like the hosted model."""

    def raw_count(self, text):
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        return len(text.split())

    def templated_count(self, text, *, input_type):
        if input_type not in {"query", "passage"}:
            raise ValueError("input_type must be query or passage")
        return self.raw_count(text) + 2

    def repeat_unit(self):
        return "document"

    def metadata(self):
        return {"kind": "char_expensive_stub", "template_overhead": 2, "repeat_unit": "document"}


def test_boundary_text_keeps_default_unit_when_it_fits_hosted_char_cap():
    tokenizer = FixtureEmbedTokenizer()
    default = build_boundary_text(
        tokenizer, target_hosted_tokens=10240, input_type="passage", hosted_delta=1
    )
    assert len(default) <= HOSTED_INPUT_CHAR_LIMIT
    text = _boundary_text(
        tokenizer, target_hosted_tokens=10240, input_type="passage", hosted_delta=1
    )
    assert text == default == " ".join(["token"] * 10237)


def test_boundary_text_falls_back_to_char_efficient_unit_over_hosted_char_cap():
    tokenizer = CharExpensiveTokenizer()
    default = build_boundary_text(
        tokenizer, target_hosted_tokens=10240, input_type="passage", hosted_delta=1
    )
    assert len(default) > HOSTED_INPUT_CHAR_LIMIT
    text = _boundary_text(
        tokenizer, target_hosted_tokens=10240, input_type="passage", hosted_delta=1
    )
    assert len(text) <= HOSTED_INPUT_CHAR_LIMIT
    assert tokenizer.templated_count(text, input_type="passage") + 1 == 10240
    assert text == " ".join(["a"] * 10237)


def test_char_efficient_boundary_keeps_full_procedure_under_char_cap():
    def override(request):
        body = request.body
        texts = body.get("input", [])
        if len(texts) == 1 and len(texts[0]) > 1000:
            if body["truncate"] == "END":
                return _embed_response(1, total=10240)
            if len(texts[0]) == 2 * 10237 - 1:
                return _embed_response(1, total=10240)
            return _error_response(400)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(
        executor, CharExpensiveTokenizer(), *_dataset(), expected_dimension=None
    )

    assert outcome.complete is True
    assert [item.budget_slot for item in outcome.results] == list(range(1, 32))
    boundaries = [item for item in outcome.results if item.budget_slot in {7, 8, 9}]
    assert all(len(item.request.body["input"][0]) <= HOSTED_INPUT_CHAR_LIMIT for item in boundaries)
    assert outcome.results[7].outcome == "anticipated_rejection"
    assert outcome.results[7].budget_slot == 8


def test_remaining_procedure_runs_slots_10_through_31_with_known_delta():
    executor = _offline_executor(ProbeFixtureSender(FIXTURES))
    outcome = run_remaining_procedure(
        executor,
        FixtureEmbedTokenizer(),
        *_dataset(),
        expected_dimension=None,
        known_hosted_delta=1,
    )

    assert outcome.complete is True
    assert [item.budget_slot for item in outcome.results] == list(range(10, 32))
    assert [item.sequence for item in outcome.results] == list(range(1, 23))
    assert outcome.contract.hosted_delta == 1
    assert outcome.contract.rerank_30_passed is True
    assert outcome.results[0].probe_id == "rerank-capacity-30"
    assert outcome.results[0].outcome == "passed"
    assert len(outcome.quality.outcomes) == 12
    assert set(outcome.quality.language_summaries) == {"en", "hi", "mr"}


def test_remaining_procedure_stops_on_hosted_delta_inconsistency():
    def override(request):
        if len(request.body.get("input", [])) == 4:
            return _embed_response(4, total=999)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_remaining_procedure(
        executor,
        FixtureEmbedTokenizer(),
        *_dataset(),
        expected_dimension=None,
        known_hosted_delta=1,
    )

    assert outcome.complete is False
    assert [item.budget_slot for item in outcome.results] == [10, 11, 12]
    assert "hosted token usage" in outcome.error
    with pytest.raises(RuntimeError, match="stopped"):
        executor.call("quality-passages-02", 13, _embed_request(4), kind="embed", expected_count=4)


def test_remaining_procedure_requires_fresh_executor_and_valid_delta():
    executor = _offline_executor(ProbeFixtureSender(FIXTURES))
    with pytest.raises(ValueError, match="known_hosted_delta"):
        run_remaining_procedure(
            executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None, known_hosted_delta=-1
        )
    executor.call("rerank-capacity-30", 10, _rerank_request(30), kind="rerank", expected_count=30)
    with pytest.raises(ValueError, match="fresh executor"):
        run_remaining_procedure(
            executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None, known_hosted_delta=1
        )


def test_rerank_31_rejection_preserves_slot_11_and_quality_continues():
    def override(request):
        if len(request.body.get("passages", [])) == 31:
            return _error_response(422)
        return None

    executor = _offline_executor(OverrideSender(override))
    outcome = run_procedure(executor, FixtureEmbedTokenizer(), *_dataset(), expected_dimension=None)

    assert outcome.complete is True
    assert outcome.contract.rerank_30_passed is True
    slots = [item.budget_slot for item in outcome.results]
    assert slots[9:12] == [10, 11, 12]
    assert outcome.results[10].outcome == "anticipated_rejection"
    assert outcome.results[10].budget_slot == 11
    assert outcome.results[10].sequence == 11
    assert len(outcome.quality.outcomes) == 12
