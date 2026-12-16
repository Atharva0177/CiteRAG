"""Write sanitized P0-T05 evidence without importing probe execution code."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.capabilities import (
    LIVE_REASON,
    PINNED_TOKENIZER_REVISION,
    PROBE_IDS,
    summarize_capability_artifacts,
)
from apps.api.observability import redact
from packages.eval.p0_multilingual import summarize_all_languages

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
MD_FENCE = chr(96) * 3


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
    if keys != PROBE_KEYS and keys != PROBE_KEYS | {"synthetic"}:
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
        f"queries: **{fixture_manifest['counts']['queries']}**."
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
