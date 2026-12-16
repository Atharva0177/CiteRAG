# P0-T05 CLI and Evidence Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 14–17 of the final plan.
> Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this
> fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Summarize raw capability artifacts, persist sanitized byte-stable evidence, write complete or
explicitly incomplete reports, and expose offline-default replay plus separately authorized live CLI.

**Architecture:** Pure capability summaries recompute measurements from raw artifacts. A separate evidence
module owns no-overwrite UTF-8 LF writers, source-linked reports, and exact-byte SHA-256 inventories.
The CLI replays synthetic fixtures by default; live mode requires prior logs, pinned tokenizer preflight,
explicit settings/environment, fresh proof paths, and the existing hardened HTTPX sender.

**Tech Stack:** Python standard library, existing strict contracts/transport, pytest, Conda `cv`.

## Global Constraints

- Execute only after Tasks 1–13 and final-plan approval; work inline in Conda `cv`.
- `capability_evidence.py` must not import `probe_model_capabilities.py`. The independent verifier remains
  separate and must not import executors or evidence writers.
- Live artifacts retain the exact `ProbeResult.to_dict()` schema. Replay adds only `synthetic: true` and
  writes beneath ignored `storage/`; replay can never target or overwrite `proof/`.
- Every writer recursively redacts configured secrets, rejects unredacted bearer values, uses UTF-8 LF
  bytes with final LF, reloads written bytes, and refuses to overwrite an existing path.
- Reports derive measurements from raw sanitized responses, include explicit incomplete states, and never
  invent missing observations. Tiny fixture dimensions never pass live-report native-dimension checks.
- Live mode is not authorized by this plan fragment. It requires the later exact-procedure checkpoint.
- Live sends retain executor `MIN_LIVE_START_INTERVAL_SECONDS = 1.6`; offline replay performs no sleeping.
- Exact live proof paths are `proof/P0/embed_rerank_responses/*.json`,
  `proof/P0/tokenizer_preflight.json`, `proof/P0/model_limits.md`, `proof/P0/multilingual_probe.md`, and
  `proof/P0/multilingual_samples.jsonl`; verification logs/scripts remain Step 10 ownership.
- No hosted calls, commits, pushes, PRs, production integration, decision resolution, or downstream task.
- Coverage: SC-03, SC-05, SC-08, SC-09, SC-16, SC-23, SC-30, SC-33, SC-34, SC-35,
  SC-39, SC-40, SC-41, SC-42, and SC-43.

---

### Task 14: Recompute capability summaries from raw attempt artifacts

**Files:**
- Modify: `apps/api/nim_gateway/capabilities.py`
- Modify: `tests/test_p0_t05_capabilities.py`

**Interfaces:**
- Produces the locked signature `summarize_capability_artifacts(artifacts) -> dict[str, Any]`.
- Output has exactly `batch_outcomes`, `largest_successful_batch`, `token_boundaries`,
  `rerank_capacity`, `observed_logit_min`, `observed_logit_max`, `attempted_calls`, and `complete`.
- Missing observations are `None` or empty mappings. Completion follows actual required outcomes,
  including valid optional upper-ladder skips and the attempted slot-11 anticipated rejection; it is not
  inferred from artifact count alone.

- [ ] **Step 1: Add failing full-replay, partial, range, and tamper tests**

Append these imports to `tests/test_p0_t05_capabilities.py`, preserving isort:

```python
import copy
from pathlib import Path

from apps.api.nim_gateway.capabilities import FixtureEmbedTokenizer, summarize_capability_artifacts
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries
```

Append:

```python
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
```

- [ ] **Step 2: Run summary tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py::test_capability_summary_recomputes_complete_contract_and_all_rerank_logits \
  tests/test_p0_t05_capabilities.py::test_capability_summary_preserves_partial_absence_and_rejects_drift
```

Expected: collection fails because `summarize_capability_artifacts` does not exist.

- [ ] **Step 3: Implement strict artifact ordering, raw-response remeasurement, and completion rules**

Append to `apps/api/nim_gateway/capabilities.py`; existing `copy`, `Mapping`, and `Sequence` imports are reused:

```python
def _artifact_measurement(artifact: Mapping[str, Any]) -> dict[str, Any] | None:
    outcome = artifact["outcome"]
    status = artifact["status_code"]
    if outcome == "passed":
        if type(status) is not int or not 200 <= status < 300:
            raise ValueError("Passed artifact requires a successful HTTP status")
        body = artifact["request"]["body"]
        if "input" in body:
            measurement = measure_embed_response(
                artifact["response_body"], expected_count=len(body["input"])
            )
        else:
            measurement = measure_rerank_response(
                artifact["response_body"], expected_count=len(body["passages"])
            )
        if measurement.observed_model is not None and measurement.observed_model != artifact["request"]["model"]:
            raise ValueError("Artifact observed model differs from its request model")
        expected = measurement_validation_data(measurement)
        if artifact["validation"] != expected:
            raise ValueError("Artifact validation metadata differs from raw response measurement")
        return expected
    if outcome == "anticipated_rejection":
        if artifact["budget_slot"] not in {4, 5, 6, 8, 11} or status not in {400, 413, 422}:
            raise ValueError("Anticipated rejection appears outside its allowed probe context")
    elif outcome != "failed":
        raise ValueError("Unknown probe outcome")
    return None


def _summary_observation(
    artifact: Mapping[str, Any], validation: Mapping[str, Any] | None
) -> dict[str, Any]:
    return {
        "outcome": artifact["outcome"],
        "status_code": artifact["status_code"],
        "usage": copy.deepcopy((validation or {}).get("usage")),
        "dimensions": (validation or {}).get("dimensions"),
        "in_input_order": (validation or {}).get("in_input_order"),
    }


