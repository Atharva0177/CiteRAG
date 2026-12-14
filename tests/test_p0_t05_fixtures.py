import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import (
    PROBE_IDS,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    measure_embed_response,
)
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, load_contracts
from apps.api.nim_gateway.roles import RequestSpec, validate_rerank_response
from apps.api.probe_model_capabilities import FixtureMismatch, ProbeFixtureSender
from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
EXPECTED_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)


def _load_fixtures():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    fixtures = {
        probe_id: json.loads((FIXTURES / entry["file"]).read_text(encoding="utf-8"))
        for probe_id, entry in manifest["fixtures"].items()
    }
    return manifest, fixtures


def _request(raw):
    body = raw["request"]["body"]
    role = "embed" if raw["request"]["model"] == EXPECTED_MODELS["embed"] else "rerank"
    return RequestSpec(role, raw["request"]["model"], raw["request"]["method"], raw["request"]["url"], body)


def _expected_requests(fixtures):
    contracts = load_contracts()
    tokenizer = FixtureEmbedTokenizer()
    expected = {}
    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0
    for size in (1, 2, 4, 8, 16, 32):
        batch = texts[offset : offset + size]
        offset += size
        expected[f"embed-batch-{size:02d}"] = build_embed_batch_request(
            contracts.for_role("embed"), batch, input_type="passage", truncate="NONE"
        )
    for target, suffix in ((10240, "10240-none"), (10241, "10241-none"), (10241, "10241-end")):
        text = build_boundary_text(
            tokenizer, target_hosted_tokens=target, input_type="passage", hosted_delta=1
        )
        expected[f"embed-token-{suffix}"] = build_embed_batch_request(
            contracts.for_role("embed"),
            [text],
            input_type="passage",
            truncate="END" if suffix.endswith("end") else "NONE",
        )
    for count in (30, 31):
        expected[f"rerank-capacity-{count}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            "contract capacity query",
            [f"capacity candidate {index:02d} unique text" for index in range(count)],
            truncate="NONE",
        )

    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    passage_vectors = {}
    offset = 0
    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = corpus[offset : offset + size]
        offset += size
        probe_id = f"quality-passages-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="passage",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            passage_vectors[batch[entry["index"]].passage_id] = entry["embedding"]

    query_vectors = {}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        probe_id = f"quality-queries-{number:02d}"
        expected[probe_id] = build_embed_batch_request(
            contracts.for_role("embed"),
            [item.text for item in batch],
            input_type="query",
            truncate="NONE",
        )
        for entry in fixtures[probe_id]["response"]["body"]["data"]:
            query_vectors[batch[entry["index"]].query_id] = entry["embedding"]

    for query in queries:
        ranking = rank_passages(query_vectors[query.query_id], corpus, passage_vectors)
        candidates = select_dense_candidates(ranking)
        passages = {item.passage_id: item for item in corpus}
        expected[f"quality-rerank-{query.query_id}"] = build_rerank_candidates_request(
            contracts.for_role("rerank"),
            query.text,
            [passages[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
    assert tuple(expected) == EXPECTED_IDS
    return expected


def test_manifest_hashes_counts_and_schemas_are_exact():
    manifest, fixtures = _load_fixtures()
    assert PROBE_IDS == EXPECTED_IDS
    assert manifest["schema_version"] == 1
    assert manifest["synthetic"] is True
    assert manifest["counts"] == {"calls": 31, "passages": 18, "queries": 12}
    assert tuple(manifest["probe_ids"]) == EXPECTED_IDS
    assert tuple(manifest["fixtures"]) == EXPECTED_IDS
    assert manifest["corpus_sha256"] == hashlib.sha256((FIXTURES / "corpus.jsonl").read_bytes()).hexdigest()
    assert manifest["queries_sha256"] == hashlib.sha256((FIXTURES / "queries.jsonl").read_bytes()).hexdigest()
    assert manifest["tokenizer"] == {
        "kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"
    }
    assert {path.name for path in (FIXTURES / "responses").glob("*.json")} == {
        f"{probe_id}.json" for probe_id in EXPECTED_IDS
    }

    for slot, probe_id in enumerate(EXPECTED_IDS, 1):
        entry = manifest["fixtures"][probe_id]
        assert entry["file"] == f"responses/{probe_id}.json"
        raw = (FIXTURES / entry["file"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert b"\r" not in raw and raw.endswith(b"\n")
        fixture = fixtures[probe_id]
        assert set(fixture) == {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
        assert fixture["schema_version"] == 1 and fixture["synthetic"] is True
        assert fixture["probe_id"] == probe_id and fixture["budget_slot"] == slot
        assert set(fixture["request"]) == {"model", "method", "url", "body"}
        assert set(fixture["response"]) == {"status_code", "headers", "body"}


def test_every_fixture_request_matches_independently_rebuilt_gold_free_contract():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)

    for probe_id in EXPECTED_IDS:
        actual = _request(fixtures[probe_id])
        assert actual == expected[probe_id], probe_id


def test_embed_usage_indices_dimensions_and_token_rejection_are_deterministic():
    _, fixtures = _load_fixtures()
    tokenizer = FixtureEmbedTokenizer()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith("embed-"):
            continue
        fixture = fixtures[probe_id]
        request = _request(fixture)
        response = fixture["response"]
        if probe_id == "embed-token-10241-none":
            assert response["status_code"] == 413
            assert response["body"] == {
                "error": {"message": "Synthetic anticipated token-limit rejection", "type": "invalid_request_error"}
            }
            continue
        assert response["status_code"] == 200
        count = len(request.body["input"])
        measurement = measure_embed_response(response["body"], expected_count=count, expected_dimension=None)
        assert measurement.dimensions == 2
        assert measurement.in_input_order is (count == 1)
        input_type = request.body["input_type"]
        if probe_id == "embed-token-10241-end":
            assert tokenizer.templated_count(request.body["input"][0], input_type=input_type) + 1 == 10241
            assert response["body"]["usage"]["total_tokens"] == 10240
        else:
            calibrate_hosted_delta(
                tokenizer,
                request.body["input"],
                input_type=input_type,
                usage=response["body"]["usage"],
                known_delta=None if probe_id == "embed-batch-01" else 1,
            )


def test_rerank_capacity_and_quality_rankings_are_complete_and_ordered():
    _, fixtures = _load_fixtures()
    for probe_id in EXPECTED_IDS:
        if not probe_id.startswith(("rerank-", "quality-rerank-")):
            continue
        request = _request(fixtures[probe_id])
        count = len(request.body["passages"])
        response = fixtures[probe_id]["response"]
        assert response["status_code"] == 200
        validated = validate_rerank_response(response["body"], expected_count=count)
        assert len(validated.data["rankings"]) == count
        assert {entry["index"] for entry in validated.data["rankings"]} == set(range(count))


def test_fixture_sender_replays_all_31_exact_requests():
    _, fixtures = _load_fixtures()
    expected = _expected_requests(fixtures)
    sender = ProbeFixtureSender(FIXTURES)
    responses = []

    for probe_id in EXPECTED_IDS:
        response = sender.send(expected[probe_id])
        raw = fixtures[probe_id]["response"]
        assert response.status_code == raw["status_code"]
        assert response.headers == raw["headers"]
        assert response.body == raw["body"]
        responses.append(response)

    assert len(responses) == 31


def test_fixture_sender_rejects_body_route_model_and_role_drift():
    _, fixtures = _load_fixtures()
    request = _expected_requests(fixtures)["embed-batch-01"]

    changed_body = dict(request.body)
    changed_body["input"] = ["drifted input"]
    with pytest.raises(FixtureMismatch, match="exactly matches"):
        ProbeFixtureSender(FIXTURES).send(replace(request, body=changed_body))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, url="https://example.invalid/embeddings"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, role="rerank"))
    with pytest.raises(FixtureMismatch, match="contract"):
        ProbeFixtureSender(FIXTURES).send(replace(request, model=EXPECTED_MODELS["rerank"]))


def test_fixture_sender_rejects_response_hash_drift_before_send(tmp_path):
    import shutil

    copied = tmp_path / "fixtures"
    shutil.copytree(FIXTURES, copied)
    path = copied / "responses" / "embed-batch-01.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    fixture["response"]["body"]["data"][0]["embedding"][0] = 999.0
    path.write_bytes((json.dumps(fixture, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    with pytest.raises(ValueError, match="sha256"):
        ProbeFixtureSender(copied)
