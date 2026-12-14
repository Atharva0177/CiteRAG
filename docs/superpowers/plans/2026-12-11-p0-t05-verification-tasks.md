# P0-T05 Verification and Authorization Tasks

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` inline after
> final-plan approval. Steps use checkbox syntax for tracking.

**Goal:** Independently prove or reject P0-T05 raw artifacts, require fresh offline gates and explicit
live authorization, and close only with verified real proof.

**Architecture:** The verifier follows the P0-T04 pattern: it may use production validators,
tokenizer/calibration functions, and multilingual math, but never probe executors or evidence writers.
Static requests are compared with frozen fixtures; live token-boundary strings and dense-selected rerank
candidates are independently recomputed. Routine tests generate temporary synthetic proof only.

**Tech Stack:** Python standard library, existing strict NIM contracts, pytest, Ruff, Conda `cv`.

## Global Constraints

- Complete Tasks 1–17 first. This fragment becomes Tasks 18–20 of the final plan.
- `PRD.md` is requirements authority. Do not change P0-T04 proof, PRD, production chunking, retrieval,
  migrations, or P0-T06.
- Live sends remain serial, at most 31 attempts, with `MIN_LIVE_START_INTERVAL_SECONDS = 1.6`; zero
  retries, fallbacks, or reruns.
- Live execution requires separate explicit approval after fresh offline/replay logs and fixture/tokenizer
  review. Completing these tasks does not authorize it.
- Never print or persist `NVIDIA_API_KEY`. Keep redirects disabled, `trust_env=False`, allowlisted response
  headers, and configured-secret scans.
- Routine tests use fixture tokenizers and temporary directories. Live CLI loads only pinned local tokenizer
  assets; no verifier test downloads assets or opens sockets.
- Incomplete evidence may be diagnostically checked but can never satisfy closure. D-P0-03, D-P0-04, and
  D-P0-05 remain open for P0-T08.
- No commit, push, PR, or next task is authorized here. Any later authorized commit ends with
  `Co-Authored-By: Claude Code <noreply@anthropic.com>`; any authorized PR description ends with
  `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

---

### Task 18: Build independent live-artifact verification and tamper tests

**Files:**
- Create: `proof/P0/verify_p0_t05.py`
- Create: `tests/test_p0_t05_verifier.py`
- Test: existing fixture, response, tokenizer, multilingual, and evidence modules from Tasks 3–16

**Interfaces:**
- Consumes `measure_embed_response`, `measure_rerank_response`, `measurement_validation_data`,
  `calibrate_hosted_delta`, `load_pinned_embed_tokenizer`, `build_rerank_candidates_request`, and pure
  multilingual functions.
- Produces `verify(proof_root: Path, fixture_root: Path, tokenizer: EmbedTokenizer, *,
  require_complete: bool = True) -> dict[str, Any]`.
- The verifier must not import `apps.api.probe_model_capabilities` or
  `apps.api.nim_gateway.capability_evidence`; tests may use those modules only to construct temporary
  synthetic proof.

- [ ] **Step 1: Write temporary-proof acceptance and dependency-direction tests**

Create `tests/test_p0_t05_verifier.py`. The helper deliberately pads fixture embeddings to 4096 dimensions
only in temporary synthetic live-shaped proof; this tests live dimension enforcement without representing
replay as live evidence.

<!-- VERIFIER_TESTS_START -->
```python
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
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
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
```
<!-- VERIFIER_TESTS_END -->

- [ ] **Step 2: Add dynamic-boundary, tamper, secret, pacing, and partial-proof rejection tests**

Append inside the same test-module region:

