"""Independently verify P0-T05 raw proof; never construct transport or generate evidence."""

import argparse
import hashlib
import json
import math
import os
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.capabilities import (
    LIVE_REASON,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    EmbedTokenizer,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    load_pinned_embed_tokenizer,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
    summarize_capability_artifacts,
)
from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS
from apps.api.observability import redact
from packages.eval.p0_multilingual import (
    build_query_outcome,
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    summarize_all_languages,
)
from scripts.check import scan_for_secrets, scan_for_whitespace

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim/embed_rerank"
PROOF = ROOT / "proof/P0"
TOKENIZER_ASSETS = ROOT / "storage/p0-t05-tokenizer"
UNREDACTED_AUTH_HEADER = re.compile(
    r"(?i)" + r"Bearer" + r"\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+"
)
MD_FENCE = "`" * 3
PROBE_IDS = (
    "embed-batch-01", "embed-batch-02", "embed-batch-04", "embed-batch-08", "embed-batch-16", "embed-batch-32",
    "embed-token-10240-none", "embed-token-10241-none", "embed-token-10241-end",
    "rerank-capacity-30", "rerank-capacity-31",
    "quality-passages-01", "quality-passages-02", "quality-passages-03", "quality-passages-04",
    "quality-passages-05", "quality-queries-01", "quality-queries-02", "quality-queries-03",
    "quality-rerank-en-q01", "quality-rerank-en-q02", "quality-rerank-en-q03", "quality-rerank-en-q04",
    "quality-rerank-hi-q01", "quality-rerank-hi-q02", "quality-rerank-hi-q03", "quality-rerank-hi-q04",
    "quality-rerank-mr-q01", "quality-rerank-mr-q02", "quality-rerank-mr-q03", "quality-rerank-mr-q04",
)
ARTIFACT_KEYS = {
    "schema_version", "task", "reason", "probe_id", "budget_slot", "sequence", "outcome",
    "started_at", "latency_ms", "request", "status_code", "response_headers", "response_body",
    "validation", "error", "stop_after", "retry_count", "fallback_executed",
}
ANTICIPATED_REJECTION_SLOTS = {4, 5, 6, 8, 11}


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _loads(text):
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_object)


def _read_text(path):
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw, f"Evidence must be LF-only with final LF: {path}"
    assert not path.is_symlink(), f"Evidence must be a regular file: {path}"
    return raw.decode("utf-8")


def _read_json(path):
    return _loads(_read_text(path))


def _read_jsonl(path):
    return [_loads(line) for line in _read_text(path).splitlines()]


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_fixtures(fixture_root):
    manifest = _read_json(fixture_root / "manifest.json")
    assert manifest["schema_version"] == 1 and manifest["synthetic"] is True
    assert manifest["counts"] == {"calls": 31, "passages": 18, "queries": 12}
    assert tuple(manifest["probe_ids"]) == PROBE_IDS == tuple(manifest["fixtures"])
    assert manifest["corpus_sha256"] == _sha256(fixture_root / "corpus.jsonl")
    assert manifest["queries_sha256"] == _sha256(fixture_root / "queries.jsonl")
    fixtures = {}
    for probe_id, entry in manifest["fixtures"].items():
        path = fixture_root / entry["file"]
        assert _sha256(path) == entry["sha256"]
        value = _read_json(path)
        assert value["probe_id"] == probe_id and value["synthetic"] is True
        fixtures[probe_id] = value
    return manifest, fixtures


def _request_dict(request):
    return {"model": request.model, "method": request.method, "url": request.url, "body": request.body}


