import json
from pathlib import Path

from apps.api.nim_gateway.contracts import load_contracts
from apps.api.nim_gateway.evidence import artifact_sha256, write_live_report, write_role_results
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import FixtureSender

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"
SECRET = "evidence-unit-test-secret"


class LeakyFixtureSender:
    def send(self, request):
        response = FixtureSender(FIXTURES).send(request)
        response.body["provider_note"] = f"Bearer {SECRET}"
        response.headers["authorization"] = SECRET
        return response


def test_live_evidence_is_complete_hashed_and_secret_free(tmp_path):
    results = run_primary_roles(load_contracts(), LeakyFixtureSender(), secrets=(SECRET,), reason="live-test")
    artifacts = write_role_results(results, tmp_path / "mistral_model_responses", secrets=(SECRET,))

    assert set(artifacts) == {"embed", "rerank", "rewrite", "answer", "verify"}
    for role, path in artifacts.items():
        text = path.read_text(encoding="utf-8")
        assert SECRET not in text
        value = json.loads(text)
        assert value["role"] == role
        assert value["outcome"] == "passed"
        assert value["request"]["body"]
        assert "authorization" not in value["response_headers"]
        assert len(artifact_sha256(path)) == 64

    report = tmp_path / "mistral_hosted_smoke.md"
    write_live_report(
        results,
        artifacts,
        report,
        commands={
            "offline": "conda run -n cv python scripts/check.py",
            "replay": "python -m apps.api.smoke_models",
            "live": "python -m apps.api.smoke_models --live",
        },
        runtime={
            "generated_at": "2026-12-02T00:00:00Z",
            "git_sha": "df3a87b529abc78e2c7dc8918dda7f4421357531",
            "python": "3.12.15",
            "platform": "unit-test",
            "dependencies": {"httpx": "0.28.1"},
        },
        offline_log="Offline checks passed; no hosted model procedure was invoked.",
        replay_log="embed: passed\nrerank: passed\nrewrite: passed\nanswer: passed\nverify: passed",
        secrets=(SECRET,),
    )
    text = report.read_text(encoding="utf-8")
    assert SECRET not in text
    assert "Attempted primary calls: **5**" in text
    assert "mistralai/mistral-large-4-1t-a52b" in text
    assert "(mistral_model_responses/embed.json)" in text
    assert "| `mistral_model_responses/embed.json` |" in text
    assert "overview labels structured output supported" in text
    assert "declares neither `response_format` nor `json_schema`" in text
    assert "schema declares `reasoning_effort` default `high`" in text
    assert "omission is served as `none`" in text
    assert "array-to-object conversion" in text
    assert "Ultra structured output" not in text
    assert "nvidia/nemotron-3.5-super-vl-120b-a12b" in text
    assert "reasoning_effort" in text
    assert "Nano" in text and "early access" in text
    assert "not production configuration" in text
    assert "SHA-256" in text
