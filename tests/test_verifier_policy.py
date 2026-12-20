"""P4-T05: removal, partial-badge, refusal, and one-time regeneration policy.

FR-VER-4 / D-F08 removal policy, table-driven:

- unsupported/unavailable claims are removed from the displayed answer;
  partial claims stay with a visible badge; removals are audited;
- if every factual claim is removed → clear refusal (no factual summary,
  no connective-only explanation left behind);
- if more than 30% (strictly, integer math) were removed → regenerate
  ONCE with the stricter prompt and apply the same structural/quote/
  entailment checks; the second attempt is never regenerated again;
- the summary is composed only from claims surviving final verification;
- pipeline-level failures (answer generation, verifier) surface honestly
  as a failure state — nothing unverifiable displays.

Zero hosted calls: scripted gateways raise on any call beyond the budget,
which is what proves the one-regeneration bound.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from apps.api.nim_gateway.resilience import CallResult
from apps.api.schemas.answer import AnswerPayload, validate_answer_payload
from apps.api.services.regenerate import generate_verified_answer
from apps.api.verifier.entailment import ClaimEntailment
from apps.api.verifier.policy import apply_removal_policy

TEXT_A = "The Atlas Sensor Hub supports up to 32 registered sensor channels."
TEXT_B = "The buffer retains up to 30 days of data at the default sampling interval."
QUOTE_A = TEXT_A
QUOTE_B = "The buffer retains up to 30 days of data at the default sampling interval"
CHUNKS = [("C1", TEXT_A), ("C2", TEXT_B)]
LABELS = ["C1", "C2"]
BY_LABEL = {"C1": TEXT_A, "C2": TEXT_B}


def fixed_clock() -> datetime:
    return datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


class ScriptedGateway:
    def __init__(self, results: list[CallResult]) -> None:
        self._results = list(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, role: str, body: dict[str, Any]) -> CallResult:
        if not self._results:
            raise AssertionError(
                f"unexpected extra gateway call beyond scripted budget (role {role!r})"
            )
        self.calls.append((role, body))
        return self._results.pop(0)


def chat_result(content: str | None, *, ok: bool = True, error: dict | None = None,
                fallback: dict | None = None) -> CallResult:
    body = {"choices": [{"message": {"content": content}}]} if content is not None else {"choices": []}
    return CallResult(
        ok=ok,
        status_code=200 if ok else 504,
        body=body,
        attempts=1,
        cache_hit=False,
        latency_ms=10.0,
        error=error,
        fallback=fallback,
    )


def claim_specs(n: int) -> list[dict]:
    """n valid claim sentences alternating verbatim quotes across C1/C2."""
    specs = []
    for i in range(n):
        cite_a = i % 2 == 0
        specs.append({
            "text": f"Claim number {i} about the hub.",
            "chunk_ids": ["C1"] if cite_a else ["C2"],
            "quote": QUOTE_A if cite_a else QUOTE_B,
        })
    return specs


def answer_json(specs: list[dict], *, summary: str = "original summary") -> str:
    return json.dumps({
        "abstain": False,
        "abstain_reason": None,
        "summary": summary,
        "paragraphs": [[
            {"text": s["text"], "type": "claim", "chunk_ids": s["chunk_ids"], "quote": s["quote"]}
            for s in specs
        ]],
    })


def verify_json(n: int, *, unsupported=(), partial=()) -> str:
    results = []
    for i in range(n):
        if i in unsupported:
            verdict, reason = "unsupported", f"verifier note: claim {i} contradicts context"
        elif i in partial:
            verdict, reason = "partial", f"verifier note: claim {i} overstates context"
        else:
            verdict, reason = "supported", f"verifier note: claim {i} matches context"
        results.append({"claim_index": i, "verdict": verdict, "reason": reason})
    return json.dumps({"results": results})


def payload_from_specs(specs: list[dict]) -> AnswerPayload:
    return validate_answer_payload(json.loads(answer_json(specs)))


def entailment_entry(index: int, status: str) -> ClaimEntailment:
    verdict = None if status == "unavailable" else status
    return ClaimEntailment(
        claim_index=index,
        stage="entailment",
        quote_ok=True,  # quote stage passed; removal comes from the verdict/failure
        quote_reason=None,
        verdict=verdict,
        reason=(
            "matches context" if verdict == "supported"
            else "overstates context" if verdict == "partial"
            else "contradicts context" if status == "unsupported"
            else "verifier unavailable"
        ),
        status=status,
    )


def policy_for(n: int, statuses: dict[int, str]) -> Any:
    payload = payload_from_specs(claim_specs(n))
    entries = tuple(entailment_entry(i, statuses.get(i, "supported")) for i in range(n))
    return apply_removal_policy(payload, entries)


# -- policy: removal, badges, audit -------------------------------------------


def test_partial_claims_stay_with_visible_badge():
    decision = policy_for(3, {1: "partial"})
    assert decision.outcome == "answer"
    assert decision.display.removed == ()
    sentences = [s for para in decision.display.paragraphs for s in para]
    assert [s.badge for s in sentences] == [None, "partial", None]
    assert all(s.type == "claim" for s in sentences)


def test_unsupported_claims_are_removed_and_audited():
    decision = policy_for(3, {0: "unsupported", 2: "unsupported"})
    assert decision.outcome == "answer"
    assert decision.total_claims == 3
    assert decision.removed_count == 2
    removed = decision.display.removed
    assert [r.claim_index for r in removed] == [0, 2]
    assert all(r.status == "unsupported" for r in removed)
    assert all("contradicts context" in (r.reason or "") for r in removed)
    assert all("Claim number" in r.text for r in removed)  # audit keeps claim text
    kept = [s.text for para in decision.display.paragraphs for s in para]
    assert kept == ["Claim number 1 about the hub."]


def test_unavailable_claims_fail_closed_as_removed():
    decision = policy_for(2, {0: "unavailable", 1: "supported"})
    assert decision.removed_count == 1
    assert decision.display.removed[0].status == "unavailable"
    assert decision.outcome == "answer"


def test_empty_paragraphs_are_dropped_connectives_survive():
    payload = validate_answer_payload(json.loads(json.dumps({
        "abstain": False, "abstain_reason": None, "summary": "s",
        "paragraphs": [
            [
                {"text": "Claim zero.", "type": "claim", "chunk_ids": ["C1"], "quote": QUOTE_A},
                {"text": "In other words.", "type": "connective", "chunk_ids": [], "quote": None},
            ],
            [
                {"text": "Claim one.", "type": "claim", "chunk_ids": ["C2"], "quote": QUOTE_B},
            ],
            [
                {"text": "Claim two.", "type": "claim", "chunk_ids": ["C1"], "quote": QUOTE_A},
            ],
        ],
    })))
    entries = (
        entailment_entry(0, "unsupported"),
        entailment_entry(1, "unsupported"),
        entailment_entry(2, "supported"),
    )
    decision = apply_removal_policy(payload, entries)
    # paragraph 1 held only a removed claim -> dropped; paragraph 0 keeps its
    # connective (factual connectives never carry facts and are never removed);
    # paragraph 2 keeps its supported claim. Original paragraph indices survive
    # (0 and 2 present, 1 gone).
    assert len(decision.display.paragraphs) == 2
    kinds = [[s.type for s in paragraph] for paragraph in decision.display.paragraphs]
    assert kinds == [["connective"], ["claim"]]
    assert {s.paragraph_index for s in decision.display.paragraphs[0]} == {0}
    assert {s.paragraph_index for s in decision.display.paragraphs[1]} == {2}
    assert [r.claim_index for r in decision.display.removed] == [0, 1]


# -- policy: the 30% boundary, table-driven ------------------------------------


@pytest.mark.parametrize(
    ("n", "removed", "over"),
    [
        (10, 0, False),
        (10, 3, False),   # exactly 30% -> NOT over threshold
        (10, 4, True),    # 40%
        (3, 1, True),     # 33.3%
        (3, 0, False),
        (7, 2, False),    # 28.6%
        (7, 3, True),     # 42.9%
    ],
)
def test_thirty_percent_boundary_is_strict(n, removed, over):
    statuses = {i: "unsupported" for i in range(removed)}
    decision = policy_for(n, statuses)
    assert decision.removed_count == removed
    assert decision.over_threshold is over
    # all-removed flag stays independent of the ratio
    assert decision.all_removed is (removed == n and n > 0)


def test_summary_recomposed_only_from_surviving_claims():
    specs = claim_specs(3)
    # payload summary is model prose; removals make it untrusted
    decision = policy_for(3, {1: "unsupported"})
    kept = [s["text"] for i, s in enumerate(specs) if i != 1]
    assert decision.display.summary == " ".join(kept)
    # no removals -> the model summary is kept (all claims survived)
    intact = policy_for(3, {})
    assert intact.display.summary == "original summary"


def test_abstain_payload_is_a_refusal_with_the_model_reason():
    payload = validate_answer_payload(json.loads(json.dumps({
        "abstain": True,
        "abstain_reason": "the context does not cover this question",
        "summary": "",
        "paragraphs": [],
    })))
    decision = apply_removal_policy(payload, ())
    assert decision.outcome == "refusal"
    assert decision.refusal_reason == "the context does not cover this question"
    assert decision.display.summary is None
    assert decision.display.paragraphs == ()


def test_zero_claims_non_abstain_is_a_refusal():
    payload = validate_answer_payload(json.loads(json.dumps({
        "abstain": False, "abstain_reason": None, "summary": "no facts here",
        "paragraphs": [[
            {"text": "Some connective.", "type": "connective", "chunk_ids": [], "quote": None},
        ]],
    })))
    decision = apply_removal_policy(payload, ())
    assert decision.outcome == "refusal"
    assert "no verifiable factual claims" in decision.refusal_reason


# -- pipeline: happy path, refusal, regeneration -------------------------------


def test_pipeline_clean_answer_makes_two_calls_no_regeneration():
    specs = claim_specs(3)
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(verify_json(3)),
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "answer"
    assert result.regenerations == 0
    assert result.error is None
    assert [role for role, _ in gateway.calls] == ["answer", "verify"]
    assert result.display.summary == "original summary"
    assert result.display.refused is False
    # P4-T08 item 083: attempt audit carries the answer-call finish metadata.
    answer_call = result.audit["attempts"][0]["answer_calls"][0]
    assert answer_call["phase"] == "initial"
    assert answer_call["finish_reason"] is None
    assert answer_call["output_chars"] == len(answer_json(specs))


def test_all_removed_is_a_refusal_without_regeneration():
    specs = claim_specs(4)
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(verify_json(4, unsupported=(0, 1, 2, 3))),
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "refusal"
    assert result.regenerations == 0  # refusal takes precedence; budget proves no regen
    assert len(gateway.calls) == 2
    assert result.refusal_reason
    assert result.display.summary is None
    assert result.display.paragraphs == ()  # no factual summary, no connective-only text
    assert len(result.display.removed) == 4  # removal audit preserved


def test_over_thirty_percent_regenerates_once_with_strict_prompt():
    specs = claim_specs(4)
    strict_template = _strict_prompt_template()
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(verify_json(4, unsupported=(0, 1))),  # 50% removed
        chat_result(answer_json(claim_specs(4), summary="strict summary")),
        chat_result(verify_json(4)),  # clean second attempt
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "answer"
    assert result.regenerations == 1
    assert len(gateway.calls) == 4
    # second answer call carries the strict prompt + strict response_format name
    second_answer_body = gateway.calls[2][1]
    assert second_answer_body["messages"][0]["content"] == strict_template
    assert second_answer_body["response_format"]["json_schema"]["name"] == "answer_strict_v1"
    assert result.display.summary == "strict summary"
    assert [a["attempt"] for a in result.audit["attempts"]] == [1, 2]
    assert result.audit["attempts"][0]["removed_count"] == 2
    assert result.audit["attempts"][1]["over_threshold"] is False


def test_second_attempt_over_threshold_is_not_regenerated_again():
    specs = claim_specs(4)
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(verify_json(4, unsupported=(0, 1))),
        chat_result(answer_json(claim_specs(4))),
        chat_result(verify_json(4, unsupported=(2, 3))),  # 50% again
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    # bounded to one regeneration: no third attempt happened (budget would raise)
    assert len(gateway.calls) == 4
    assert result.regenerations == 1
    assert result.outcome == "answer"  # two survivors display, policy applied
    assert result.display.removed_count == 2


def test_regeneration_generation_failure_is_honest_failure():
    specs = claim_specs(4)
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(verify_json(4, unsupported=(0, 1))),
        chat_result('{"abstain": false, "summary": "trunc'),  # syntax error
        chat_result('{"abstain": false, "extra": 1, "abstain_reason": null, "summary": "x", "paragraphs": []}'),
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "failure"
    assert result.display is None
    assert result.regenerations == 1
    assert result.error  # honest error state
    assert len(gateway.calls) == 4


def test_verifier_unavailable_is_a_failure_not_a_display():
    specs = claim_specs(2)
    gateway = ScriptedGateway([
        chat_result(answer_json(specs)),
        chat_result(None, ok=False, error={"kind": "timeout", "message": "upstream timeout"}),
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "failure"
    assert result.display is None
    assert result.regenerations == 0
    assert result.error


def test_answer_generation_failure_never_reaches_verification():
    gateway = ScriptedGateway([
        chat_result('{"abstain": false, "summary": "trunc'),
        chat_result('{"abstain": false, "extra": 1, "abstain_reason": null, "summary": "x", "paragraphs": []}'),
    ])
    result = generate_verified_answer(
        "question", CHUNKS, gateway=gateway, clock=fixed_clock
    )
    assert result.outcome == "failure"
    assert [role for role, _ in gateway.calls] == ["answer", "answer"]  # repair spent, no verify
    assert result.audit["attempts"][0]["verifier_status"] is None
    assert result.error


def test_no_gateway_is_a_failure_with_zero_calls():
    result = generate_verified_answer("question", CHUNKS, gateway=None, clock=fixed_clock)
    assert result.outcome == "failure"
    assert result.error == "no_gateway"
    assert result.regenerations == 0


# -- audit: redaction + determinism ---------------------------------------------


def test_audit_redacts_secrets_and_is_deterministic():
    secret = "SECRET-POLICY-42"
    specs = claim_specs(4)
    # 1 of 4 removed = 25%: below the 30% threshold, so no regeneration —
    # the scripted budget stays at exactly two calls.
    bad = verify_json(4, unsupported=(1,)).replace(
        "verifier note: claim 1 contradicts context",
        f"verifier note leaked {secret}",
    )
    kwargs = dict(clock=fixed_clock, secrets=(secret,))
    gw_a = ScriptedGateway([chat_result(answer_json(specs)), chat_result(bad)])
    gw_b = ScriptedGateway([chat_result(answer_json(specs)), chat_result(bad)])
    result_a = generate_verified_answer("question", CHUNKS, gateway=gw_a, **kwargs)
    result_b = generate_verified_answer("question", CHUNKS, gateway=gw_b, **kwargs)
    dumped_a = json.dumps(result_a.audit, sort_keys=True)
    dumped_b = json.dumps(result_b.audit, sort_keys=True)
    assert dumped_a == dumped_b
    assert secret not in dumped_a
    assert "[REDACTED]" in dumped_a
    assert result_a.audit["created_at"] == "2026-12-18T12:00:00.000Z"


def _strict_prompt_template() -> str:
    from apps.api.services.answer import DEFAULT_STRICT_PROMPT_PATH, load_answer_prompt

    return load_answer_prompt(DEFAULT_STRICT_PROMPT_PATH).template