import hashlib
import json
from pathlib import Path

import pytest

from apps.api import probe_model_capabilities as cli
from apps.api.nim_gateway.capabilities import (
    LIVE_REASON,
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
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries

SECRET = "fixture-evidence-secret"


def _probe(**changes):
    value = {
        "schema_version": 1,
        "task": "P0-T05",
        "reason": LIVE_REASON,
        "probe_id": "embed-batch-01",
        "budget_slot": 1,
        "sequence": 1,
        "outcome": "failed",
        "started_at": "2026-12-11T00:00:00.000Z",
        "latency_ms": 1.25,
        "request": {
            "model": "nvidia/nemotron-3.5-embed-8b",
            "method": "POST",
            "url": "https://integrate.api.nvidia.com/v1/embeddings",
            "body": {"input": ["synthetic"]},
        },
        "status_code": 401,
        "response_headers": {"content-type": "application/json"},
        "response_body": {"nested": [{"message": f"Bearer {SECRET}"}]},
        "validation": {},
        "error": {"kind": "http_status", "message": SECRET},
        "stop_after": True,
        "retry_count": 0,
        "fallback_executed": False,
    }
    value.update(changes)
    return value


def _outcome(query_id="en-q01"):
    return {
        "query_id": query_id,
        "language": "en",
        "text": "synthetic question",
        "gold_passage_id": "en-p01",
        "dense_gold_rank": 1,
        "dense_full_gold_rank": 1,
        "dense_top_six": [{"rank": 1, "passage_id": "en-p01", "score": 1.0}],
        "gold_candidate_present": True,
        "reranked": [
            {"rank": 1, "passage_id": "en-p01", "original_candidate_index": 0, "logit": 2.0}
        ],
        "rerank_gold_rank": 1,
        "outcome": "correct",
    }


def _tokenizer_metadata():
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


def test_probe_writer_redacts_recursively_and_preserves_exact_lf_bytes(tmp_path):
    path = write_probe_result(_probe(), tmp_path, secrets=(SECRET,))

    assert path.name == "01-embed-batch-01.json"
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert SECRET.encode() not in raw
    value = json.loads(raw)
    assert value["response_body"]["nested"][0]["message"] == "Bearer [REDACTED]"
    assert value["error"]["message"] == "[REDACTED]"
    assert "synthetic" not in value
    with pytest.raises(FileExistsError):
        write_probe_result(_probe(), tmp_path, secrets=(SECRET,))
    assert path.read_bytes() == raw


def test_probe_writer_requires_stable_identity_and_explicit_replay_label(tmp_path):
    with pytest.raises(ValueError, match="stable probe ID"):
        write_probe_result(_probe(probe_id="embed-batch-02"), tmp_path)
    replay = write_probe_result(_probe(synthetic=True), tmp_path / "replay")
    assert json.loads(replay.read_text(encoding="utf-8"))["synthetic"] is True
    with pytest.raises(ValueError, match="synthetic"):
        write_probe_result(_probe(synthetic="yes"), tmp_path / "bad")
    with pytest.raises(ValueError, match="synthetic"):
        write_probe_result(_probe(synthetic=False), tmp_path / "false")


def test_jsonl_writer_validates_records_and_never_overwrites(tmp_path):
    path = tmp_path / "samples.jsonl"
    write_jsonl([_outcome(), _outcome("en-q02")], path, secrets=(SECRET,))
    lines = path.read_bytes().splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["query_id"] for line in lines] == ["en-q01", "en-q02"]
    assert path.read_bytes().endswith(b"\n") and b"\r" not in path.read_bytes()
    with pytest.raises(FileExistsError):
        write_jsonl([_outcome()], path)
    with pytest.raises(ValueError, match="unique"):
        write_jsonl([_outcome(), _outcome()], tmp_path / "duplicate.jsonl")
    with pytest.raises(ValueError, match="schema"):
        write_jsonl([{"query_id": "en-q01"}], tmp_path / "bad.jsonl")


def test_tokenizer_writer_requires_pinned_assets_versions_and_boundaries(tmp_path):
    path = write_tokenizer_metadata(_tokenizer_metadata(), tmp_path / "tokenizer.json")
    assert json.loads(path.read_text(encoding="utf-8"))["revision"] == PINNED_TOKENIZER_REVISION

    wrong = _tokenizer_metadata()
    wrong["trust_remote_code"] = True
    with pytest.raises(ValueError, match="remote code"):
        write_tokenizer_metadata(wrong, tmp_path / "remote.json")
    wrong = _tokenizer_metadata()
    wrong["dependencies"]["transformers"] = "0.0.0"
    with pytest.raises(ValueError, match="dependency"):
        write_tokenizer_metadata(wrong, tmp_path / "version.json")
    wrong = _tokenizer_metadata()
    wrong["boundary_preflight_hosted_delta_zero"].reverse()
    with pytest.raises(ValueError, match="boundary"):
        write_tokenizer_metadata(wrong, tmp_path / "boundary.json")