def _summary_complete(
    by_slot: Mapping[int, Mapping[str, Any]], largest_successful_batch: int | None
) -> bool:
    if largest_successful_batch is None or largest_successful_batch < 4:
        return False
    required = [1, 2, 3, 7, 9, 10, *range(12, 32)]
    if any(by_slot.get(slot, {}).get("outcome") != "passed" for slot in required):
        return False
    if by_slot.get(8, {}).get("outcome") != "anticipated_rejection":
        return False
    if by_slot.get(11, {}).get("outcome") not in {"passed", "anticipated_rejection"}:
        return False

    rejected = False
    for slot in (4, 5, 6):
        artifact = by_slot.get(slot)
        if rejected:
            if artifact is not None:
                return False
        elif artifact is None or artifact["outcome"] == "failed":
            return False
        elif artifact["outcome"] == "anticipated_rejection":
            rejected = True
    return True


def summarize_capability_artifacts(
    artifacts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if len(artifacts) > MAX_HOSTED_CALLS:
        raise ValueError("Capability summary exceeds the 31-call budget")
    by_slot = {}
    batch_outcomes = {}
    token_boundaries = {}
    rerank_capacity = {"30": None, "31": None}
    logits = []
    largest_successful_batch = None
    previous_slot = 0

    for sequence, artifact in enumerate(artifacts, 1):
        if not isinstance(artifact, Mapping):
            raise ValueError("Capability artifact must be a mapping")
        if artifact["sequence"] != sequence:
            raise ValueError("Capability artifact sequence must be contiguous")
        slot = artifact["budget_slot"]
        if type(slot) is not int or not 1 <= slot <= MAX_HOSTED_CALLS or slot <= previous_slot:
            raise ValueError("Capability artifact budget slots must be unique and increasing")
        if artifact["probe_id"] != PROBE_IDS[slot - 1]:
            raise ValueError("Capability artifact stable probe ID differs from budget slot")
        previous_slot = slot
        by_slot[slot] = artifact
        validation = _artifact_measurement(artifact)

        if slot <= 6:
            batch_outcomes[artifact["probe_id"]] = _summary_observation(artifact, validation)
            if artifact["outcome"] == "passed":
                largest_successful_batch = int(artifact["probe_id"].rsplit("-", 1)[1])
        elif 7 <= slot <= 9:
            token_boundaries[artifact["probe_id"]] = _summary_observation(artifact, validation)
        elif slot in {10, 11}:
            rerank_capacity[str(30 if slot == 10 else 31)] = _summary_observation(
                artifact, validation
            )
        if validation is not None and "rankings" in validation:
            logits.extend(item["logit"] for item in validation["rankings"])

    return {
        "batch_outcomes": batch_outcomes,
        "largest_successful_batch": largest_successful_batch,
        "token_boundaries": token_boundaries,
        "rerank_capacity": rerank_capacity,
        "observed_logit_min": min(logits) if logits else None,
        "observed_logit_max": max(logits) if logits else None,
        "attempted_calls": len(artifacts),
        "complete": _summary_complete(by_slot, largest_successful_batch),
    }
```

- [ ] **Step 4: Run summary and executor tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capabilities.py tests/test_p0_t05_capabilities.py
```

Expected: all tests pass with zero failures; full replay range is `-0.5` through `31.0`; partial summaries
contain no fabricated range or completion; Ruff reports no errors.

- [ ] **Step 5: Check summary dependency direction and regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_fixtures.py tests/test_nim_roles.py
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path;
tree=ast.parse(Path("apps/api/nim_gateway/capabilities.py").read_text(encoding="utf-8"));
assert not any("probe_model_capabilities" in ast.dump(node) for node in ast.walk(tree));
print("Capability summarizer has no executor dependency")'
git diff --check
```

Expected: regressions pass; production capability module has no executor import. Tests may compose the two.

---

### Task 15: Add sanitized no-overwrite JSON, JSONL, and tokenizer evidence writers

**Files:**
- Create: `apps/api/nim_gateway/capability_evidence.py`
- Create: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Implements exact locked `write_probe_result`, `write_jsonl`, and `write_tokenizer_metadata` signatures.
- Probe filenames are `{sequence:02d}-{probe_id}.json`. Live schema is exact; replay-only `synthetic: true`
  is permitted. Writers use exclusive creation and never replace partial or complete proof.

- [ ] **Step 1: Write failing schema, redaction, LF-byte, and no-overwrite tests**

Create `tests/test_p0_t05_evidence.py`:

```python
import hashlib
import json
from pathlib import Path

import pytest

from apps.api.nim_gateway.capabilities import LIVE_REASON, PINNED_TOKENIZER_REVISION
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_probe_result,
    write_tokenizer_metadata,
)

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
```

- [ ] **Step 2: Run writer tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
```

Expected: collection fails because `capability_evidence.py` does not exist.

- [ ] **Step 3: Implement strict serialization, exclusive writes, and probe/JSONL validation**

Create `apps/api/nim_gateway/capability_evidence.py`:

