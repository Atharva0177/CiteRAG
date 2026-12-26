"""P5-T05 verifier-off driver tests — offline, zero hosted calls, zero infra.

The driver is thin live wiring around the production chat pipeline; the
offline-testable surface is the selection plan and the stub-label audit that
guarantees every verifier record in the corpus carries the ``verifier_off``
label before any artifact is written.
"""
from __future__ import annotations

from scripts import run_p5_t05_verifier_off as driver


def test_plan_offline_selects_all_100_gold_items():
    gold, items = driver.plan_offline()
    assert len(gold) == 100
    assert len(items) == 100
    ids = [str(item["id"]) for item in items]
    assert len(set(ids)) == 100
    assert {str(item["id"]) for item in gold} == set(ids)


def test_audit_stub_records_flags_unlabelled_verifier_records():
    records = [
        {
            "item_id": "a",
            "outcome": "answer",
            "verifier_records": [{"verifier_off": True, "mode": "eval-only", "claims": []}],
        },
        {
            "item_id": "b",
            "outcome": "answer",
            "verifier_records": [{"gateway_calls": 3, "claims": []}],
        },
        {"item_id": "c", "outcome": "refusal", "verifier_records": []},
    ]
    violations = driver.audit_stub_records(records)
    assert violations == ["b: unlabelled verifier record in verifier-off corpus"]


def test_audit_stub_records_passes_labelled_corpus():
    records = [
        {"item_id": "a", "outcome": "answer", "verifier_records": [{"verifier_off": True}]},
        {"item_id": "c", "outcome": "refusal", "verifier_records": []},
    ]
    assert driver.audit_stub_records(records) == []