def _runtime(**changes):
    value = {
        "generated_at": "2026-12-11T00:00:00.000Z",
        "git_sha": "a" * 40,
        "git_dirty": False,
        "python": "3.12.0",
        "platform": "test-platform",
        "dependencies": {"httpx": "0.28.5"},
        "hosted_delta": 1,
        "procedure_error": None,
    }
    value.update(changes)
    return value


def _complete_report_inputs(tmp_path):
    fixture_root = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"
    executor = ProbeExecutor(ProbeFixtureSender(fixture_root), live=False)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(fixture_root / "corpus.jsonl"),
        load_queries(fixture_root / "queries.jsonl"),
        expected_dimension=None,
    )
    assert outcome.complete and outcome.quality
    artifacts = []
    paths = {}
    for result in outcome.results:
        artifact = result.to_dict()
        body = artifact["request"]["body"]
        if artifact["outcome"] == "passed" and "input" in body:
            for item in artifact["response_body"]["data"]:
                item["embedding"] = (item["embedding"] + [0.0] * 4096)[:4096]
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"])
            )
            artifact["validation"] = measurement_validation_data(measurement)
        artifacts.append(artifact)
        paths[artifact["probe_id"]] = write_probe_result(
            artifact, tmp_path / "embed_rerank_responses"
        )

    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = tmp_path / directory / f"{role}.json"
            historical.parent.mkdir(parents=True, exist_ok=True)
            historical.write_bytes(f'{{"historical":"{directory}/{role}"}}\n'.encode())
    paths["tokenizer_preflight"] = write_tokenizer_metadata(
        _tokenizer_metadata(), tmp_path / "tokenizer_preflight.json"
    )
    manifest = json.loads((fixture_root / "manifest.json").read_text(encoding="utf-8"))
    return artifacts, paths, manifest, outcome.quality


def test_complete_reports_include_sources_history_range_metrics_and_exact_hashes(tmp_path):
    artifacts, paths, manifest, quality = _complete_report_inputs(tmp_path)
    limits = write_model_limits_report(
        artifacts,
        paths,
        _tokenizer_metadata(),
        tmp_path / "model_limits.md",
        runtime=_runtime(),
        secrets=(SECRET,),
    )
    text = limits.read_text(encoding="utf-8")
    assert "Status: **complete**" in text
    assert "Observed rerank logit range: **-0.5 through 31.0**" in text
    assert "largest observed successful batch is **32**" in text
    assert "10,240" in text and "32,768" in text and "4096" in text
    assert "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference" in text
    assert "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference" in text
    assert "https://github.com/pgvector/pgvector#hnsw" in text
    assert "https://github.com/pgvector/pgvector#ivfflat" in text
    assert "2,000" in text and "4,000" in text and "1,200" in text
    assert "P0-T08" in text and "not an exact hard maximum" in text
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            historical = tmp_path / directory / f"{role}.json"
            assert f"({directory}/{role}.json)" in text
            assert hashlib.sha256(historical.read_bytes()).hexdigest() in text
    assert hashlib.sha256(paths["tokenizer_preflight"].read_bytes()).hexdigest() in text

    sample_path = write_jsonl(
        quality.outcomes, tmp_path / "multilingual_samples.jsonl", secrets=(SECRET,)
    )
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    quality_paths["multilingual_samples"] = sample_path
    report = write_multilingual_report(
        quality.outcomes,
        quality.language_summaries,
        manifest,
        quality_paths,
        tmp_path / "multilingual_probe.md",
        runtime=_runtime(),
        secrets=(SECRET,),
    )
    quality_text = report.read_text(encoding="utf-8")
    assert "Status: **complete**" in quality_text
    assert quality_text.count("| en-q") == 4
    assert quality_text.count("| hi-q") == 4
    assert quality_text.count("| mr-q") == 4
    assert "conditional rerank" in quality_text
    assert "No single cross-language quality score" in quality_text
    assert "not statistically significant" in quality_text
    assert "manual Hindi/Marathi translation review remains required" in quality_text
    assert manifest["corpus_sha256"] in quality_text
    assert manifest["queries_sha256"] in quality_text
    assert hashlib.sha256(sample_path.read_bytes()).hexdigest() in quality_text


