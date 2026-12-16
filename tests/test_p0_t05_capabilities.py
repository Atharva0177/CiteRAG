import copy
import math
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PINNED_TOKENIZER_REVISION,
    EmbeddingMeasurement,
    FixtureEmbedTokenizer,
    build_embed_batch_request,
    build_rerank_candidates_request,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
    summarize_capability_artifacts,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.roles import (
    ResponseValidationError,
    validate_embed_response,
    validate_rerank_response,
)
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries


def _entry(index, dimension=2):
    return {"index": index, "embedding": [float(index), 1.0][:dimension]}


@pytest.mark.parametrize("count", [1, 2, 4, 8, 16, 32])
def test_embed_validator_accepts_expected_count_and_preserves_response_order(count):
    entries = [_entry(index) for index in reversed(range(count))]

    result = validate_embed_response({"data": entries}, expected_count=count)

    assert result.data == {
        "indices": list(reversed(range(count))),
        "dimensions": 2,
    }


def test_embed_default_retains_exact_p0_t04_data_shape():
    result = validate_embed_response({"data": [_entry(0)]})

    assert result.data == {"indices": [0], "dimensions": 2}


@pytest.mark.parametrize(
    ("entries", "match"),
    [
        ([_entry(0)], "exactly 2"),
        ([_entry(0), _entry(0)], "unique"),
        ([_entry(0), _entry(2)], "original input index"),
        ([_entry(0), {"index": True, "embedding": [1.0, 2.0]}], "original input index"),
        ([_entry(0), {"index": 1, "embedding": []}], "must not be empty"),
        ([_entry(0), {"index": 1, "embedding": [1.0]}], "consistent dimension"),
        ([_entry(0), {"index": 1, "embedding": [math.inf, 0.0]}], "finite"),
    ],
)
def test_embed_validator_rejects_count_index_dimension_and_number_defects(entries, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_embed_response({"data": entries}, expected_count=2)


@pytest.mark.parametrize("count", [1, 2, 6, 30, 31])
def test_rerank_validator_accepts_expected_counts_and_original_indices(count):
    rankings = [{"index": index, "logit": float(index + 1)} for index in reversed(range(count))]

    result = validate_rerank_response({"rankings": rankings}, expected_count=count)

    assert result.data["rankings"] == rankings
    assert result.data["tied_index_pairs"] == []


def test_rerank_validator_allows_adjacent_ties_and_records_original_index_pairs():
    result = validate_rerank_response(
        {"rankings": [{"index": 2, "logit": 3.0}, {"index": 0, "logit": 3.0}, {"index": 1, "logit": -1.0}]},
        expected_count=3,
    )

    assert result.data["tied_index_pairs"] == [[2, 0]]


@pytest.mark.parametrize(
    ("rankings", "match"),
    [
        ([{"index": 0, "logit": 1.0}], "exactly 2"),
        ([{"index": 0, "logit": 2.0}, {"index": 0, "logit": 1.0}], "unique"),
        ([{"index": 0, "logit": 2.0}, {"index": 2, "logit": 1.0}], "original input index"),
        ([{"index": 0, "logit": -1.0}, {"index": 1, "logit": 1.0}], "descending"),
        ([{"index": 0, "logit": math.nan}, {"index": 1, "logit": 1.0}], "finite"),
    ],
)
def test_rerank_validator_rejects_count_index_order_and_number_defects(rankings, match):
    with pytest.raises(ResponseValidationError, match=match):
        validate_rerank_response({"rankings": rankings}, expected_count=2)


@pytest.mark.parametrize("count", [0, -1, True, 1.5])
def test_validators_reject_invalid_expected_count_before_reading_entries(count):
    with pytest.raises(ValueError, match="expected_count"):
        validate_embed_response({}, expected_count=count)
    with pytest.raises(ValueError, match="expected_count"):
        validate_rerank_response({}, expected_count=count)


def test_capability_constants_match_approved_procedure():
    assert NATIVE_EMBED_DIMENSION == 4096
    assert HOSTED_INPUT_LIMIT == 10240
    assert MAX_HOSTED_CALLS == 31
    assert MIN_LIVE_START_INTERVAL_SECONDS == 1.6
    assert LIVE_REASON == "P0-T05 embedding/rerank contract and multilingual quality measurement"
    assert PINNED_TOKENIZER_REVISION == "bb53a521a740a113625b1d24794af5aefd2dfea7"


def test_embed_batch_builder_preserves_native_flags_and_strips_text():
    contract = load_contracts().for_role("embed")

    request = build_embed_batch_request(contract, [" first passage ", "second passage"])

    assert request.role == "embed"
    assert request.model == "nvidia/nemotron-3.5-embed-8b"
    assert request.method == "POST"
    assert request.url == "https://integrate.api.nvidia.com/v1/embeddings"
    assert request.body == {
        "input": ["first passage", "second passage"],
        "model": contract.model,
        "input_type": "passage",
        "modality": "text",
        "encoding_format": "float",
        "truncate": "NONE",
    }
    assert "dimensions" not in request.body

    query_end = build_embed_batch_request(contract, ["question"], input_type="query", truncate="END")
    assert query_end.body["input_type"] == "query"
    assert query_end.body["truncate"] == "END"


def test_rerank_candidate_builder_uses_existing_route_and_all_candidates():
    contract = load_contracts().for_role("rerank")
    passages = [f"candidate {index}" for index in range(30)]

    request = build_rerank_candidates_request(contract, " relevant query ", passages)

    assert request.role == "rerank"
    assert request.url == "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    assert request.body == {
        "model": contract.model,
        "query": {"text": "relevant query"},
        "passages": [{"text": text} for text in passages],
        "truncate": "NONE",
    }


