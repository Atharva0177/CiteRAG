"""Write sanitized P0 result artifacts and a source-linked, limitation-preserving report."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.gateway import RoleResult
from apps.api.observability import redact

MD_FENCE = chr(96) * 3


def _assert_secret_free(value: Any, secrets: tuple[str, ...]) -> None:
    serialized = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
    for secret in secrets:
        if secret and secret in serialized:
            raise ValueError("Refusing to persist unredacted configured secret")


def write_role_result(result: RoleResult, output_dir: Path, *, secrets: tuple[str, ...] = ()) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{result.contract.role}.json"
    payload = redact(result.to_dict(), secrets=secrets)
    serialized = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    _assert_secret_free(serialized, secrets)
    path.write_text(serialized, encoding="utf-8")
    _assert_secret_free(path.read_text(encoding="utf-8"), secrets)
    return path


def write_role_results(
    results: Sequence[RoleResult], output_dir: Path, *, secrets: tuple[str, ...] = ()
) -> dict[str, Path]:
    return {result.contract.role: write_role_result(result, output_dir, secrets=secrets) for result in results}


def artifact_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cell(value: Any) -> str:
    if value is None:
        return "not supplied"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_live_report(
    results: Sequence[RoleResult],
    artifact_paths: Mapping[str, Path],
    report_path: Path,
    *,
    commands: Mapping[str, str],
    runtime: Mapping[str, Any],
    offline_log: str,
    replay_log: str,
    secrets: tuple[str, ...] = (),
) -> Path:
    attempted = sum(result.outcome != "not_attempted" for result in results)
    lines = [
        "# P0-T04 hosted model smoke",
        "",
        f"Generated: `{runtime['generated_at']}`",
        f"Git SHA: `{runtime['git_sha']}`",
        f"Working tree dirty: `{runtime.get('git_dirty', 'not recorded')}`",
        f"Python: `{runtime['python']}`; platform: `{runtime['platform']}`",
        "",
        "## Commands",
        "",
        "Offline checks:",
        "",
        MD_FENCE + "bash",
        commands["offline"],
        MD_FENCE,
        "",
        "Offline replay:",
        "",
        MD_FENCE + "bash",
        commands["replay"],
        MD_FENCE,
        "",
        "Authorized live smoke:",
        "",
        MD_FENCE + "bash",
        commands["live"],
        MD_FENCE,
        "",
        "## Runtime identity",
        "",
        MD_FENCE + "json",
        json.dumps(runtime["dependencies"], indent=2, sort_keys=True),
        MD_FENCE,
        "",
        "## Five-role outcomes",
        "",
        f"Attempted primary calls: **{attempted}**; retries: **0**; fallback calls: **0**.",
        "",
        "| Role | Outcome | HTTP | Latency ms | Requested model | Observed model | Usage | Finish |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- |",
    ]
    for result in results:
        value = result.to_dict()
        lines.append(
            "| {role} | {outcome} | {status} | {latency} | {requested} | {observed} | {usage} | {finish} |".format(
                role=result.contract.role,
                outcome=result.outcome,
                status=_cell(result.status_code),
                latency=_cell(result.latency_ms),
                requested=result.contract.model,
                observed=_cell(value["observed_model"]),
                usage=_cell(value["usage"]),
                finish=_cell(value["finish_reason"]),
            )
        )

    lines.extend(["", "## Contracts, sources, and reasoning controls", ""])
    for result in results:
        contract = result.contract
        value = result.to_dict()
        lines.extend(
            [
                f"### {contract.role}",
                "",
                f"- Outcome: `{result.outcome}`; validation: `{value['validation']['status']}`.",
                f"- Documented version: `{contract.documented_version}`.",
                f"- Overview: {contract.source.overview_url}",
                f"- API reference: {contract.source.api_reference_url}",
                (
                    f"- Accessed: `{contract.source.accessed_on}`; overview update: "
                    f"`{contract.source.overview_updated_at}`; API update: "
                    f"`{contract.source.api_reference_updated_at}`."
                ),
                f"- Method/route: `{contract.method} {contract.url}`.",
                f"- Available controls: `{json.dumps(dict(contract.controls), sort_keys=True)}`.",
                f"- Reasoning observed: `{json.dumps(value['reasoning'], sort_keys=True)}`.",
                f"- Validation findings: `{json.dumps(value['validation'], sort_keys=True)}`.",
                f"- Error: `{json.dumps(value['error'], sort_keys=True)}`.",
                f"- Fallback: `{json.dumps(value['fallback'], sort_keys=True)}`.",
                (
                    f"- Sanitized artifact: [{artifact_paths[contract.role].name}]"
                    f"({artifact_paths[contract.role].parent.name}/{artifact_paths[contract.role].name})."
                ),
                "",
            ]
        )

    lines.extend(
        [
            "## Answer JSON and source discrepancies",
            "",
            (
                "Super VL answer used `response_format.type=json_schema`, `reasoning_effort=none`, and the strict "
                "PRD-shaped smoke schema. Its role outcome above states whether returned content parsed and "
                "validated. This is one shape sample, not production citation-quality evidence."
            ),
            "",
            (
                "Lightning API-reference descriptive text mentions Nano while the exact request schema/example "
                "identifies Lightning; the request retained `nvidia/nemotron-3.5-lightning-30b-a3b`. Its overview "
                "version is `1.0-preview (08/11/2026)`."
            ),
            "",
            (
                "Super VL overview text still says early access while Model Version says GA. This label discrepancy "
                "is not treated as withdrawal or an automatic fallback."
            ),
            "",
            (
                "GLM-5.3-Flash (verify) API reference schema `ChatCompletionRequest` declares "
                "`additionalProperties: false`; its properties include `temperature` (0..1, default `0.5`), "
                "`max_tokens` (default `1024`), `stream`, `top_p`, `stop`, penalties, and `seed`, and declares "
                "neither `response_format` nor `json_schema`, so verifier JSON was prompted and manually validated "
                "without Markdown-fence stripping, array-to-object conversion, or repair. The overview documents "
                "`reasoning_effort` enum `[low, high, max]` with default `max` and a 1,048,576-token context "
                "window; this procedure explicitly sent `reasoning_effort: high`. `max_tokens=2048` includes "
                "reasoning and final answer tokens and is a smoke-only overall cap, not a dedicated reasoning "
                "budget."
            ),
            "",
            "## Offline check output",
            "",
            MD_FENCE + "text",
            redact(offline_log, secrets=secrets),
            MD_FENCE,
            "",
            "## Offline replay output",
            "",
            MD_FENCE + "text",
            redact(replay_log, secrets=secrets),
            MD_FENCE,
            "",
            "## SHA-256 inventory",
            "",
            "| Artifact | SHA-256 |",
            "| --- | --- |",
        ]
    )
    for role, path in artifact_paths.items():
        _assert_secret_free(path.read_text(encoding="utf-8"), secrets)
        lines.append(f"| `{path.parent.name}/{path.name}` | `{artifact_sha256(path)}` |")
    lines.extend(
        [
            "",
            "## Secret/header review and limitations",
            "",
            (
                "Artifacts were reloaded and checked for configured secrets after recursive redaction. Only "
                "transport-allowlisted response headers were eligible for persistence; request headers and "
                "environment were never included."
            ),
            "",
            (
                "Smoke numeric values are not production configuration or PRD-derived latency SLOs. Tiny fixture "
                "vectors do not establish native dimensions. One live sample does not establish quality, score "
                "calibration, capacity, token limits, production concurrency, endpoint terms, privacy terms, or "
                "D-P0-02 resolution. Failed and not-attempted roles block P0-T04 completion pending primary evidence "
                "or separately authorized fallback evidence."
            ),
            "",
        ]
    )
    report = redact("\n".join(lines), secrets=secrets)
    _assert_secret_free(report, secrets)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    _assert_secret_free(report_path.read_text(encoding="utf-8"), secrets)
    return report_path
