import ast
import hashlib
import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REVISION,
    FixtureEmbedTokenizer,
    measure_embed_response,
    measurement_validation_data,
)
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_model_limits_report,
    write_multilingual_report,
    write_probe_result,
    write_tokenizer_metadata,
)
from apps.api.probe_model_capabilities import (
    ProbeExecutor,
    ProbeFixtureSender,
    run_procedure,
    run_remaining_procedure,
)
from packages.eval.p0_multilingual import load_corpus, load_queries

FIXTURES = Path(__file__).parent / "fixtures/nim/embed_rerank"
VERIFIER_PATH = Path(__file__).parents[1] / "proof/P0/verify_p0_t05.py"
SPEC = importlib.util.spec_from_file_location("verify_p0_t05", VERIFIER_PATH)
assert SPEC and SPEC.loader
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)
SECRET = "verifier-test-secret"


def _metadata():
    return {
        "repo_id": "nvidia/Nemotron-3.5-Embed-8B-BF16",
        "revision": PINNED_TOKENIZER_REVISION,
        "local_files_only": True,
        "trust_remote_code": False,
        "add_special_tokens": False,
        "conversation": {
            "system_content": "query: or passage:",
            "user_content": [{"type": "text", "text": "input text"}],
        },
        "asset_sha256": {
            name: hashlib.sha256(name.encode()).hexdigest()
            for name in (
                "tokenizer.json",
                "tokenizer_config.json",
                "chat_template.jinja",
                "processor_config.json",
                "config.json",
                "source.json",
            )
        },
        "dependencies": {
            "transformers": "5.22.1",
            "tokenizers": "0.23.3",
            "huggingface_hub": "2.3.0",
        },
        "repeat_unit": "token",
        "repeat_unit_raw_count": 1,
        "template_counts": {
            "query": {"empty": 2, "one_unit": 3},
            "passage": {"empty": 2, "one_unit": 3},
        },
        "boundary_preflight_hosted_delta_zero": [
            {"target_local": 10240, "raw_count": 10238, "templated_count": 10240, "sha256": "a" * 64},
            {"target_local": 10241, "raw_count": 10239, "templated_count": 10241, "sha256": "b" * 64},
        ],
    }


class _TokenizerDouble(FixtureEmbedTokenizer):
    def metadata(self):
        return {key: value for key, value in _metadata().items() if key != "boundary_preflight_hosted_delta_zero"}


def _runtime(*, partial=False):
    return {
        "generated_at": "2026-12-11T00:00:00.000Z",
        "git_sha": "a" * 40,
        "git_dirty": False,
        "python": "3.12.0",
        "platform": "test-platform",
        "dependencies": {"httpx": "0.28.5"},
        "hosted_delta": 1,
        "procedure_error": "synthetic partial test" if partial else None,
    }


def _write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _make_proof(root, *, limit=None, require_complete=True, contradict_slot_8=False):
    assert not contradict_slot_8 or limit == 8
    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete and outcome.quality
    selected = outcome.results if limit is None else outcome.results[:limit]
    artifacts = []
    paths = {}
    start = datetime(2026, 12, 11, tzinfo=UTC)
    for result in selected:
        artifact = result.to_dict()
        artifact["started_at"] = (start + timedelta(seconds=1.6 * result.sequence)).isoformat(
            timespec="milliseconds"
        ).replace("+00:00", "Z")
        body = artifact["request"]["body"]
        if contradict_slot_8 and artifact["budget_slot"] == 8:
            artifact.update(
                outcome="failed",
                status_code=200,
                response_body={
                    "model": artifact["request"]["model"],
                    "data": [{"index": 0, "embedding": [1.0] + [0.0] * 4095}],
                    "usage": {"total_tokens": 10241},
                },
                error={
                    "kind": "contract_contradiction",
                    "message": "Synthetic successful over-limit response",
                },
                stop_after=True,
            )
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=1, expected_dimension=4096
            )
            artifact["validation"] = measurement_validation_data(measurement)
        if artifact["outcome"] == "passed" and "input" in body:
            for item in artifact["response_body"]["data"]:
                item["embedding"] = (item["embedding"] + [0.0] * 4096)[:4096]
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"]), expected_dimension=4096
            )
            artifact["validation"] = measurement_validation_data(measurement)
        artifacts.append(artifact)
        paths[artifact["probe_id"]] = write_probe_result(artifact, root / "embed_rerank_responses")

    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = root / directory / f"{role}.json"
            historical.parent.mkdir(parents=True, exist_ok=True)
            historical.write_bytes(f'{{"historical":"{directory}/{role}"}}\n'.encode())
    metadata = _metadata()
    paths["tokenizer_preflight"] = write_tokenizer_metadata(metadata, root / "tokenizer_preflight.json")
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    (root / "t05_offline_check.log").write_text(
        "Offline P0-T05 checks passed; zero hosted calls.\n", encoding="utf-8", newline="\n"
    )
    (root / "t05_fixture_replay.log").write_text(
        f"Fixture manifest SHA-256: {manifest_hash}\n"
        "Offline capability replay passed; 31 probes; zero hosted calls.\n",
        encoding="utf-8",
        newline="\n",
    )
    complete = limit is None
    runtime = _runtime(partial=not complete)
    write_model_limits_report(
        artifacts, paths, metadata, root / "model_limits.md", runtime=runtime
    )
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    outcomes = outcome.quality.outcomes if complete else []
    summaries = outcome.quality.language_summaries if complete else {}
    if complete:
        quality_paths["multilingual_samples"] = write_jsonl(
            outcomes, root / "multilingual_samples.jsonl"
        )
    write_multilingual_report(
        outcomes, summaries, manifest, quality_paths, root / "multilingual_probe.md", runtime=runtime
    )
    return verifier.verify(root, FIXTURES, FixtureEmbedTokenizer(), require_complete=require_complete)