def test_incomplete_reports_keep_absence_and_tampering_fails_closed(tmp_path):
    artifacts, paths, manifest, _quality = _complete_report_inputs(tmp_path)
    partial_dir = tmp_path / "partial"
    partial_dir.mkdir()
    partial_paths = {}
    for artifact in artifacts[:3]:
        partial_paths[artifact["probe_id"]] = write_probe_result(
            artifact, partial_dir / "embed_rerank_responses"
        )
    partial_paths["tokenizer_preflight"] = write_tokenizer_metadata(
        _tokenizer_metadata(), partial_dir / "tokenizer_preflight.json"
    )
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            target = partial_dir / directory / f"{role}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'{"historical":true}\n')
    report = write_model_limits_report(
        artifacts[:3],
        partial_paths,
        _tokenizer_metadata(),
        partial_dir / "model_limits.md",
        runtime=_runtime(hosted_delta=None, procedure_error="required probe failed"),
        secrets=(SECRET,),
    )
    text = report.read_text(encoding="utf-8")
    assert "Status: **incomplete**" in text
    assert "required probe failed" in text
    assert "Observed rerank logit range: **unavailable**" in text

    quality_paths = {key: value for key, value in partial_paths.items() if key != "tokenizer_preflight"}
    partial_quality = write_multilingual_report(
        [], {}, manifest, quality_paths, partial_dir / "multilingual_probe.md", runtime=_runtime()
    )
    assert "Status: **incomplete**" in partial_quality.read_text(encoding="utf-8")
    assert "Per-language metrics unavailable" in partial_quality.read_text(encoding="utf-8")

    tampered_path = paths["embed-batch-01"]
    tampered_path.write_bytes(tampered_path.read_bytes().replace(b'"sequence": 1', b'"sequence": 9'))
    with pytest.raises(ValueError, match="persisted artifact"):
        write_model_limits_report(
            artifacts,
            paths,
            _tokenizer_metadata(),
            tmp_path / "tampered.md",
            runtime=_runtime(),
            secrets=(SECRET,),
        )
    assert not (tmp_path / "tampered.md").exists()


def _write_live_settings(root: Path, *, fixtures_only=False):
    root.mkdir(parents=True, exist_ok=True)
    path = root / "p0-t05-live.yaml"
    path.write_text(
        "environment: test\n"
        f"fixtures_only: {str(fixtures_only).lower()}\n"
        "development_user_id: p0-t05-test\n"
        "log_level: INFO\n",
        encoding="utf-8",
    )
    return path


def _authorize_test_environment(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-only-not-a-hosted-credential")
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)


def test_cli_defaults_to_complete_synthetic_replay_without_live_environment(
    tmp_path, monkeypatch, capsys
):
    replay_root = tmp_path / "storage"
    output = replay_root / "p0-t05-replay"
    monkeypatch.setattr(cli, "REPLAY_ROOT", replay_root)
    monkeypatch.setenv("NVIDIA_API_KEY", "must-not-be-used-offline")
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)

    assert cli.main(["--output", str(output)]) == 0
    captured = capsys.readouterr()
    assert cli.REPLAY_SUCCESS in captured.out
    assert "31" in captured.out
    artifacts = sorted((output / "responses").glob("*.json"))
    assert len(artifacts) == 31
    assert all(json.loads(path.read_text(encoding="utf-8"))["synthetic"] is True for path in artifacts)
    assert not (tmp_path / "proof").exists()

    assert cli.main(["--output", str(output)]) == 2
    assert len(list((output / "responses").glob("*.json"))) == 31