<!-- VERIFIER_TESTS_START -->
```python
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
    with pytest.raises(AssertionError, match="multilingual samples"):
        verifier.verify(tmp_path, FIXTURES, FixtureEmbedTokenizer())


def test_report_hash_pacing_and_configured_secret_tampering_fail(tmp_path, monkeypatch):
    _make_proof(tmp_path)
    report = tmp_path / "model_limits.md"
    text = report.read_text(encoding="utf-8")
    report.write_text(re.sub(r"(?<=\| `)[0-9a-f]{64}(?=` \|)", "0" * 64, text, count=1), encoding="utf-8")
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
```
<!-- VERIFIER_TESTS_END -->

- [ ] **Step 3: Run verifier tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_verifier.py
```

Expected: collection fails because `proof/P0/verify_p0_t05.py` does not exist. No socket, tokenizer
download, live proof write, or hosted call occurs.

- [ ] **Step 4: Implement strict loading, request order, measurement, calibration, and pacing**

Create `proof/P0/verify_p0_t05.py` with this first module section:

<!-- VERIFIER_MODULE_START -->
```python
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
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")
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


def _load_and_measure_artifacts(proof_root, fixtures, tokenizer):
    response_dir = proof_root / "embed_rerank_responses"
    paths = sorted(response_dir.glob("*.json"))
    assert 1 <= len(paths) <= 31, "P0-T05 requires one through 31 attempted artifacts"
    artifacts = []
    measurements = {}
    hosted_delta = None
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
```
<!-- VERIFIER_MODULE_END -->

The `0.001` tolerance covers millisecond timestamp serialization only; executor monotonic spacing remains
exactly at least 1.6 seconds. Slots 20–31 are intentionally deferred because their passages depend on real
dense rankings.

- [ ] **Step 5: Implement live dense-candidate, outcome, report, hash, and log verification**

Append:

<!-- VERIFIER_MODULE_START -->
```python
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
        assert not UNREDACTED_BEARER.search(text), f"Unredacted bearer value in {path.name}"
        if key:
            assert key not in text, f"Configured credential in {path.name}"
```
<!-- VERIFIER_MODULE_END -->

- [ ] **Step 6: Implement public verification entrypoint, pinned-tokenizer identity check, and CLI**

Append:

<!-- VERIFIER_MODULE_START -->
```python
def verify(
    proof_root: Path,
    fixture_root: Path,
    tokenizer: EmbedTokenizer,
    *,
    require_complete: bool = True,
) -> dict[str, Any]:
    manifest, fixtures = _load_fixtures(fixture_root)
    artifacts, measurements, hosted_delta = _load_and_measure_artifacts(proof_root, fixtures, tokenizer)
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
            args.proof, args.fixtures, tokenizer, require_complete=not args.allow_incomplete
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
```
<!-- VERIFIER_MODULE_END -->

`--allow-incomplete` prints `complete=false` and is diagnostic only. Default verification and closure require
complete raw artifacts, all 12 outcomes, both complete reports, and no procedure error.

- [ ] **Step 7: Run verifier GREEN, lint, regressions, and socket-safety checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_verifier.py
conda run -n cv python -m ruff check proof/P0/verify_p0_t05.py tests/test_p0_t05_verifier.py
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_verifier.py tests/test_p0_t05_evidence.py tests/test_p0_t05_probe.py \
  tests/test_hosted_smoke_verifier.py
conda run -n cv python scripts/check.py
```

Expected: all tests pass with zero failures; Ruff reports no errors; routine checks end with
`Offline checks passed; no hosted model procedure was invoked.` Temporary synthetic proof remains under
pytest directories, not `proof/P0/`. No real tokenizer load or hosted call occurs.

### Task 19: Capture offline gates and stop at explicit live authorization

**Files:**
- Create after Tasks 1–18: `proof/P0/t05_offline_check.log`
- Create after Tasks 1–18: `proof/P0/t05_fixture_replay.log`
- Review: `tests/fixtures/nim/embed_rerank/{corpus.jsonl,queries.jsonl,manifest.json}`
- Review: `storage/p0-t05-tokenizer-preflight.json` and ignored tokenizer assets
- No live response or report may exist before approval

**Interfaces:**
- Consumes exact `OFFLINE_SUCCESS`, `REPLAY_SUCCESS`, current manifest SHA-256, and pinned tokenizer
  metadata required by Task 17.
- Produces fresh logs and a review checkpoint, not hosted evidence.

- [ ] **Step 1: Run full credential-free offline gate and append marker only after success**

From repository root in Bash, run exactly:

```bash
set -o pipefail; env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/t05_offline_check.log && \
  printf '%s\n' 'Offline P0-T05 checks passed; zero hosted calls.' | \
  tee -a proof/P0/t05_offline_check.log
```

Expected: pipeline exits zero, existing `Offline checks passed; no hosted model procedure was invoked.`
appears, then exact P0-T05 marker is appended. `pipefail` and `&&` prevent a failed suite from acquiring
the marker. Do not edit the log afterward.

- [ ] **Step 2: Run one complete fresh deterministic replay and capture its log**

Confirm `storage/p0-t05-replay` does not exist; if it exists, stop for inspection rather than deleting or
reusing it. Then run:

```bash
test ! -e storage/p0-t05-replay
set -o pipefail; env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -m apps.api.probe_model_capabilities \
  --output storage/p0-t05-replay 2>&1 | tee proof/P0/t05_fixture_replay.log
```

Expected: exactly 31 synthetic replay artifacts, `Fixture manifest SHA-256: <current digest>`, and
`Offline capability replay passed; 31 probes; zero hosted calls.` No sleep, network, credential, or live
proof write occurs. Replay output is not acceptable live proof.

- [ ] **Step 3: Re-run immutable P0-T04 verifiers and prove byte-preservation scope**

Run:

```bash
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --exit-code -- \
  proof/P0/model_responses proof/P0/mistral_model_responses \
  proof/P0/hosted_smoke.md proof/P0/mistral_hosted_smoke.md
git check-attr text whitespace -- \
  proof/P0/model_limits.md proof/P0/multilingual_probe.md \
  proof/P0/multilingual_samples.jsonl proof/P0/tokenizer_preflight.json \
  proof/P0/embed_rerank_responses/01-embed-batch-01.json \
  proof/P0/t05_offline_check.log proof/P0/t05_fixture_replay.log proof/P0/t05_live_verification.log
```

Expected: both historical evidence sets pass; immutable paths have no diff; new P0-T05 proof paths have
`text: unset` from scoped `-text` rules. Existing P0-T04 `.gitattributes` lines remain unchanged.

- [ ] **Step 4: Review frozen multilingual inputs and isolated pinned tokenizer**

Print only hashes and nonsecret synthetic fixture text for review:

```bash
sha256sum \
  tests/fixtures/nim/embed_rerank/corpus.jsonl \
  tests/fixtures/nim/embed_rerank/queries.jsonl \
  tests/fixtures/nim/embed_rerank/manifest.json
conda run -n cv python - <<'PY'
from pathlib import Path
from packages.eval.p0_multilingual import load_corpus, load_queries

root = Path("tests/fixtures/nim/embed_rerank")
passages = load_corpus(root / "corpus.jsonl")
queries = load_queries(root / "queries.jsonl")
assert len(passages) == 18 and len(queries) == 12
for passage in passages:
    print(passage.passage_id, passage.language, passage.text)
for query in queries:
    print(query.query_id, query.language, query.gold_passage_id, query.text)
PY
env -u NVIDIA_API_KEY -u CITERAG_LIVE_CALL_REASON \
  CITERAG_ALLOW_LIVE_NIM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python -I - <<'PY'
import sys

sys.path.insert(0, "E:/RAG")
import json
from pathlib import Path

from apps.api.nim_gateway.capabilities import (
    PINNED_TOKENIZER_REVISION,
    load_pinned_embed_tokenizer,
)

tokenizer = load_pinned_embed_tokenizer(Path("storage/p0-t05-tokenizer"))
current = tokenizer.metadata()
saved = json.loads(Path("storage/p0-t05-tokenizer-preflight.json").read_text(encoding="utf-8"))
expected = {
    **current,
    "boundary_preflight_hosted_delta_zero": saved.get("boundary_preflight_hosted_delta_zero"),
}
assert saved == expected and current["revision"] == PINNED_TOKENIZER_REVISION
boundaries = saved["boundary_preflight_hosted_delta_zero"]
assert [row["templated_count"] for row in boundaries] == [10240, 10241]
print(json.dumps({
    "revision": current["revision"],
    "dependencies": current["dependencies"],
    "asset_sha256": current["asset_sha256"],
    "boundaries": boundaries,
}, indent=2))
PY
```

Review all 18 passages, 12 questions, one-gold labels, near-miss/unqueried distractors, and Hindi/Marathi
translations. Record reviewer outcome in the authorization request. If competent manual translation review
remains unavailable, state that limitation explicitly; do not claim translations were validated. Any
text/hash drift requires renewed fixture tests and review. Any tokenizer identity/count mismatch stops
before live settings or transport.

- [ ] **Step 5: Present exact one-shot live procedure for separate approval**

Before presenting the checkpoint, verify live output paths do not exist and ignored settings has
`fixtures_only: false` without printing any environment value:

```bash
test ! -e proof/P0/embed_rerank_responses
test ! -e proof/P0/model_limits.md
test ! -e proof/P0/multilingual_probe.md
test ! -e proof/P0/multilingual_samples.jsonl
test ! -e proof/P0/tokenizer_preflight.json
test ! -e proof/P0/t05_live_verification.log
conda run -n cv python - <<'PY'
from pathlib import Path
from apps.api.config import load_settings

path = Path("storage/p0-t05-live.yaml")
settings = load_settings(path)
assert path.resolve().is_relative_to(Path("storage").resolve())
assert settings.fixtures_only is False
print("Live settings shape passed; no credential was read from settings or printed.")
PY
```

Present this exact command and budget for separate user approval; do not execute it in this task:

```bash
CITERAG_ALLOW_LIVE_NIM=true \
CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' \
conda run -n cv python -m apps.api.probe_model_capabilities --live --settings storage/p0-t05-live.yaml
```

Approval request must state:

- At most 31 serial hosted attempts; at least 1.6 seconds between send starts (at most 37.5 starts/minute).
- Zero retries/fallbacks/reruns; terminal stop on policy/contract failures; immediate sanitized persistence.
- Slots 1–6 batch ladder, 7–9 token boundaries, 10–11 rerank capacity, 12–19 quality embeddings, and
  20–31 six-candidate reranks.
- Fresh offline/replay log paths, fixture hash/review result, pinned revision, and unresolved
  translation-review limitation if applicable.

Approval of planning or implementation is not approval of this command. If live exits incomplete, stop and
report preserved partial artifacts; another run requires new explicit authorization.

### Task 20: Verify real proof, inspect findings, and apply honest closure

**Files:**
- Create by authorized live run: `proof/P0/embed_rerank_responses/*.json`
- Create by authorized live run: `proof/P0/tokenizer_preflight.json`, `model_limits.md`,
  `multilingual_probe.md`, and `multilingual_samples.jsonl` under `proof/P0/`
- Create by final verification: `proof/P0/t05_live_verification.log`
- Modify after verification: `TASKS.md`
- Modify after verification: `DECISION.md`
- Do not modify P0-T04 evidence, `PRD.md`, or P0-T06

**Interfaces:**
- Consumes real raw artifacts and independent `verify_p0_t05.py` output.
- Produces evidence-linked review state; committed `done` still requires separately authorized proof commit.

- [ ] **Step 1: Run independent default verification against real pinned assets**

After the one authorized live command finishes, do not rerun it. If it produced partial proof, use
`--allow-incomplete` only for diagnosis. For complete closure, run:

```bash
set -o pipefail; env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  conda run -n cv python proof/P0/verify_p0_t05.py \
  --tokenizer-assets storage/p0-t05-tokenizer 2>&1 | tee proof/P0/t05_live_verification.log
```

Expected closure marker:
`P0-T05 independent verification passed; <attempted> attempted calls; complete=true.` Attempted count may
be below 31 only for valid optional upper-ladder skips; an anticipated slot-11 rejection remains attempted.
A partial marker, verifier error, invalid
response, inconsistent usage, wrong dense candidate, report drift, secret, or missing artifact blocks closure.

- [ ] **Step 2: Re-run final offline and immutable regressions without invoking live**

Run:

```bash
conda run -n cv python scripts/check.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --exit-code -- \
  proof/P0/model_responses proof/P0/mistral_model_responses \
  proof/P0/hosted_smoke.md proof/P0/mistral_hosted_smoke.md
git diff --check
conda run -n cv python - <<'PY'
import os
from pathlib import Path

from scripts.check import scan_for_secrets, scan_for_whitespace

paths = [
    Path("proof/P0/t05_live_verification.log"),
    *Path("proof/P0/embed_rerank_responses").glob("*.json"),
]
assert not scan_for_secrets(paths)
assert not scan_for_whitespace(paths)
key = os.environ.get("NVIDIA_API_KEY")
assert not key or all(key not in path.read_text(encoding="utf-8") for path in paths)
print("Final live-log and response secret scans passed.")
PY
```

Expected: all checks pass and P0-T04 bytes remain unchanged. Do not edit generated artifacts to make hashes
pass; stop and preserve the failure evidence instead.

- [ ] **Step 3: Inspect actual measurements and record limitations without resolving decisions**

Read `model_limits.md`, `multilingual_probe.md`, all 12 JSONL outcomes, and failures. Confirm reports
distinguish:

- native measured 4096 dimensions from pgvector `vector` 2,000 and `halfvec` 4,000 index limits;
- 32,768 model-context overview from hosted 10,240-token API hypothesis and observed 10,240/10,241 behavior;
- largest observed successful batch from an exact undocumented maximum;
- rerank 30/31 observed capacity from an undocumented hard maximum;
- observed raw logit minimum/maximum from numeric bounds or probabilities;
- preliminary 12-query dense-only synthetic quality from statistically significant or production hybrid
  evaluation;
- conditional rerank denominators from end-to-end denominators; gold-not-retrieved remains visible;
- tokenizer provenance, hosted delta, runtime, failures, missing observations, and unresolved manual
  translation review.

Do not infer a quality threshold, select Qdrant/pgvector, choose final chunking, or claim
cross-lingual/general-domain quality. D-P0-03/04/05 receive evidence only; P0-T08 retains final choices.

- [ ] **Step 4: Update task tracking to verified review state before commit authorization**

Only after Steps 1–3 pass, update the single P0-T05 row/section in `TASKS.md`:

- Set status to `in_review`, not `done`, while real proof remains uncommitted.
- Check each of the four P0-T05 step boxes only when its corresponding real evidence passed; leave any
  unmet box unchecked and record the blocker.
- Link `model_limits.md`, `multilingual_probe.md`, `multilingual_samples.jsonl`, all three logs, and
  `verify_p0_t05.py`.
- Record actual attempted-call count, zero retries/fallbacks, measured findings, and explicit limitations.
  Do not copy anticipated fixture outcomes into live result fields.
- Leave P0-T06 and all other task rows unchanged.

Run:

```bash
git diff --check
git diff -- TASKS.md
```

Expected: only P0-T05 tracking and evidence links change. No `done` claim appears before an authorized
commit contains required real proof.

- [ ] **Step 5: Append evidence/history while preserving open decision ownership**

In `DECISION.md`, update only D-P0-03, D-P0-04, and D-P0-05 evidence/history material with dated links to
`model_limits.md`, `multilingual_probe.md`, `tokenizer_preflight.json`, and final verification log.
Summarize measured dimensions, boundaries, tokenizer, rerank route/capacity/order/range, and bounded quality
as applicable.

Keep each status exactly `open (**Open — P0 gate**)`. Keep P0-T08 as final selection/configuration owner.
Do not change D-P0-01 or D-P0-02; P0-T07 terms/status verification and P0-T08 model/fallback choices remain
separate. No store, model, fallback, chunk, threshold, or production retrieval decision is resolved here.

Run:

```bash
git diff --check
git diff -- DECISION.md
```

Expected: evidence links/history only; all three statuses and decision ownership remain open.

- [ ] **Step 6: Stop for commit/push authorization and final committed-closure check**

Review `git status --short` and the complete scoped diff. Confirm no `.env`, settings, tokenizer asset,
ignored replay output, credential, or unplanned file is staged. Do not stage, commit, push, or open a PR
in this task.

Request separate authorization naming the exact source/tests/fixtures/proof/plan/TASKS/DECISION paths to
commit and whether to push. After such authorization, rerun `scripts/check.py`, both P0-T04 verifiers, and
default P0-T05 verification immediately before committing. Only after required real proof is included in
the authorized commit may P0-T05 status become `done`; if push/CI is authorized, verify that result before
reporting remote closure. Never mark P0-T05 `done` merely because working-tree evidence passed.

Stop after reporting verified state. Do not start P0-T06, resolve D-P0-03/04/05, perform another hosted run,
or create a PR without separate explicit approval.

## Step 10 Fragment Verification Checklist

- [ ] SC-02: both immutable P0-T04 evidence sets are verified and protected before/after live proof.
- [ ] SC-20–SC-22: pinned tokenizer identity, hosted delta, and 10,240/10,241 counts are recomputed.
- [ ] SC-31–SC-35: frozen multilingual inputs, dynamic dense candidates, all outcomes/metrics, and
  limitations are independently checked.
- [ ] SC-36–SC-39: stop behavior, 31-call ceiling, 1.6-second pacing, headers, exact bytes, and secrets
  are checked.
- [ ] SC-40–SC-43: raw artifacts, reports, three logs, links, exact-byte hashes, and independent verifier
  are covered.
- [ ] SC-44–SC-48: honest partial/complete states, explicit live/commit authorization, invalid-input
  evidence, and open P0-T08 decisions are preserved.
- [ ] Dynamic live token strings and dense-selected rerank bodies are not blindly compared with fixture
  bodies.
- [ ] No implementation, hosted call, commit, push, PR, or next task is performed by writing this planning fragment.
