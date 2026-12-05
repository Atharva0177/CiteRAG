import json
from pathlib import Path

import yaml

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.roles import validate_response
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"


def test_five_synthetic_fixtures_match_builders_and_validators():
    manifest = yaml.safe_load((FIXTURES / "manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert set(manifest["fixtures"]) == set(ROLE_NAMES)
    requests = build_smoke_requests(load_contracts())

    for role in ROLE_NAMES:
        raw = json.loads((FIXTURES / manifest["fixtures"][role]).read_text(encoding="utf-8"))
        expected = requests[role]
        assert raw["schema_version"] == 1
        assert raw["role"] == role
        assert raw["request"] == {
            "model": expected.model,
            "method": expected.method,
            "url": expected.url,
            "body": expected.body,
        }
        assert raw["response"]["status_code"] == 200
        validated = validate_response(role, raw["response"]["body"])
        if role == "embed":
            assert validated.data["dimensions"] == 2
        elif role == "rerank":
            assert len(validated.data["rankings"]) == 2
        elif role == "answer":
            assert validated.data["answer"]["abstain"] is False
        elif role == "verify":
            assert len(validated.data["results"]) == 2
        else:
            assert validated.data["text"]