def test_live_settings_require_storage_path_key_optin_reason_and_nonfixtures(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(cli, "LIVE_SETTINGS_ROOT", tmp_path / "storage")
    settings_path = _write_live_settings(tmp_path / "storage")
    _authorize_test_environment(monkeypatch)
    assert cli._load_live_settings(settings_path).fixtures_only is False

    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", "wrong reason")
    with pytest.raises(cli.HostedCallError, match="CITERAG_LIVE_CALL_REASON"):
        cli._load_live_settings(settings_path)
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", cli.LIVE_REASON)
    monkeypatch.delenv("NVIDIA_API_KEY")
    with pytest.raises(cli.HostedCallError):
        cli._load_live_settings(settings_path)

    _authorize_test_environment(monkeypatch)
    fixture_settings = _write_live_settings(tmp_path / "storage", fixtures_only=True)
    with pytest.raises(cli.HostedCallError):
        cli._load_live_settings(fixture_settings)
    with pytest.raises(cli.HostedCallError, match="storage"):
        cli._load_live_settings(tmp_path / "outside.yaml")


def test_live_requires_successful_current_offline_logs_before_sender(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LIVE_SETTINGS_ROOT", tmp_path / "storage")
    monkeypatch.setattr(cli, "OFFLINE_LOG", tmp_path / "offline.log")
    monkeypatch.setattr(cli, "REPLAY_LOG", tmp_path / "replay.log")
    settings_path = _write_live_settings(tmp_path / "storage")
    _authorize_test_environment(monkeypatch)

    class ForbiddenSender:
        def __init__(self, *args, **kwargs):
            raise AssertionError("transport constructed before offline gates")

    monkeypatch.setattr(cli, "HttpxSender", ForbiddenSender)
    with pytest.raises(ValueError, match="offline"):
        cli._live(settings_path)

    (tmp_path / "offline.log").write_text(cli.OFFLINE_SUCCESS + "\n", encoding="utf-8")
    (tmp_path / "replay.log").write_text(cli.REPLAY_SUCCESS + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest SHA-256"):
        cli._read_successful_logs()
    manifest_hash = hashlib.sha256((cli.FIXTURES / "manifest.json").read_bytes()).hexdigest()
    (tmp_path / "replay.log").write_text(
        cli.REPLAY_SUCCESS + f"\nFixture manifest SHA-256: {manifest_hash}\n", encoding="utf-8"
    )
    cli._read_successful_logs()


def test_live_output_guard_and_main_error_redaction(tmp_path, monkeypatch, capsys):
    proof = tmp_path / "proof"
    proof.mkdir()
    (proof / "model_limits.md").write_text("existing\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        cli._prepare_live_output(proof)
    assert not (proof / "embed_rerank_responses").exists()

    secret = "test-error-secret"
    monkeypatch.setenv("NVIDIA_API_KEY", secret)

    def fail_replay(output):
        raise ValueError(f"unsafe {secret}")

    monkeypatch.setattr(cli, "_replay", fail_replay)
    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert "[REDACTED]" in captured.err


def test_cli_parser_defaults_proof_to_proof_p0_and_accepts_run_root():
    default_args = cli._parser().parse_args([])
    assert default_args.live is False and default_args.proof == cli.LIVE_PROOF
    args = cli._parser().parse_args(["--live", "--proof", "proof/P0/t05_run2"])
    assert args.live is True and args.proof == Path("proof/P0/t05_run2")


def test_live_proof_root_must_be_beneath_proof_p0(tmp_path, monkeypatch):
    proof_root = tmp_path / "proof" / "P0"
    monkeypatch.setattr(cli, "LIVE_PROOF", proof_root)
    resolved = cli._resolve_live_proof(proof_root / "t05_run2")
    assert resolved == (proof_root / "t05_run2").resolve()
    assert cli._resolve_live_proof(proof_root) == proof_root.resolve()
    with pytest.raises(ValueError, match="beneath proof/P0"):
        cli._resolve_live_proof(tmp_path / "storage")
    with pytest.raises(ValueError, match="beneath proof/P0"):
        cli._resolve_live_proof(tmp_path / "proof" / "P1")


def test_stage_proof_prerequisites_copies_history_and_logs_byte_for_byte(tmp_path, monkeypatch):
    live_proof = tmp_path / "proof" / "P0"
    for relative in cli._PROOF_PREREQUISITES:
        source = live_proof / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(relative.encode("utf-8") + b"\n")
    monkeypatch.setattr(cli, "LIVE_PROOF", live_proof)

    target = live_proof / "t05_run2"
    target.mkdir()
    cli._stage_proof_prerequisites(target)

    for relative in cli._PROOF_PREREQUISITES:
        assert (target / relative).read_bytes() == (live_proof / relative).read_bytes()


def test_cli_from_slot_plan_validation():
    args = cli._parser().parse_args(["--live", "--from-slot", "10", "--known-hosted-delta", "1"])
    assert args.from_slot == 10 and args.known_hosted_delta == 1
    cli._validate_live_plan(args.from_slot, args.known_hosted_delta)
    default = cli._parser().parse_args([])
    assert default.from_slot == 1 and default.known_hosted_delta is None
    cli._validate_live_plan(default.from_slot, default.known_hosted_delta)

    with pytest.raises(ValueError, match="--from-slot"):
        cli._validate_live_plan(7, None)
    with pytest.raises(ValueError, match="--known-hosted-delta"):
        cli._validate_live_plan(10, None)
    with pytest.raises(ValueError, match="--known-hosted-delta"):
        cli._validate_live_plan(10, -1)
    with pytest.raises(ValueError, match="only valid"):
        cli._validate_live_plan(1, 1)