class RecordingSender:
    def __init__(self):
        self.requests = []

    def send(self, request):
        self.requests.append(request)


def test_invalid_builders_raise_before_any_transport_send():
    catalog = load_contracts()
    embed = catalog.for_role("embed")
    rerank = catalog.for_role("rerank")
    factories = [
        lambda: build_embed_batch_request(embed, []),
        lambda: build_embed_batch_request(embed, "not-a-batch"),
        lambda: build_embed_batch_request(embed, ["valid", " "]),
        lambda: build_embed_batch_request(embed, ["valid", 7]),
        lambda: build_embed_batch_request(embed, ["valid"], input_type="image"),
        lambda: build_embed_batch_request(embed, ["valid"], truncate="TRUNCATE"),
        lambda: build_rerank_candidates_request(rerank, " ", ["passage"]),
        lambda: build_rerank_candidates_request(rerank, "query", []),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid", None]),
        lambda: build_rerank_candidates_request(rerank, "query", ["valid"], truncate="TRUNCATE"),
        lambda: build_embed_batch_request(rerank, ["valid"]),
        lambda: build_rerank_candidates_request(embed, "query", ["valid"]),
    ]

    for factory in factories:
        sender = RecordingSender()
        with pytest.raises(ValueError):
            sender.send(factory())
        assert sender.requests == []


def test_embed_measurement_reorders_vectors_by_original_index_not_response_position():
    body = {
        "model": "nvidia/nemotron-3.5-embed-8b",
        "data": [
            {"index": 1, "embedding": [1, 0]},
            {"index": 0, "embedding": [0, 1]},
        ],
        "usage": {"total_tokens": 8},
    }

    result = measure_embed_response(body, expected_count=2, expected_dimension=2)

    assert isinstance(result, EmbeddingMeasurement)
    assert result.vectors_by_input == ((0.0, 1.0), (1.0, 0.0))
    assert result.response_indices == (1, 0)
    assert result.in_input_order is False
    assert result.dimensions == 2
    assert result.usage == {"total_tokens": 8}
    assert result.observed_model == body["model"]
    assert measurement_validation_data(result) == {
        "indices": [1, 0],
        "dimensions": 2,
        "in_input_order": False,
        "usage": {"total_tokens": 8},
        "observed_model": body["model"],
    }


