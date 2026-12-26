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


def test_load_partial_keeps_only_completed_outcomes(tmp_path):
    # A crashed run's partial can hold failure rows (hosted outage); resume
    # must retry those, not skip them as "done".
    import json

    from scripts import run_p5_t05_verifier_off as mod

    partial = tmp_path / "corpus_partial.jsonl"
    rows = [
        {"item_id": "a", "outcome": "answer"},
        {"item_id": "b", "outcome": "refusal"},
        {"item_id": "c", "outcome": "failure", "error": "orchestration_error: HostedCallError"},
    ]
    partial.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    done = mod._load_partial(partial)
    assert set(done) == {"a", "b"}


def test_compact_partial_rewrites_with_kept_rows_only(tmp_path):
    import json

    from scripts import run_p5_t05_verifier_off as mod

    partial = tmp_path / "corpus_partial.jsonl"
    rows = [
        {"item_id": "a", "outcome": "answer"},
        {"item_id": "c", "outcome": "failure"},
        {"item_id": "b", "outcome": "refusal"},
    ]
    partial.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    done = mod._load_partial(partial)
    mod._compact_partial(partial, done)
    kept = [json.loads(line) for line in partial.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [r["item_id"] for r in kept] == ["a", "b"]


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