def test_complete_live_shaped_proof_passes_and_recomputes_dynamic_quality(tmp_path):
    result = _make_proof(tmp_path)
    assert result["complete"] is True
    assert result["attempted_calls"] == 31
    assert len(result["outcomes"]) == 12
    assert result["observed_logit_min"] == -0.5
    assert result["observed_logit_max"] == 31.0


def _make_continuation_proof(root):
    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False)
    outcome = run_remaining_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
        known_hosted_delta=1,
    )
    assert outcome.complete and outcome.quality
    artifacts = []
    paths = {}
    start = datetime(2026, 12, 11, tzinfo=UTC)
    for result in outcome.results:
        artifact = result.to_dict()
        artifact["started_at"] = (start + timedelta(seconds=1.6 * result.sequence)).isoformat(
            timespec="milliseconds"
        ).replace("+00:00", "Z")
        body = artifact["request"]["body"]
        if artifact["outcome"] == "passed" and "input" in body:
            for item in artifact["response_body"]["data"]:
                item["embedding"] = (item["embedding"] + [0.0] * 4096)[:4096]
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"]), expected_dimension=4096
            )
            artifact["validation"] = measurement_validation_data(measurement)
        artifacts.append(artifact)
        paths[artifact["probe_id"]] = write_probe_result(artifact, root / "embed_rerank_responses")

    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = root / directory / f"{role}.json"
            historical.parent.mkdir(parents=True, exist_ok=True)
            historical.write_bytes(f'{{"historical":"{directory}/{role}"}}\n'.encode())
    metadata = _metadata()
    paths["tokenizer_preflight"] = write_tokenizer_metadata(metadata, root / "tokenizer_preflight.json")
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    (root / "t05_offline_check.log").write_text(
        "Offline P0-T05 checks passed; zero hosted calls.\n", encoding="utf-8", newline="\n"
    )
    (root / "t05_fixture_replay.log").write_text(
        f"Fixture manifest SHA-256: {manifest_hash}\n"
        "Offline capability replay passed; 31 probes; zero hosted calls.\n",
        encoding="utf-8",
        newline="\n",
    )
    runtime = _runtime(partial=True)
    write_model_limits_report(artifacts, paths, metadata, root / "model_limits.md", runtime=runtime)
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    quality_paths["multilingual_samples"] = write_jsonl(
        outcome.quality.outcomes, root / "multilingual_samples.jsonl"
    )
    write_multilingual_report(
        outcome.quality.outcomes,
        outcome.quality.language_summaries,
        manifest,
        quality_paths,
        root / "multilingual_probe.md",
        runtime=runtime,
    )
    return verifier.verify(
        root, FIXTURES, FixtureEmbedTokenizer(), require_complete=False, known_hosted_delta=1
    )


def test_continuation_proof_root_passes_with_seeded_hosted_delta(tmp_path):
    result = _make_continuation_proof(tmp_path)
    assert result["complete"] is False
    assert result["attempted_calls"] == 22
    assert len(result["outcomes"]) == 12
    assert result["hosted_delta"] == 1


def test_continuation_proof_needs_seed_and_rejects_invalid_seed(tmp_path):
    _make_continuation_proof(tmp_path)
    with pytest.raises(ValueError, match="exactly one input"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer(), require_complete=False)
    with pytest.raises(ValueError, match="nonnegative"):
        verifier.verify(
            tmp_path, FIXTURES, FixtureEmbedTokenizer(), require_complete=False, known_hosted_delta=-1
        )