```python
"""Write sanitized P0-T05 evidence without importing probe execution code."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.capabilities import LIVE_REASON, PINNED_TOKENIZER_REVISION, PROBE_IDS
from apps.api.observability import redact

MD_FENCE = chr(96) * 3
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")
PROBE_KEYS = {
    "schema_version", "task", "reason", "probe_id", "budget_slot", "sequence", "outcome",
    "started_at", "latency_ms", "request", "status_code", "response_headers", "response_body",
    "validation", "error", "stop_after", "retry_count", "fallback_executed",
}
OUTCOME_KEYS = {
    "query_id", "language", "text", "gold_passage_id", "dense_gold_rank", "dense_full_gold_rank",
    "dense_top_six", "gold_candidate_present", "reranked", "rerank_gold_rank", "outcome",
}
TOKENIZER_ASSETS = {
    "tokenizer.json", "tokenizer_config.json", "chat_template.jinja", "processor_config.json",
    "config.json", "source.json",
}
TOKENIZER_VERSIONS = {"transformers": "5.22.1", "tokenizers": "0.23.3", "huggingface_hub": "2.3.0"}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _read_json(path: Path) -> Any:
    raw = path.read_bytes()
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)


def _assert_safe_text(value: str, secrets: tuple[str, ...]) -> None:
    if UNREDACTED_BEARER.search(value):
        raise ValueError("Refusing to persist an unredacted bearer value")
    for secret in secrets:
        if secret and secret in value:
            raise ValueError("Refusing to persist an unredacted configured secret")


def _write_new(path: Path, payload: str, secrets: tuple[str, ...]) -> Path:
    if "\r" in payload or not payload.endswith("\n"):
        raise ValueError("Evidence must contain LF-only text with a final LF")
    _assert_safe_text(payload, secrets)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(payload)
    raw = path.read_bytes()
    if raw != payload.encode("utf-8") or b"\r" in raw:
        raise ValueError(f"Written evidence bytes differ from requested LF payload: {path}")
    _assert_safe_text(raw.decode("utf-8"), secrets)
    return path


def _json_payload(value: Any, secrets: tuple[str, ...]) -> str:
    safe = redact(value, secrets=secrets)
    return json.dumps(safe, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n"


def _write_json(path: Path, value: Any, secrets: tuple[str, ...]) -> Path:
    path = _write_new(path, _json_payload(value, secrets), secrets)
    if _read_json(path) != redact(value, secrets=secrets):
        raise ValueError(f"Reloaded JSON evidence differs from sanitized input: {path}")
    return path


def write_probe_result(
    value: Mapping[str, Any], output_dir: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    if not isinstance(value, Mapping):
        raise ValueError("Probe artifact must be a mapping")
    keys = set(value)
    if keys not in {PROBE_KEYS, PROBE_KEYS | {"synthetic"}}:
        raise ValueError("Probe artifact schema differs from P0-T05 contract")
    if "synthetic" in value and value["synthetic"] is not True:
        raise ValueError("Replay probe artifacts must set synthetic to true")
    if value["schema_version"] != 1 or value["task"] != "P0-T05" or value["reason"] != LIVE_REASON:
        raise ValueError("Probe artifact schema/task/reason mismatch")
    slot = value["budget_slot"]
    if type(slot) is not int or not 1 <= slot <= 31 or value["probe_id"] != PROBE_IDS[slot - 1]:
        raise ValueError("Probe artifact stable probe ID or budget slot mismatch")
    sequence = value["sequence"]
    if type(sequence) is not int or not 1 <= sequence <= 31:
        raise ValueError("Probe sequence must be between 1 and 31")
    if value["retry_count"] != 0 or value["fallback_executed"] is not False:
        raise ValueError("Probe artifact cannot claim retries or fallback execution")
    path = output_dir / f"{sequence:02d}-{value['probe_id']}.json"
    return _write_json(path, value, secrets)


def _validate_outcome(record: Mapping[str, Any]) -> None:
    if not isinstance(record, Mapping) or set(record) != OUTCOME_KEYS:
        raise ValueError("Multilingual outcome schema mismatch")
    if record["language"] not in {"en", "hi", "mr"} or not isinstance(record["query_id"], str):
        raise ValueError("Multilingual outcome language/query ID mismatch")
    if record["outcome"] not in {"correct", "incorrect", "gold_not_retrieved"}:
        raise ValueError("Unknown multilingual outcome")


def write_jsonl(
    records: Sequence[Mapping[str, Any]], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    if not records:
        raise ValueError("JSONL evidence requires at least one record")
    if len({record.get("query_id") for record in records}) != len(records):
        raise ValueError("JSONL outcome query IDs must be unique")
    for record in records:
        _validate_outcome(record)
    lines = []
    for record in records:
        safe = redact(record, secrets=secrets)
        lines.append(json.dumps(safe, ensure_ascii=False, allow_nan=False, sort_keys=True))
    path = _write_new(path, "\n".join(lines) + "\n", secrets)
    reloaded = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if reloaded != redact(list(records), secrets=secrets):
        raise ValueError("Reloaded JSONL evidence differs from sanitized input")
    return path
```

- [ ] **Step 4: Implement pinned tokenizer metadata validation and writer**

Append:

```python
def _validate_tokenizer_metadata(metadata: Mapping[str, Any]) -> None:
    expected = {
        "repo_id", "revision", "local_files_only", "trust_remote_code", "add_special_tokens",
        "conversation", "asset_sha256", "dependencies", "repeat_unit", "repeat_unit_raw_count",
        "template_counts", "boundary_preflight_hosted_delta_zero",
    }
    if not isinstance(metadata, Mapping) or set(metadata) != expected:
        raise ValueError("Tokenizer metadata schema mismatch")
    if metadata["repo_id"] != "nvidia/Nemotron-3.5-Embed-8B-BF16":
        raise ValueError("Tokenizer repository mismatch")
    if metadata["revision"] != PINNED_TOKENIZER_REVISION:
        raise ValueError("Tokenizer revision mismatch")
    if metadata["local_files_only"] is not True or metadata["trust_remote_code"] is not False:
        raise ValueError("Tokenizer must be local-only with remote code disabled")
    if metadata["add_special_tokens"] is not False:
        raise ValueError("Tokenizer special-token flag mismatch")
    if metadata["dependencies"] != TOKENIZER_VERSIONS:
        raise ValueError("Tokenizer dependency versions differ from pinned preflight")
    hashes = metadata["asset_sha256"]
    if not isinstance(hashes, dict) or set(hashes) != TOKENIZER_ASSETS or any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        for value in hashes.values()
    ):
        raise ValueError("Tokenizer asset hash inventory mismatch")
    boundaries = metadata["boundary_preflight_hosted_delta_zero"]
    if not isinstance(boundaries, list) or len(boundaries) != 2:
        raise ValueError("Tokenizer boundary preflight requires two records")
    if [item.get("templated_count") for item in boundaries] != [10240, 10241]:
        raise ValueError("Tokenizer boundary preflight counts must be 10240/10241")
    if len({item.get("sha256") for item in boundaries}) != 2:
        raise ValueError("Tokenizer boundary preflight hashes must be distinct")


def write_tokenizer_metadata(
    metadata: Mapping[str, Any], path: Path, *, secrets: tuple[str, ...] = ()
) -> Path:
    _validate_tokenizer_metadata(metadata)
    return _write_json(path, metadata, secrets)
```

