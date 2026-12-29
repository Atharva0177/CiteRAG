import json
import shutil

import pytest

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.evidence import write_live_report, write_role_results
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import LIVE_REASON, FixtureSender
from proof.P0 import verify_hosted_smoke

FIXTURES = verify_hosted_smoke.ROOT / "tests/fixtures/nim"


def write_current_proof(tmp_path):
    responses = tmp_path / "mistral_model_responses"
    results = run_primary_roles(load_contracts(), FixtureSender(FIXTURES), reason=LIVE_REASON)
    artifacts = write_role_results(results, responses)
    report = tmp_path / "mistral_hosted_smoke.md"
    write_live_report(
        results,
        artifacts,
        report,
        commands={"offline": "offline", "replay": "replay", "live": "live"},
        runtime={
            "generated_at": "2026-12-03T00:00:00.000Z",
            "git_sha": "test-sha",
            "git_dirty": True,
            "python": "3.12.15",
            "platform": "unit-test",
            "dependencies": {"httpx": "0.28.1"},
        },
        offline_log="Offline checks passed; no hosted model procedure was invoked.",
        replay_log="Offline replay passed; five roles; zero hosted calls.",
    )
    return report, responses


def test_original_ultra_evidence_remains_verifiable():
    results = verify_hosted_smoke.verify(verify_hosted_smoke.REPORT, verify_hosted_smoke.RESPONSES)

    assert [results[role]["outcome"] for role in ROLE_NAMES] == [
        "passed",
        "passed",
        "passed",
        "passed",
        "failed",
    ]
    assert results["verify"]["requested_model"] == "nvidia/nemotron-3-ultra-550b-a55b"


def test_current_verify_evidence_verifies_from_explicit_paths(tmp_path):
    report, responses = write_current_proof(tmp_path)

    results = verify_hosted_smoke.verify(report, responses)

    assert [results[role]["outcome"] for role in ROLE_NAMES] == ["passed"] * 5
    assert results["verify"]["requested_model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"


def test_cli_accepts_explicit_current_paths(tmp_path):
    report, responses = write_current_proof(tmp_path)

    assert verify_hosted_smoke.main(["--report", str(report), "--responses", str(responses)]) == 0


def test_ultra_legacy_exception_does_not_follow_copied_artifacts(tmp_path):
    responses = tmp_path / "model_responses"
    shutil.copytree(verify_hosted_smoke.RESPONSES, responses)
    report = tmp_path / "hosted_smoke.md"
    shutil.copy2(verify_hosted_smoke.REPORT, report)

    with pytest.raises(AssertionError):
        verify_hosted_smoke.verify(report, responses)


def test_legacy_prompt_is_rejected_in_current_mistral_evidence(tmp_path):
    report, responses = write_current_proof(tmp_path)
    path = responses / "verify.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    value["request"]["body"]["messages"][0]["content"] = verify_hosted_smoke.ORIGINAL_LIVE_VERIFY_PROMPT
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    with pytest.raises(AssertionError):
        verify_hosted_smoke.verify(report, responses)