def test_cli_loads_only_supplied_pinned_tokenizer_and_prints_completion(tmp_path, monkeypatch, capsys):
    _make_proof(tmp_path)
    monkeypatch.setattr(verifier, "load_pinned_embed_tokenizer", lambda path: _TokenizerDouble())
    assert verifier.main(
        ["--proof", str(tmp_path), "--fixtures", str(FIXTURES), "--tokenizer-assets", str(tmp_path)]
    ) == 0
    assert "P0-T05 independent verification passed; 31 attempted calls; complete=true." in capsys.readouterr().out


def test_verifier_has_no_executor_or_report_writer_dependency():
    tree = ast.parse(VERIFIER_PATH.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any(name.startswith("apps.api.probe_model_capabilities") for name in imported)
    assert not any(name.startswith("apps.api.nim_gateway.capability_evidence") for name in imported)


def test_static_request_and_native_dimension_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    path = tmp_path / "embed_rerank_responses/02-embed-batch-02.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    value["request"]["body"]["input"][0] = "request drift"
    _write_json(path, value)
    with pytest.raises(AssertionError, match="request mismatch"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_native_dimension_and_rerank_order_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    embed = tmp_path / "embed_rerank_responses/01-embed-batch-01.json"
    value = json.loads(embed.read_text(encoding="utf-8"))
    value["response_body"]["data"][0]["embedding"].pop()
    _write_json(embed, value)
    with pytest.raises(ValueError, match="dimension"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_rerank_order_and_dense_outcome_tampering_fail(tmp_path):
    _make_proof(tmp_path)
    rerank = tmp_path / "embed_rerank_responses/20-quality-rerank-en-q01.json"
    value = json.loads(rerank.read_text(encoding="utf-8"))
    value["response_body"]["rankings"].reverse()
    _write_json(rerank, value)
    with pytest.raises(ValueError, match="descending"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_multilingual_samples_cannot_replace_recomputed_dense_outcomes(tmp_path):
    _make_proof(tmp_path)
    path = tmp_path / "multilingual_samples.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    records[0]["dense_top_six"].reverse()
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(AssertionError, match="multilingual_samples"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_report_hash_pacing_and_configured_secret_tampering_fail(tmp_path, monkeypatch):
    _make_proof(tmp_path)
    report = tmp_path / "model_limits.md"
    text = report.read_text(encoding="utf-8")
    report.write_text(
        re.sub(r"(?<=\| `)[0-9a-f]{64}(?=` \|)", "0" * 64, text, count=1),
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(AssertionError, match="artifact hash"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_send_pacing_tampering_fails(tmp_path):
    _make_proof(tmp_path)
    first = tmp_path / "embed_rerank_responses/01-embed-batch-01.json"
    second = tmp_path / "embed_rerank_responses/02-embed-batch-02.json"
    value = json.loads(second.read_text(encoding="utf-8"))
    value["started_at"] = json.loads(first.read_text(encoding="utf-8"))["started_at"]
    _write_json(second, value)
    with pytest.raises(AssertionError, match="send pacing"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_configured_secret_is_rejected_even_in_report_comment(tmp_path, monkeypatch):
    _make_proof(tmp_path)
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    with (tmp_path / "multilingual_probe.md").open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"<!-- {SECRET} -->\n")
    with pytest.raises(AssertionError, match="Configured credential"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_overlimit_http_200_is_verified_as_terminal_contradiction_not_anticipated(tmp_path):
    result = _make_proof(
        tmp_path, limit=8, require_complete=False, contradict_slot_8=True
    )
    assert result["complete"] is False and result["attempted_calls"] == 8
    assert result["hosted_delta"] == 1
    artifact = json.loads(
        (tmp_path / "embed_rerank_responses/08-embed-token-10241-none.json").read_text(
            encoding="utf-8"
        )
    )
    assert artifact["status_code"] == 200 and artifact["outcome"] == "failed"
    assert artifact["error"]["kind"] == "contract_contradiction"
    assert artifact["validation"]["dimensions"] == 4096
    with pytest.raises(AssertionError, match="complete evidence required"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_partial_proof_is_explicit_and_never_satisfies_default_closure(tmp_path):
    result = _make_proof(tmp_path, limit=3, require_complete=False)
    assert result["complete"] is False and result["attempted_calls"] == 3
    assert result["outcomes"] == []
    with pytest.raises(AssertionError, match="complete evidence required"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())