- [ ] **Step 5: Run writer tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capability_evidence.py tests/test_p0_t05_evidence.py
```

Expected: all tests pass with zero failures; exclusive second writes raise `FileExistsError`; no secret,
CR byte, missing final LF, wrong revision, remote code, or schema drift survives. Ruff reports no errors.

- [ ] **Step 6: Verify module dependency and P0-T04 evidence regressions**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_nim_evidence.py tests/test_hosted_smoke_verifier.py
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path;
tree=ast.parse(Path("apps/api/nim_gateway/capability_evidence.py").read_text(encoding="utf-8"));
assert not any("probe_model_capabilities" in ast.dump(node) for node in ast.walk(tree));
print("Evidence module does not import probe CLI")'
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests and both immutable P0-T04 verifiers pass; evidence module has no CLI dependency.

---

### Task 16: Write source-linked model-limits and multilingual reports with byte inventories

**Files:**
- Modify: `apps/api/nim_gateway/capability_evidence.py`
- Modify: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Implements exact locked `write_model_limits_report` and `write_multilingual_report` signatures.
- Model artifacts are matched against their persisted sanitized JSON before report generation. Every
  successful live embedding must have 4096 dimensions. Reports include immutable P0-T04 embed/rerank
  links and hashes, current exact-byte hashes, explicit status, failures, and approved limitations.
- Complete multilingual reports independently recompute all three language summaries from 12 outcomes;
  partial reports do not invent metrics. No pooled quality score or rerank denominator fallback is allowed.

- [ ] **Step 1: Add failing complete-report, partial-report, range, link, and tamper tests**

Merge these names into existing test imports, preserving isort and avoiding duplicate imports:

```python
from apps.api.nim_gateway.capabilities import (
    FixtureEmbedTokenizer,
    measure_embed_response,
    measurement_validation_data,
)
from apps.api.nim_gateway.capability_evidence import (
    write_model_limits_report,
    write_multilingual_report,
)
from apps.api.probe_model_capabilities import ProbeExecutor, ProbeFixtureSender, run_procedure
from packages.eval.p0_multilingual import load_corpus, load_queries
```

Append:

```python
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
```

- [ ] **Step 2: Run report tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
```

Expected: collection fails because both report writer imports are missing; writer tests remain unchanged.

- [ ] **Step 3: Implement shared report safety, model-limits evidence, and immutable history links**

Add `hashlib` to standard-library imports. Add `summarize_capability_artifacts` to the capability import
and `summarize_all_languages` to the multilingual import. Append:

