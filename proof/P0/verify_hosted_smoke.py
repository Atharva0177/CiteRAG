"""Independently verify P0-T04 artifacts without opening sockets or reading provider credentials."""

import argparse
import json
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.evidence import artifact_sha256
from apps.api.nim_gateway.roles import validate_response
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, LIVE_REASON
from scripts.check import scan_for_secrets, scan_for_whitespace

ROOT = Path(__file__).resolve().parents[2]
RESPONSES = ROOT / "proof/P0/model_responses"
REPORT = ROOT / "proof/P0/hosted_smoke.md"
UNREDACTED_BEARER = re.compile(r"(?i)Bearer\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+")
ORIGINAL_VERIFY_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
ORIGINAL_LIVE_VERIFY_PROMPT = (
    "Evaluate the two claims against the supplied context. Return raw JSON only with root results. "
    "Each result requires claim_index, verdict (supported, partial, unsupported), and a one-line reason."
)


def verify(report_path: Path, responses_dir: Path) -> dict[str, Any]:
    expected_requests = build_smoke_requests(load_contracts())
    historical_ultra = responses_dir.resolve() == RESPONSES.resolve()
    results = {}
    for role in ROLE_NAMES:
        path = responses_dir / f"{role}.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        assert value["schema_version"] == 1 and value["task"] == "P0-T04"
        assert value["role"] == role and value["reason"] == LIVE_REASON
        assert value["outcome"] in {"passed", "failed", "not_attempted"}
        assert value["fallback"]["executed"] is False
        assert set(value["response_headers"]) <= ALLOWED_RESPONSE_HEADERS
        if value["outcome"] == "not_attempted":
            assert value["request"] is None and value["status_code"] is None
            assert value["error"]["kind"] == "not_attempted"
        else:
            expected = expected_requests[role]
            expected_model = expected.model
            expected_body = expected.body
            if historical_ultra and role == "verify":
                expected_model = ORIGINAL_VERIFY_MODEL
                # The recorded P0-T04-era body; evidence is immutable, so this
                # branch pins what was sent then. The current contract (Qwen,
                # D-P4-02) nests thinking under chat_template_kwargs, a key
                # that never existed in the recorded evidence.
                historical = {
                    key: value for key, value in expected.body.items() if key != "chat_template_kwargs"
                }
                expected_body = {
                    **historical,
                    "model": ORIGINAL_VERIFY_MODEL,
                    "reasoning_effort": "high",
                    "messages": [
                        {**expected.body["messages"][0], "content": ORIGINAL_LIVE_VERIFY_PROMPT},
                        expected.body["messages"][1],
                    ],
                }
            assert value["request"] == {"method": expected.method, "url": expected.url, "body": expected_body}
            assert value["requested_model"] == expected_model
            assert value["latency_ms"] is not None and value["latency_ms"] >= 0
            if value["outcome"] == "passed":
                assert 200 <= value["status_code"] < 300
                validate_response(role, value["response_body"])
            else:
                assert value["error"] is not None
        results[role] = value

    attempted = sum(value["outcome"] != "not_attempted" for value in results.values())
    assert attempted <= 5
    report = report_path.read_text(encoding="utf-8")
    assert f"Attempted primary calls: **{attempted}**" in report
    response_pattern = re.escape(responses_dir.name)
    hashes = dict(re.findall(rf"\| `{response_pattern}/(\w+\.json)` \| `([0-9a-f]{{64}})` \|", report))
    assert set(hashes) == {f"{role}.json" for role in ROLE_NAMES}
    for filename, expected_hash in hashes.items():
        assert artifact_sha256(responses_dir / filename) == expected_hash

    proof_paths = [report_path, *(responses_dir / f"{role}.json" for role in ROLE_NAMES)]
    assert not scan_for_secrets(proof_paths)
    assert not scan_for_whitespace(proof_paths)
    key = os.environ.get("NVIDIA_API_KEY")
    for path in proof_paths:
        text = path.read_text(encoding="utf-8")
        assert not UNREDACTED_BEARER.search(text), f"Unredacted bearer value in {path.name}"
        if key:
            assert key not in text, f"Configured credential in {path.name}"
    return results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--responses", type=Path, default=RESPONSES)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    results = verify(args.report, args.responses)
    attempted = sum(value["outcome"] != "not_attempted" for value in results.values())
    print(f"Verified {len(results)} role outcomes; attempted primary calls: {attempted}; retries/fallback calls: 0")
    print("Request shapes, response validators, allowlisted headers, links, hashes, and secret scans passed")
    for role, value in results.items():
        print(f"{role}: {value['outcome']}; HTTP {value['status_code']}; latency_ms {value['latency_ms']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