def test_embed_measurement_enforces_native_dimension_when_required():
    body = {"data": [{"index": 0, "embedding": [0.0] * NATIVE_EMBED_DIMENSION}]}

    result = measure_embed_response(
        body, expected_count=1, expected_dimension=NATIVE_EMBED_DIMENSION
    )
    assert result.dimensions == 4096

    with pytest.raises(ResponseValidationError, match="expected dimension 4096"):
        measure_embed_response(
            {"data": [{"index": 0, "embedding": [0.0, 1.0]}]},
            expected_count=1,
            expected_dimension=NATIVE_EMBED_DIMENSION,
        )


def test_rerank_measurement_exposes_rankings_ties_and_detached_metadata():
    body = {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "usage": {"total_tokens": 12},
    }

    result = measure_rerank_response(body, expected_count=2)
    validation = measurement_validation_data(result)

    assert validation == {
        "rankings": [{"index": 1, "logit": 2}, {"index": 0, "logit": 2}],
        "tied_index_pairs": [[1, 0]],
        "usage": {"total_tokens": 12},
        "observed_model": body["model"],
    }
    validation["rankings"][0]["logit"] = 99
    validation["usage"]["total_tokens"] = 99
    assert result.data["rankings"][0]["logit"] == 2
    assert result.usage == {"total_tokens": 12}


def test_measurement_serializer_rejects_non_rerank_validated_response():
    from apps.api.nim_gateway.roles import ValidatedResponse

    invalid = ValidatedResponse(None, None, None, {}, {"text": "not a ranking"})
    with pytest.raises(ValueError, match="rerank measurement"):
        measurement_validation_data(invalid)


def _replay_artifacts():
    root = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
    executor = ProbeExecutor(ProbeFixtureSender(root), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(root / "corpus.jsonl"),
        load_queries(root / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete is True
    return [result.to_dict() for result in outcome.results]


def test_capability_summary_recomputes_complete_contract_and_all_rerank_logits():
    summary = summarize_capability_artifacts(_replay_artifacts())

    assert set(summary) == {
        "batch_outcomes",
        "largest_successful_batch",
        "token_boundaries",
        "rerank_capacity",
        "observed_logit_min",
        "observed_logit_max",
        "attempted_calls",
        "complete",
    }
    assert summary["attempted_calls"] == 31
    assert summary["largest_successful_batch"] == 32
    assert summary["observed_logit_min"] == -0.5
    assert summary["observed_logit_max"] == 31.0
    assert summary["rerank_capacity"]["30"]["outcome"] == "passed"
    assert summary["rerank_capacity"]["31"]["outcome"] == "passed"
    assert summary["token_boundaries"]["embed-token-10241-none"]["status_code"] == 413
    assert summary["complete"] is True


def test_capability_summary_preserves_partial_absence_and_rejects_drift():
    artifacts = _replay_artifacts()
    partial = summarize_capability_artifacts(artifacts[:3])

    assert partial["attempted_calls"] == 3
    assert partial["largest_successful_batch"] == 4
    assert partial["observed_logit_min"] is None
    assert partial["observed_logit_max"] is None
    assert partial["token_boundaries"] == {}
    assert partial["complete"] is False

    tampered = copy.deepcopy(artifacts)
    tampered[0]["validation"]["dimensions"] = 999
    with pytest.raises(ValueError, match="validation metadata"):
        summarize_capability_artifacts(tampered)

    reordered = copy.deepcopy(artifacts)
    reordered[0], reordered[1] = reordered[1], reordered[0]
    with pytest.raises(ValueError, match="sequence"):
        summarize_capability_artifacts(reordered)