```python
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _relative_link(path: Path, report_path: Path) -> str:
    try:
        return path.resolve().relative_to(report_path.parent.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"Evidence artifact is outside report directory: {path}") from exc


def _inventory(artifact_paths: Mapping[str, Path], report_path: Path, secrets) -> list[str]:
    lines = ["| Evidence | Exact-byte SHA-256 |", "|---|---|"]
    for key, path in sorted(artifact_paths.items()):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Evidence artifact is not a regular file: {path}")
        _assert_safe_text(path.read_text(encoding="utf-8"), secrets)
        lines.append(f"| [{key}]({_relative_link(path, report_path)}) | `{_sha256(path)}` |")
    return lines


def _json_block(value: Any, secrets: tuple[str, ...]) -> str:
    return MD_FENCE + "json\n" + _json_payload(value, secrets) + MD_FENCE


def _historical_lines(report_path: Path) -> list[str]:
    lines = []
    for directory in ("model_responses", "mistral_model_responses"):
        for role in ("embed", "rerank"):
            path = report_path.parent / directory / f"{role}.json"
            if not path.is_file():
                raise ValueError(f"Missing immutable P0-T04 first-response evidence: {path}")
            lines.append(
                f"- P0-T04 `{directory}/{role}`: [{role}.json]({directory}/{role}.json); "
                f"SHA-256 `{_sha256(path)}`."
            )
    return lines


def _runtime_lines(runtime: Mapping[str, Any], secrets: tuple[str, ...]) -> list[str]:
    required = {"generated_at", "git_sha", "git_dirty", "python", "platform", "dependencies"}
    if not isinstance(runtime, Mapping) or not required <= set(runtime):
        raise ValueError("Report runtime provenance is incomplete")
    return ["## Runtime", "", _json_block(runtime, secrets), ""]


def write_model_limits_report(
    artifacts: Sequence[Mapping[str, Any]],
    artifact_paths: Mapping[str, Path],
    tokenizer_metadata: Mapping[str, Any],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path:
    safe_artifacts = redact(list(artifacts), secrets=secrets)
    if any(artifact.get("synthetic") is True for artifact in safe_artifacts):
        raise ValueError("Synthetic replay artifacts cannot be written as live model-limits proof")
    expected_paths = {artifact["probe_id"] for artifact in safe_artifacts} | {"tokenizer_preflight"}
    if set(artifact_paths) != expected_paths:
        raise ValueError("Model-limits artifact path inventory mismatch")
    for artifact in safe_artifacts:
        if _read_json(artifact_paths[artifact["probe_id"]]) != artifact:
            raise ValueError("Report input differs from persisted artifact")
        if artifact["outcome"] == "passed" and "input" in artifact["request"]["body"]:
            if artifact["validation"].get("dimensions") != 4096:
                raise ValueError("Live model-limits proof requires native 4096 dimensions")
    _validate_tokenizer_metadata(tokenizer_metadata)
    if _read_json(artifact_paths["tokenizer_preflight"]) != redact(
        tokenizer_metadata, secrets=secrets
    ):
        raise ValueError("Persisted tokenizer metadata differs from report input")

    summary = summarize_capability_artifacts(safe_artifacts)
    complete = summary["complete"] and runtime.get("procedure_error") is None
    status = "complete" if complete else "incomplete"
    largest = summary["largest_successful_batch"]
    largest_text = str(largest) if largest is not None else "unavailable"
    if summary["observed_logit_min"] is None:
        logit_range = "unavailable"
    else:
        logit_range = f"{summary['observed_logit_min']} through {summary['observed_logit_max']}"
    lines = [
        "# P0-T05 embedding/rerank model limits",
        "",
        f"Status: **{status}**",
        "",
        "This is bounded hosted-contract evidence, not an exhaustive undocumented-limit search.",
        "No production chunking, hybrid retrieval, migration, or threshold calibration is selected here.",
        "",
        "## Sources",
        "",
        "- [Embed model overview](https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b), "
        "accessed 2026-12-06.",
        "- [Embed inference reference]("
        "https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference), accessed 2026-12-06.",
        "- [Rerank model overview](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b), "
        "accessed 2026-12-06.",
        "- [Rerank inference reference]("
        "https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference), accessed 2026-12-06.",
        "- [Pinned tokenizer model card]("
        "https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16), accessed 2026-12-06.",
        "- [pgvector HNSW limits](https://github.com/pgvector/pgvector#hnsw), accessed 2026-12-06.",
        "- [pgvector IVFFlat limits](https://github.com/pgvector/pgvector#ivfflat), accessed 2026-12-06.",
        "",
        "The overview documents 32,768 model-context tokens; the hosted embed API hypothesis measured",
        "here is 10,240 tokens. Native embedding output is 4096 dimensions. Rerank scores are raw",
        "relevance logits ordered from larger to smaller; numeric score bounds remain undocumented.",
        "",
        "## Immutable P0-T04 dimension evidence",
        "",
        *_historical_lines(path),
        "",
        "## Hosted measurements",
        "",
        f"Measured per-input hosted/template delta: `{runtime.get('hosted_delta', 'unavailable')}`.",
        f"Attempted calls: **{summary['attempted_calls']}**.",
        f"The largest observed successful batch is **{largest_text}**; this is not an exact hard maximum.",
        f"Observed rerank logit range: **{logit_range}**.",
        "",
        "### Batch outcomes",
        "",
        _json_block(summary["batch_outcomes"], secrets),
        "",
        "### Token boundaries",
        "",
        _json_block(summary["token_boundaries"], secrets),
        "",
        "### Rerank route, capacity, and ordering",
        "",
        "Route: `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking`.",
        "Capacity 30/31 outcomes and raw response validation follow; no numeric logit bound is inferred.",
        "",
        _json_block(summary["rerank_capacity"], secrets),
        "",
        "### Failures and incomplete observations",
        "",
        f"Procedure error: `{runtime.get('procedure_error') or 'none'}`.",
        "",
        _json_block(
            [
                {"probe_id": item["probe_id"], "outcome": item["outcome"], "error": item["error"]}
                for item in safe_artifacts
                if item["outcome"] != "passed"
            ],
            secrets,
        ),
        "",
        "## Pinned tokenizer preflight",
        "",
        _json_block(tokenizer_metadata, secrets),
        "",
        "## Storage compatibility and downstream ownership",
        "",
        "Unchanged 4096-wide full-precision vectors fit neither pgvector HNSW/IVFFlat `vector`",
        "(2,000 dimensions) nor `halfvec` (4,000 dimensions). This is compatibility evidence only.",
        "P0-T08 retains Qdrant-versus-pgvector and final configuration decisions. Its starting chunk",
        "recommendation remains 1,200 final embedded-input tokens including section path.",
        "",
        "## Limitations",
        "",
        "Batch success establishes support at least through the largest passing rung, not an exact hard",
        "maximum. Token and rerank boundaries apply to this hosted route and procedure only. Observed",
        "logits are not probabilities and do not establish numeric score bounds. Incomplete observations",
        "remain absent; no limit, range, or successful outcome is inferred from missing artifacts.",
        "",
        *_runtime_lines(runtime, secrets),
        "## Exact-byte artifact inventory",
        "",
        *_inventory(artifact_paths, path, secrets),
        "",
    ]
    return _write_new(path, "\n".join(lines), secrets)
```

- [ ] **Step 4: Implement independent multilingual recomputation and incomplete reporting**

Append:

