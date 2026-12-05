"""Generate deterministic synthetic P0 fixtures; never used by routine tests."""

import json
from pathlib import Path

import yaml

from apps.api.nim_gateway.contracts import ROLE_NAMES, load_contracts
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests/fixtures/nim"
ANSWER = {
    "abstain": False,
    "abstain_reason": None,
    "summary": "A GPU accelerates parallel math.",
    "paragraphs": [
        [
            {
                "text": "A GPU accelerates parallel math.",
                "type": "claim",
                "chunk_ids": ["C1"],
                "quote": "A GPU accelerates parallel math.",
            }
        ]
    ],
}
VERDICTS = {
    "results": [
        {"claim_index": 0, "verdict": "supported", "reason": "The context states this directly."},
        {"claim_index": 1, "verdict": "unsupported", "reason": "The context makes no storage claim."},
    ]
}


def chat_body(model, content, *, reasoning=False):
    message = {"role": "assistant", "content": content}
    usage = {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}
    if reasoning:
        message["reasoning_content"] = "Synthetic verifier reasoning; not an instruction."
        usage["completion_tokens_details"] = {"reasoning_tokens": 4}
    return {
        "model": model,
        "choices": [{"finish_reason": "stop", "message": message}],
        "usage": usage,
    }


def main():
    requests = build_smoke_requests(load_contracts())
    responses = {
        "embed": {
            "model": requests["embed"].model,
            "data": [{"object": "embedding", "index": 0, "embedding": [0.25, -0.5]}],
            "usage": {"prompt_tokens": 4, "total_tokens": 4},
        },
        "rerank": {
            "model": requests["rerank"].model,
            "rankings": [{"index": 0, "logit": 3.25}, {"index": 1, "logit": -0.75}],
        },
        "rewrite": chat_body(requests["rewrite"].model, "Why does a GPU make matrix work faster?"),
        "answer": chat_body(requests["answer"].model, json.dumps(ANSWER, separators=(",", ":"))),
        "verify": chat_body(
            requests["verify"].model, json.dumps(VERDICTS, separators=(",", ":")), reasoning=True
        ),
    }
    manifest = {"schema_version": 1, "fixtures": {}}
    for role in ROLE_NAMES:
        request = requests[role]
        fixture = {
            "schema_version": 1,
            "role": role,
            "request": {"model": request.model, "method": request.method, "url": request.url, "body": request.body},
            "response": {
                "status_code": 200,
                "headers": {"content-type": "application/json", "x-request-id": f"fixture-{role}"},
                "body": responses[role],
            },
        }
        filename = f"{role}.json"
        (FIXTURES / filename).write_text(
            json.dumps(fixture, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
        )
        manifest["fixtures"][role] = filename
    (FIXTURES / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