def _load_and_measure_artifacts(proof_root, fixtures, tokenizer, known_hosted_delta=None):
    if known_hosted_delta is not None and (type(known_hosted_delta) is not int or known_hosted_delta < 0):
        raise ValueError("known_hosted_delta must be a nonnegative integer or None")
    response_dir = proof_root / "embed_rerank_responses"
    paths = sorted(response_dir.glob("*.json"))
    assert 1 <= len(paths) <= 31, "P0-T05 requires one through 31 attempted artifacts"
    artifacts = []
    measurements = {}
    hosted_delta = known_hosted_delta
    previous_started = None
    previous_slot = 0
    for index, path in enumerate(paths, 1):
        artifact = _read_json(path)
        assert set(artifact) == ARTIFACT_KEYS
        assert artifact["schema_version"] == 1 and artifact["task"] == "P0-T05"
        assert artifact["reason"] == LIVE_REASON
        assert artifact["sequence"] == index and artifact["retry_count"] == 0
        assert artifact["fallback_executed"] is False
        slot = artifact["budget_slot"]
        assert type(slot) is int and previous_slot < slot <= 31
        previous_slot = slot
        probe_id = PROBE_IDS[slot - 1]
        assert artifact["probe_id"] == probe_id
        assert path.name == f"{index:02d}-{probe_id}.json"
        assert artifact["outcome"] in {"passed", "anticipated_rejection", "failed"}
        latency = artifact["latency_ms"]
        assert not isinstance(latency, bool) and isinstance(latency, (int, float))
        assert math.isfinite(latency) and latency >= 0
        started = datetime.fromisoformat(artifact["started_at"].replace("Z", "+00:00"))
        offset = started.utcoffset()
        assert artifact["started_at"].endswith("Z") and offset is not None and offset.total_seconds() == 0
        if previous_started is not None:
            elapsed = (started - previous_started).total_seconds()
            assert elapsed >= MIN_LIVE_START_INTERVAL_SECONDS - 0.001, "live send pacing below 1.6 seconds"
        previous_started = started
        request = artifact["request"]
        assert set(request) == {"model", "method", "url", "body"}
        body = request["body"]
        kind = "embed" if "input" in body else "rerank"
        expected_count = len(body["input"]) if kind == "embed" else len(body["passages"])
        if slot not in {7, 8, 9} and slot < 20:
            assert request == fixtures[probe_id]["request"], f"{probe_id} request mismatch"
        elif slot in {7, 8, 9}:
            expected = fixtures[probe_id]["request"]
            assert {key: request[key] for key in ("model", "method", "url")} == {
                key: expected[key] for key in ("model", "method", "url")
            }
            assert len(body["input"]) == 1
            assert {key: value for key, value in body.items() if key != "input"} == {
                key: value for key, value in expected["body"].items() if key != "input"
            }
            assert hosted_delta is not None, "boundary attempted before hosted-delta calibration"
            predicted = tokenizer.templated_count(body["input"][0], input_type="passage") + hosted_delta
            assert predicted == {7: 10240, 8: 10241, 9: 10241}[slot], "boundary token count mismatch"
        headers = artifact["response_headers"]
        assert isinstance(headers, dict) and set(headers) <= ALLOWED_RESPONSE_HEADERS
        assert all(isinstance(key, str) and isinstance(value, str) for key, value in headers.items())
        outcome = artifact["outcome"]
        status = artifact["status_code"]
        successful_status = type(status) is int and 200 <= status < 300
        successful_contradiction = slot == 8 and outcome == "failed" and successful_status
        if outcome == "passed" or successful_contradiction:
            assert successful_status
            if outcome == "passed":
                assert slot != 8, "successful 10,241 NONE must be a contract contradiction"
                assert artifact["error"] is None and artifact["stop_after"] is False
            else:
                assert isinstance(artifact["error"], dict)
                assert artifact["error"].get("kind") == "contract_contradiction"
                assert artifact["stop_after"] is True
            if kind == "embed":
                measurement = measure_embed_response(
                    artifact["response_body"], expected_count=expected_count,
                    expected_dimension=NATIVE_EMBED_DIMENSION,
                )
                assert measurement.observed_model in {None, request["model"]}
                if slot != 9:
                    hosted_delta = calibrate_hosted_delta(
                        tokenizer, body["input"], input_type=body["input_type"],
                        usage=measurement.usage or {}, known_delta=hosted_delta,
                    )
                else:
                    assert (measurement.usage or {}).get("total_tokens") == 10240
            else:
                measurement = measure_rerank_response(
                    artifact["response_body"], expected_count=expected_count
                )
                assert measurement.observed_model in {None, request["model"]}
            assert artifact["validation"] == measurement_validation_data(measurement)
            measurements[slot] = measurement
        else:
            assert artifact["validation"] == {}
            if outcome == "anticipated_rejection":
                assert artifact["error"] is None
                assert slot in ANTICIPATED_REJECTION_SLOTS
                assert status in {400, 413, 422}
                assert artifact["stop_after"] is False
            else:
                assert isinstance(artifact["error"], dict)
                assert artifact["stop_after"] is True
                assert not (
                    slot in ANTICIPATED_REJECTION_SLOTS and status in {400, 413, 422}
                ), "anticipated HTTP rejection was mislabeled as failure"
        if artifact["stop_after"]:
            assert index == len(paths), "terminal result has later hosted attempts"
        artifacts.append(artifact)
    return artifacts, measurements, hosted_delta