```python
def write_multilingual_report(
    outcomes: Sequence[Mapping[str, Any]],
    summaries: Mapping[str, Mapping[str, Any]],
    fixture_manifest: Mapping[str, Any],
    artifact_paths: Mapping[str, Path],
    path: Path,
    *,
    runtime: Mapping[str, Any],
    secrets: tuple[str, ...] = (),
) -> Path:
    safe_outcomes = redact(list(outcomes), secrets=secrets)
    safe_summaries = redact(dict(summaries), secrets=secrets)
    for outcome in safe_outcomes:
        _validate_outcome(outcome)
    query_ids = [outcome["query_id"] for outcome in safe_outcomes]
    if len(set(query_ids)) != len(query_ids):
        raise ValueError("Multilingual report query IDs must be unique")
    if any(f"quality-rerank-{query_id}" not in PROBE_IDS for query_id in query_ids):
        raise ValueError("Multilingual report contains an unknown frozen query")
    complete = len(safe_outcomes) == 12
    if complete:
        if safe_summaries != summarize_all_languages(safe_outcomes):
            raise ValueError("Multilingual summaries differ from independent recomputation")
        if "multilingual_samples" not in artifact_paths:
            raise ValueError("Complete multilingual report requires JSONL samples")
    elif safe_summaries:
        raise ValueError("Incomplete multilingual evidence cannot claim complete language summaries")

    allowed_paths = set(PROBE_IDS) | {"multilingual_samples"}
    if not set(artifact_paths) <= allowed_paths:
        raise ValueError("Multilingual artifact path inventory contains an unknown key")
    required_paths = {f"quality-rerank-{query_id}" for query_id in query_ids}
    if not required_paths <= set(artifact_paths):
        raise ValueError("Multilingual report is missing a quality response artifact")
    if fixture_manifest.get("synthetic") is not True:
        raise ValueError("Multilingual fixture manifest must identify synthetic inputs")
    if fixture_manifest.get("counts") != {"calls": 31, "passages": 18, "queries": 12}:
        raise ValueError("Multilingual fixture manifest counts mismatch")

    status = "complete" if complete else "incomplete"
    if complete:
        metrics = _json_block(safe_summaries, secrets)
    else:
        metrics = "Per-language metrics unavailable until all 12 hosted query outcomes exist."
    lines = [
        "# P0-T05 bounded multilingual dense/rerank probe",
        "",
        f"Status: **{status}**",
        "",
        "Synthetic English/Hindi/Marathi inputs measure preliminary dense-only and conditional rerank",
        "behavior on hosted responses. Gold is never injected into dense top-six candidates.",
        "",
        "## Frozen inputs",
        "",
        f"Passages: **{fixture_manifest['counts']['passages']}**; "
        f"queries: **{fixture_manifest['counts']['queries']}**.",
        f"Corpus SHA-256: `{fixture_manifest['corpus_sha256']}`.",
        f"Queries SHA-256: `{fixture_manifest['queries_sha256']}`.",
        "Sources: `tests/fixtures/nim/embed_rerank/corpus.jsonl` and `queries.jsonl`.",
        "The dataset is synthetic; hosted model responses, when present, are not fixture replay outputs.",
        "",
        "## Per-language metrics",
        "",
        metrics,
        "",
        "Conditional rerank metrics include only queries whose gold entered dense top six. End-to-end",
        "metrics include all queries. Zero conditional denominators remain null, never zero or one.",
        "No single cross-language quality score is reported; per-language denominators remain visible.",
        "",
        "## Per-query outcomes",
        "",
        "| Query | Dense full rank | Dense top-six rank | Gold candidate | Rerank rank | Outcome |",
        "|---|---:|---:|---|---:|---|",
    ]
    for outcome in safe_outcomes:
        lines.append(
            f"| {outcome['query_id']} | {outcome['dense_full_gold_rank']} | "
            f"{outcome['dense_gold_rank']} | {outcome['gold_candidate_present']} | "
            f"{outcome['rerank_gold_rank']} | {outcome['outcome']} |"
        )
    if not safe_outcomes:
        lines.append("| unavailable | unavailable | unavailable | unavailable | unavailable | incomplete |")
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "These 12 synthetic queries are not statistically significant and do not calibrate abstention.",
            "The probe is dense-only at retrieval: no BM25, RRF, production chunking, or hybrid retrieval",
            "is evaluated. Conditional rerank metrics cannot hide absent-gold dense failures. Results do",
            "not select final models, stores, thresholds, or production configuration; P0-T08 retains them.",
            "The manual Hindi/Marathi translation review remains required before broader quality claims.",
            "Incomplete reports contain no inferred per-language metrics or successful query outcomes.",
            "",
            *_runtime_lines(runtime, secrets),
            "## Exact-byte artifact inventory",
            "",
            *_inventory(artifact_paths, path, secrets),
            "",
        ]
    )
    return _write_new(path, "\n".join(lines), secrets)
```

- [ ] **Step 5: Run all evidence tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py
conda run -n cv python -m ruff check \
  apps/api/nim_gateway/capability_evidence.py tests/test_p0_t05_evidence.py
```

Expected: all tests pass with zero failures. Complete replay-derived test proof has observed range `-0.5`
through `31.0`; all 12 query rows and three recomputed summaries appear. Partial proof stays incomplete;
artifact tampering fails before report creation. Ruff reports no errors.

- [ ] **Step 6: Verify no live-proof or P0-T04 mutation and run regressions**

Run:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_capabilities.py tests/test_p0_t05_probe.py \
  tests/test_p0_t05_fixtures.py tests/test_nim_evidence.py tests/test_hosted_smoke_verifier.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
```

Expected: all tests/verifiers pass with zero failures. Tests use temporary directories only; no real live
proof is created or replaced. Report writers still have no executor/CLI import.

---

### Task 17: Add offline-default replay and separately gated live CLI

**Files:**
- Modify: `apps/api/probe_model_capabilities.py`
- Modify: `tests/test_p0_t05_probe.py`
- Modify: `tests/test_p0_t05_evidence.py`

**Interfaces:**
- Offline command remains exactly
  `conda run -n cv python -m apps.api.probe_model_capabilities --output storage/p0-t05-replay`.
- Live command remains exactly the approved `--live --settings storage/p0-t05-live.yaml` command with
  `CITERAG_ALLOW_LIVE_NIM=true` and the exact P0-T05 reason. This task does not authorize running it.
- Replay success marker is exactly `Offline capability replay passed; 31 probes; zero hosted calls.`
- Offline-check success marker consumed by live is `Offline P0-T05 checks passed; zero hosted calls.`
- Every live attempt is persisted immediately. Complete and partial procedures write honest reports;
  any existing live response/report path aborts before transport. No automatic retry or rerun exists.

- [ ] **Step 1: Add failing offline-default, replay-isolation, authorization, and redaction tests**

Merge `from apps.api import probe_model_capabilities as cli` into existing top-level test imports.
Append these helpers/tests to `tests/test_p0_t05_evidence.py`:

```python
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
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py -k 'cli or live_'
```

Expected: tests fail with `AttributeError` for missing CLI constants/functions; the executor module
already exists, so this is test failure rather than missing-module collection failure. No transport or
tokenizer loader runs.

- [ ] **Step 3: Implement CLI constants, parser, runtime provenance, and strict local loaders**

Add these imports to `apps/api/probe_model_capabilities.py`, merging with existing executor imports and
preserving isort. Keep `LIVE_REASON` sourced from capabilities, not the P0-T04 transport default:

```python
import argparse
import hashlib
import json
import os
import platform
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from apps.api.config import ConfigurationError, Settings, load_settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.capabilities import (
    FixtureEmbedTokenizer,
    LIVE_REASON,
    NATIVE_EMBED_DIMENSION,
    load_pinned_embed_tokenizer,
)
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_model_limits_report,
    write_multilingual_report,
    write_probe_result,
    write_tokenizer_metadata,
)
from apps.api.nim_gateway.transport import HttpxSender, assert_live_reason
from apps.api.observability import redact
```

