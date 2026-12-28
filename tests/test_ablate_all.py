"""P5-T05 ablation driver tests — offline, zero hosted calls, zero infra.

The verifier-off mode is evaluation-only: a stub that marks every claim
supported so the removal policy never fires. These tests pin the stub
contract, the policy isolation, and the patch/restore discipline that keeps
the production verifier mandatory outside evaluation.
"""
from __future__ import annotations

import csv
import io

from apps.api.schemas.answer import AnswerPayload, AnswerSentence
from apps.api.verifier.entailment import EntailmentDecision
from apps.api.verifier.policy import apply_removal_policy


def _claim(text: str, quote: str = "quoted passage") -> AnswerSentence:
    return AnswerSentence(text=text, type="claim", chunk_ids=("C1",), quote=quote)


def _payload(*sentences: AnswerSentence, abstain: bool = False) -> AnswerPayload:
    return AnswerPayload(
        abstain=abstain,
        abstain_reason=None if not abstain else "cannot answer",
        summary="Summary.",
        paragraphs=(sentences,) if sentences else (),
    )


def test_verifier_off_stub_supports_every_claim_without_gateway():
    from packages.eval.ablate_all import verifier_off_decision

    payload = _payload(
        _claim("First factual claim about revenue."),
        _claim("Second factual claim about headcount."),
    )
    decision = verifier_off_decision(payload)
    assert isinstance(decision, EntailmentDecision)
    assert decision.status == "ok"
    assert decision.gateway_calls == 0
    assert len(decision.entailments) == 2
    for entailment in decision.entailments:
        assert entailment.status == "supported"
        assert entailment.verdict == "supported"
        assert entailment.quote_ok is True
    assert decision.record.get("verifier_off") is True


def test_verifier_off_record_matches_production_consumer_schema():
    # chat_orchestrator._verdict_statuses reads records[-1]["claims"] as a
    # list of dicts with claim_index/verdict keys. The stub record must
    # satisfy that consumer or the live verifier-off run crashes at the
    # removal-policy step instead of measuring the ablation.
    from apps.api.services.chat_orchestrator import _verdict_statuses
    from packages.eval.ablate_all import verifier_off_decision

    payload = _payload(
        _claim("First factual claim."),
        _claim("Second factual claim."),
    )
    decision = verifier_off_decision(payload)
    statuses = _verdict_statuses((decision.record,))
    assert statuses == {0: "supported", 1: "supported"}
    # The isolation label must survive the schema fix.
    assert decision.record["verifier_off"] is True
    assert decision.record["mode"] == "eval-only"


def test_verifier_off_stub_never_triggers_removal():
    from packages.eval.ablate_all import verifier_off_decision

    payload = _payload(
        _claim("First factual claim."),
        AnswerSentence(text="However,", type="connective", chunk_ids=(), quote=None),
        _claim("Second factual claim."),
    )
    decision = verifier_off_decision(payload)
    policy = apply_removal_policy(payload, decision.entailments)
    assert policy.outcome == "answer"
    assert policy.removed_count == 0
    assert policy.display.partial_count == 0
    assert policy.all_removed is False
    assert policy.over_threshold is False


def test_verifier_off_stub_leaves_abstention_path_untouched():
    # Isolation: the stub only fabricates entailment verdicts; an abstaining
    # payload still refuses through the production policy path.
    from packages.eval.ablate_all import verifier_off_decision

    payload = _payload(abstain=True)
    decision = verifier_off_decision(payload)
    policy = apply_removal_policy(payload, decision.entailments)
    assert policy.outcome == "refusal"
    assert policy.refusal_reason == "cannot answer"


def test_verifier_off_patch_context_restores_production_verifier():
    import apps.api.services.regenerate as regenerate
    from packages.eval.ablate_all import verifier_off_patched

    original = regenerate.verify_entailment
    with verifier_off_patched():
        patched = regenerate.verify_entailment
        assert patched is not original
        payload = _payload(_claim("A claim."))
        decision = patched(payload, context_labels=["C1"], chunks_by_label={"C1": "text"})
        assert decision.status == "ok"
    assert regenerate.verify_entailment is original


def test_ablation_registry_names_the_four_p5_t05_ablations():
    from packages.eval.ablate_all import ABLATION_NAMES

    assert tuple(ABLATION_NAMES) == ("no_rerank", "no_hybrid", "single_parse", "verifier_off")


def test_metrics_csv_rows_have_stable_header_and_one_row_per_ablation():
    from packages.eval.ablate_all import CSV_COLUMNS, metrics_csv_rows

    results = {
        "baseline": {"recall_at_k": 1.0, "mrr": 0.98, "correctness": 0.92},
        "no_rerank": {"recall_at_k": 1.0, "mrr": 0.94, "correctness": None},
    }
    text = metrics_csv_rows(results)
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["ablation", *CSV_COLUMNS]
    assert rows[1][0] == "baseline"
    assert rows[2] == ["no_rerank", "1.0", "0.94", ""]