def _verify_dynamic_quality(proof_root, fixture_root, artifacts, measurements):
    passages = load_corpus(fixture_root / "corpus.jsonl")
    queries = load_queries(fixture_root / "queries.jsonl")
    by_slot = {item["budget_slot"]: item for item in artifacts}
    embedding_slots = set(range(12, 20))
    if not all(slot in measurements for slot in embedding_slots):
        assert not set(range(20, 32)).intersection(by_slot), "quality rerank lacks complete embeddings"
        return []
    passage_vectors = {}
    offset = 0
    for slot, size in zip(range(12, 17), (4, 4, 4, 4, 2)):
        vectors = measurements[slot].vectors_by_input
        assert len(vectors) == size
        for passage, vector in zip(passages[offset : offset + size], vectors):
            passage_vectors[passage.passage_id] = vector
        offset += size
    query_vectors = {}
    for slot in range(17, 20):
        vectors = measurements[slot].vectors_by_input
        for query, vector in zip(queries[(slot - 17) * 4 : (slot - 16) * 4], vectors):
            query_vectors[query.query_id] = vector
    passage_by_id = {item.passage_id: item for item in passages}
    rerank_contract = load_contracts().for_role("rerank")
    outcomes = []
    for index, query in enumerate(queries):
        slot = 20 + index
        if slot not in by_slot:
            break
        artifact = by_slot[slot]
        ranking = rank_passages(query_vectors[query.query_id], passages, passage_vectors)
        candidates = select_dense_candidates(ranking)
        expected = build_rerank_candidates_request(
            rerank_contract,
            query.text,
            [passage_by_id[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
        assert artifact["request"] == _request_dict(expected), f"{artifact['probe_id']} request mismatch"
        if artifact["outcome"] != "passed":
            assert artifact["outcome"] == "failed" and artifact["stop_after"]
            break
        outcomes.append(
            build_query_outcome(query, ranking, measurements[slot].data["rankings"])
        )
    return outcomes


def _section_json(text, heading):
    section = text.split(heading, 1)[1]
    return _loads(section.split(MD_FENCE + "json\n", 1)[1].split("\n" + MD_FENCE, 1)[0])


def _verify_inventory(report, report_path, expected):
    rows = re.findall(r"\| \[([^]]+)\]\(([^)]+)\) \| `([0-9a-f]{64})` \|", report)
    assert {key for key, _link, _digest in rows} == set(expected), "report inventory mismatch"
    for key, link, digest in rows:
        path = expected[key]
        assert (report_path.parent / link).resolve() == path.resolve()
        assert _sha256(path) == digest, f"artifact hash mismatch: {key}"


def _verify_immutable_history(proof_root, model_report):
    pattern = re.compile(
        r"- P0-T04 `(model_responses|mistral_model_responses)/(embed|rerank)`: "
        r"\[[^]]+\]\(([^)]+)\); SHA-256 `([0-9a-f]{64})`\."
    )
    rows = pattern.findall(model_report)
    assert len(rows) == 4
    assert {(directory, role) for directory, role, _link, _digest in rows} == {
        (directory, role)
        for directory in ("model_responses", "mistral_model_responses")
        for role in ("embed", "rerank")
    }
    for directory, role, link, digest in rows:
        path = proof_root / directory / f"{role}.json"
        assert link == f"{directory}/{role}.json" and _sha256(path) == digest


def _verify_reports(proof_root, fixture_root, manifest, artifacts, outcomes, summary, require_complete):
    model_path = proof_root / "model_limits.md"
    quality_path = proof_root / "multilingual_probe.md"
    model = _read_text(model_path)
    quality = _read_text(quality_path)
    paths = {
        item["probe_id"]: proof_root / "embed_rerank_responses" / f"{item['sequence']:02d}-{item['probe_id']}.json"
        for item in artifacts
    }
    model_paths = {**paths, "tokenizer_preflight": proof_root / "tokenizer_preflight.json"}
    sample_path = proof_root / "multilingual_samples.jsonl"
    quality_paths = dict(paths)
    if sample_path.exists():
        quality_paths["multilingual_samples"] = sample_path
    _verify_inventory(model, model_path, model_paths)
    _verify_inventory(quality, quality_path, quality_paths)
    _verify_immutable_history(proof_root, model)
    for url in (
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b",
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference",
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b",
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference",
        "https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16",
        "https://github.com/pgvector/pgvector#hnsw",
        "https://github.com/pgvector/pgvector#ivfflat",
    ):
        assert url in model
    assert _section_json(model, "### Batch outcomes") == summary["batch_outcomes"]
    assert _section_json(model, "### Token boundaries") == summary["token_boundaries"]
    assert _section_json(model, "### Rerank route, capacity, and ordering") == summary["rerank_capacity"]
    largest = summary["largest_successful_batch"]
    largest = "unavailable" if largest is None else str(largest)
    assert f"The largest observed successful batch is **{largest}**; this is not an exact hard maximum." in model
    if summary["observed_logit_min"] is None:
        observed = "unavailable"
    else:
        observed = f"{summary['observed_logit_min']} through {summary['observed_logit_max']}"
    assert f"Observed rerank logit range: **{observed}**." in model
    assert f"Attempted calls: **{summary['attempted_calls']}**." in model
    assert "2,000 dimensions" in model and "4,000 dimensions" in model
    assert "P0-T08 retains Qdrant-versus-pgvector" in model
    offline = _read_text(proof_root / "t05_offline_check.log")
    replay = _read_text(proof_root / "t05_fixture_replay.log")
    assert "Offline P0-T05 checks passed; zero hosted calls." in offline
    assert "Offline capability replay passed; 31 probes; zero hosted calls." in replay
    manifest_hash = _sha256(fixture_root / "manifest.json")
    assert f"Fixture manifest SHA-256: {manifest_hash}" in replay
    assert f"Corpus SHA-256: `{manifest['corpus_sha256']}`." in quality
    assert f"Queries SHA-256: `{manifest['queries_sha256']}`." in quality
    if len(outcomes) == 12:
        records = _read_jsonl(sample_path)
        assert records == outcomes, "multilingual samples differ from independent recomputation"
        assert _section_json(quality, "## Per-language metrics") == summarize_all_languages(outcomes)
        assert "Status: **complete**" in quality
        for outcome in outcomes:
            row = (
                f"| {outcome['query_id']} | {outcome['dense_full_gold_rank']} | "
                f"{outcome['dense_gold_rank']} | {outcome['gold_candidate_present']} | "
                f"{outcome['rerank_gold_rank']} | {outcome['outcome']} |"
            )
            assert row in quality
    else:
        assert not sample_path.exists()
        assert "Status: **incomplete**" in quality and "Per-language metrics unavailable" in quality
    complete = (
        summary["complete"] and len(outcomes) == 12
        and "Status: **complete**" in model and "Status: **complete**" in quality
        and "Procedure error: `none`." in model
    )
    if require_complete:
        assert complete, "complete evidence required; partial proof cannot close P0-T05"
    return complete


def _verify_security(proof_root, artifacts):
    paths = [
        proof_root / "model_limits.md",
        proof_root / "multilingual_probe.md",
        proof_root / "tokenizer_preflight.json",
        proof_root / "t05_offline_check.log",
        proof_root / "t05_fixture_replay.log",
        Path(__file__),
    ]
    paths.extend(
        proof_root / "embed_rerank_responses" / f"{item['sequence']:02d}-{item['probe_id']}.json"
        for item in artifacts
    )
    samples = proof_root / "multilingual_samples.jsonl"
    if samples.exists():
        paths.append(samples)
    assert not scan_for_secrets(paths), "provider credential or private key in proof"
    assert not scan_for_whitespace(paths), "trailing whitespace in proof"
    key = os.environ.get("NVIDIA_API_KEY")
    for path in paths:
        text = path.read_text(encoding="utf-8") if path == Path(__file__) else _read_text(path)
        assert not UNREDACTED_AUTH_HEADER.search(text), f"Unredacted auth value in {path.name}"
        if key:
            assert key not in text, f"Configured credential in {path.name}"


def verify(
    proof_root: Path,
    fixture_root: Path,
    tokenizer: EmbedTokenizer,
    *,
    require_complete: bool = True,
    known_hosted_delta: int | None = None,
) -> dict[str, Any]:
    manifest, fixtures = _load_fixtures(fixture_root)
    artifacts, measurements, hosted_delta = _load_and_measure_artifacts(
        proof_root, fixtures, tokenizer, known_hosted_delta
    )
    summary = summarize_capability_artifacts(artifacts)
    outcomes = _verify_dynamic_quality(proof_root, fixture_root, artifacts, measurements)
    report_complete = _verify_reports(
        proof_root, fixture_root, manifest, artifacts, outcomes, summary, require_complete
    )
    _verify_security(proof_root, artifacts)
    return {
        **summary,
        "hosted_delta": hosted_delta,
        "outcomes": outcomes,
        "complete": report_complete,
    }


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proof", type=Path, default=PROOF)
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--tokenizer-assets", type=Path, default=TOKENIZER_ASSETS)
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument(
        "--known-hosted-delta",
        type=int,
        default=None,
        help="hosted delta calibrated by an earlier authorized run; seeds calibration for continuation roots",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    secrets = (os.environ["NVIDIA_API_KEY"],) if os.environ.get("NVIDIA_API_KEY") else ()
    try:
        tokenizer = load_pinned_embed_tokenizer(args.tokenizer_assets)
        metadata = _read_json(args.proof / "tokenizer_preflight.json")
        expected = {
            **tokenizer.metadata(),
            "boundary_preflight_hosted_delta_zero": metadata.get("boundary_preflight_hosted_delta_zero"),
        }
        assert metadata == expected, "Tokenizer preflight differs from pinned local assets/runtime"
        result = verify(
            args.proof,
            args.fixtures,
            tokenizer,
            require_complete=not args.allow_incomplete,
            known_hosted_delta=args.known_hosted_delta,
        )
    except (AssertionError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {redact(str(exc), secrets=secrets)}")
        return 2
    label = "independent verification" if result["complete"] else "partial artifact verification"
    print(
        f"P0-T05 {label} passed; {result['attempted_calls']} attempted calls; "
        f"complete={str(result['complete']).lower()}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