Retain existing `Sequence` and fixture-sender imports. Add missing `import sys`,
`from apps.api.nim_gateway.contracts import ContractError`, and add `load_corpus`/`load_queries` to the
existing `packages.eval.p0_multilingual` import before continuing; Step 4 needs them for replay/main.

Append:

```python
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim/embed_rerank"
REPLAY_ROOT = ROOT / "storage"
LIVE_SETTINGS_ROOT = ROOT / "storage"
TOKENIZER_ASSETS = ROOT / "storage/p0-t05-tokenizer"
TOKENIZER_PREFLIGHT = ROOT / "storage/p0-t05-tokenizer-preflight.json"
LIVE_PROOF = ROOT / "proof/P0"
OFFLINE_LOG = LIVE_PROOF / "t05_offline_check.log"
REPLAY_LOG = LIVE_PROOF / "t05_fixture_replay.log"
REPLAY_SUCCESS = "Offline capability replay passed; 31 probes; zero hosted calls."
OFFLINE_SUCCESS = "Offline P0-T05 checks passed; zero hosted calls."
OFFLINE_COMMAND = (
    "set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | "
    "tee proof/P0/t05_offline_check.log && printf '%s\\n' "
    "'Offline P0-T05 checks passed; zero hosted calls.' | tee -a proof/P0/t05_offline_check.log"
)
REPLAY_COMMAND = (
    "set -o pipefail; conda run -n cv python -m apps.api.probe_model_capabilities "
    "--output storage/p0-t05-replay 2>&1 | tee proof/P0/t05_fixture_replay.log"
)
LIVE_COMMAND = (
    "CITERAG_ALLOW_LIVE_NIM=true "
    "CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' "
    "conda run -n cv python -m apps.api.probe_model_capabilities --live "
    "--settings storage/p0-t05-live.yaml"
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="run separately authorized hosted procedure")
    parser.add_argument("--settings", type=Path, default=ROOT / "storage/p0-t05-live.yaml")
    parser.add_argument(
        "--output", type=Path, default=REPLAY_ROOT / "p0-t05-replay", help="fresh replay output only"
    )
    return parser


def _secrets() -> tuple[str, ...]:
    value = os.environ.get("NVIDIA_API_KEY", "")
    return (value,) if value else ()


def _git_sha() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def _git_dirty() -> bool:
    return bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip())


def _runtime() -> dict[str, Any]:
    dependencies = {
        name: version(name)
        for name in ["anyio", "certifi", "h11", "httpcore", "httpx", "idna", "PyYAML", "typing_extensions"]
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "git_sha": _git_sha(),
        "git_dirty": _git_dirty(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
        "dependencies": dependencies,
    }


def _load_strict_json(path: Path) -> Any:
    def reject_constant(value):
        raise ValueError(f"Non-finite JSON constant: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def _print_results(results) -> None:
    for result in results:
        print(
            f"{result.sequence:02d} slot={result.budget_slot:02d} "
            f"{result.probe_id}: {result.outcome}"
        )
```

- [ ] **Step 4: Implement offline replay with synthetic labels and fresh storage-only output**

Append:

```python
def _replay(output: Path) -> int:
    settings = load_settings(ROOT / "config/settings.yaml", environ={})
    if not settings.fixtures_only:
        raise ConfigurationError("Offline replay requires tracked fixtures_only: true")
    resolved = output.resolve()
    if resolved == REPLAY_ROOT.resolve() or not resolved.is_relative_to(REPLAY_ROOT.resolve()):
        raise ValueError("Replay output must be a fresh directory beneath ignored storage/")
    if resolved.exists():
        raise FileExistsError(f"Replay output already exists: {resolved}")

    def persist(result: ProbeResult) -> None:
        write_probe_result(
            {**result.to_dict(), "synthetic": True},
            resolved / "responses",
            secrets=_secrets(),
        )

    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False, on_result=persist)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
    )
    _print_results(outcome.results)
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    print(f"Fixture manifest SHA-256: {manifest_hash}")
    if not outcome.complete or len(outcome.results) != MAX_HOSTED_CALLS:
        raise ValueError(outcome.error or "Offline replay did not complete all 31 probes")
    print(REPLAY_SUCCESS)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _live(args.settings) if args.live else _replay(args.output)
    except (ConfigurationError, ContractError, HostedCallError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {redact(str(exc), secrets=_secrets())}", file=sys.stderr)
        return 2
```

`_live` is resolved when `main` runs, so offline tests can pass before the later live helper exists. The
module entrypoint remains at the end of Task 17 after `_live` is defined.

Run only the offline test:

```bash
conda run -n cv python -m pytest -q \
  tests/test_p0_t05_evidence.py::test_cli_defaults_to_complete_synthetic_replay_without_live_environment
```

Expected: PASS. Exactly 31 synthetic JSON files are written beneath temporary storage; live-like environment
values do not select live transport. Reusing output returns exit 2 without replacing artifacts.

- [ ] **Step 5: Implement live authorization/log/tokenizer gates and fresh-proof guard**

Append:

```python
def _load_live_settings(path: Path) -> Settings:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    assert_live_reason(settings, expected_reason=LIVE_REASON)
    return settings


def _read_successful_logs() -> None:
    try:
        offline_text = OFFLINE_LOG.read_text(encoding="utf-8")
        replay_text = REPLAY_LOG.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("Successful offline/replay logs are required before live") from exc
    if OFFLINE_SUCCESS not in offline_text:
        raise ValueError("Successful P0-T05 offline check log is required before live")
    if REPLAY_SUCCESS not in replay_text:
        raise ValueError("Successful 31-probe offline replay log is required before live")
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    if f"Fixture manifest SHA-256: {manifest_hash}" not in replay_text:
        raise ValueError("Replay log lacks current fixture manifest SHA-256 review marker")


def _load_live_tokenizer():
    if not TOKENIZER_ASSETS.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer assets must remain beneath ignored storage/")
    if not TOKENIZER_PREFLIGHT.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer preflight must remain beneath ignored storage/")
    metadata = _load_strict_json(TOKENIZER_PREFLIGHT)
    if not isinstance(metadata, dict):
        raise ValueError("Tokenizer preflight must be a JSON object")
    tokenizer = load_pinned_embed_tokenizer(TOKENIZER_ASSETS)
    expected = {
        **tokenizer.metadata(),
        "boundary_preflight_hosted_delta_zero": metadata.get(
            "boundary_preflight_hosted_delta_zero"
        ),
    }
    if metadata != expected:
        raise ValueError("Tokenizer preflight differs from current pinned local assets/runtime")
    return tokenizer, metadata


def _prepare_live_output(root: Path) -> Path:
    responses = root / "embed_rerank_responses"
    final_paths = [
        root / "tokenizer_preflight.json",
        root / "model_limits.md",
        root / "multilingual_probe.md",
        root / "multilingual_samples.jsonl",
    ]
    if responses.exists() or any(path.exists() for path in final_paths):
        raise FileExistsError("P0-T05 live proof already exists; automatic rerun is forbidden")
    root.mkdir(parents=True, exist_ok=True)
    responses.mkdir()
    return responses
```

- [ ] **Step 6: Implement one-shot live orchestration, immediate persistence, reports, and main**

Append:

```python
def _live(settings_path: Path) -> int:
    settings = _load_live_settings(settings_path)
    _read_successful_logs()
    tokenizer, tokenizer_metadata = _load_live_tokenizer()
    manifest = _load_strict_json(FIXTURES / "manifest.json")
    passages = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    responses = _prepare_live_output(LIVE_PROOF)

    def persist(result: ProbeResult) -> None:
        write_probe_result(result.to_dict(), responses, secrets=_secrets())

    with HttpxSender(settings, expected_reason=LIVE_REASON) as sender:
        executor = ProbeExecutor(
            sender,
            live=True,
            secrets=_secrets(),
            on_result=persist,
        )
        outcome = run_procedure(
            executor,
            tokenizer,
            passages,
            queries,
            expected_dimension=NATIVE_EMBED_DIMENSION,
        )

    artifacts = [result.to_dict() for result in outcome.results]
    paths = {
        result.probe_id: responses / f"{result.sequence:02d}-{result.probe_id}.json"
        for result in outcome.results
    }
    paths["tokenizer_preflight"] = write_tokenizer_metadata(
        tokenizer_metadata,
        LIVE_PROOF / "tokenizer_preflight.json",
        secrets=_secrets(),
    )
    runtime = {
        **_runtime(),
        "hosted_delta": outcome.contract.hosted_delta if outcome.contract else None,
        "procedure_error": outcome.error,
    }
    write_model_limits_report(
        artifacts,
        paths,
        tokenizer_metadata,
        LIVE_PROOF / "model_limits.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    quality_outcomes = outcome.quality.outcomes if outcome.quality else []
    quality_summaries = outcome.quality.language_summaries if outcome.quality else {}
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    if quality_outcomes:
        quality_paths["multilingual_samples"] = write_jsonl(
            quality_outcomes,
            LIVE_PROOF / "multilingual_samples.jsonl",
            secrets=_secrets(),
        )
    write_multilingual_report(
        quality_outcomes,
        quality_summaries,
        manifest,
        quality_paths,
        LIVE_PROOF / "multilingual_probe.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    _print_results(outcome.results)
    if not outcome.complete:
        print(f"Live procedure incomplete: {redact(outcome.error, secrets=_secrets())}")
        return 2
    print(
        f"Live capability procedure complete; {len(outcome.results)} probes; "
        "independent verification required."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 7: Run all CLI/evidence tests, complete offline suite, and static safety checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_evidence.py tests/test_p0_t05_probe.py
conda run -n cv python -m ruff check \
  apps/api/probe_model_capabilities.py apps/api/nim_gateway/capability_evidence.py \
  tests/test_p0_t05_probe.py tests/test_p0_t05_evidence.py
conda run -n cv python scripts/check.py
```

Expected: all tests and checks pass with zero failures; Ruff reports no errors. CLI tests use synthetic
settings and forbidden sender doubles only; no hosted call, real live proof write, or tokenizer download.
Full `scripts/check.py` is offline and ends with its existing success marker; Step 18 captures the P0-T05
log with the exact `OFFLINE_SUCCESS` marker only after reviewing this output.

- [ ] **Step 8: Verify command contract, P0-T04 regressions, and absence of live side effects**

Run:

```bash
conda run -n cv python -m apps.api.probe_model_capabilities --help
conda run -n cv python -m pytest -q tests/test_nim_transport.py tests/test_nim_gateway.py
conda run -n cv python -m proof.P0.verify_hosted_smoke
conda run -n cv python -m proof.P0.verify_hosted_smoke \
  --report proof/P0/mistral_hosted_smoke.md --responses proof/P0/mistral_model_responses
git diff --check
git status --short
```

Expected: help documents offline default and explicit `--live`; tests and both P0-T04 verifiers pass.
No `proof/P0/embed_rerank_responses/`, P0-T05 live report, or live verification log is generated by tests.
Only planned source/tests/fixtures/spec/plan changes appear. Live execution remains unauthorized until the
later checkpoint explicitly approves the exact command and at-most-31 serial procedure.

## Step 9 Fragment Verification Checklist

- [ ] Task 14 recomputes raw artifacts, observed logit range, required completion, and optional skips.
- [ ] Task 15 writes sanitized deterministic LF-only JSON/JSONL/tokenizer files without overwrites.
- [ ] Task 16 writes complete/incomplete reports with sources, immutable history, limitations, and hashes.
- [ ] Task 17 defaults to 31-probe synthetic replay and gates live mode before sender construction.
- [ ] Exact locked function signatures, CLI commands, success markers, proof paths, and schema keys appear.
- [ ] Live proof requires native 4096 dimensions; replay is explicitly synthetic and storage-only.
- [ ] No test or verification step performs hosted calls, downloads tokenizer assets, commits, or pushes.
- [ ] SC-03, SC-05, SC-08, SC-09, SC-16, SC-23, SC-30, SC-33 through SC-35, and SC-39 through SC-43
  are covered. Actual hosted limits and multilingual quality remain unmeasured.
