"""P4-T08 RED tests: answer-corpus selection, recording, and artifact writing.

The runner is offline-testable by construction: selection, record assembly,
and artifact writing are pure functions over injected data. Only the live
``chat`` callable touches the hosted gateway, and tests inject a fake.
"""
from __future__ import annotations

import json

import pytest

from packages.eval.run_answer_draft import (
    _refusal_mechanism,
    build_record,
    main,
    removed_claim_lines,
    run_corpus,
    select_corpus_items,
)


def gold_item(
    item_id: str,
    category: str = "factoid",
    *,
    review: str = "second_pass_approved",
    answerable: str = "answerable",
    language: str = "en",
) -> dict:
    return {
        "id": item_id,
        "dataset": "draft_v1",
        "question": f"Question {item_id}?",
        "language": language,
        "category": category,
        "collection": "owner-docs",
        "document_scope": [1],
        "expected_answer": "expected answer",
        "expected_sources": [
            {"document_id": 1, "page_no": 1, "block_ids": [9],
             "chunk_ids": ["chunk-0000"], "quote": "gold quote"}
        ],
        "answerability": {"page": answerable, "chunk": answerable},
        "review": {"status": review, "notes": ""},
    }


def synthetic_pool() -> list[dict]:
    """Mirrors draft_v1 composition: 35/25/15/10 answerable + 15 unanswerable."""
    items: list[dict] = []
    n = 0
    for category, count in (
        ("factoid", 35), ("table", 25), ("multi_passage", 15), ("cross_document", 10),
    ):
        for _ in range(count):
            n += 1
            items.append(gold_item(f"gold-draft-v1-{n:03d}", category))
    for _ in range(15):
        n += 1
        items.append(
            gold_item(f"gold-draft-v1-{n:03d}", "unanswerable",
                      answerable="unanswerable")
        )
    return items


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_select_stratified_largest_remainder_counts():
    selection = select_corpus_items(synthetic_pool(), n_answers=30,
                                    n_refusal_candidates=6)
    answers = selection["answers"]
    assert len(answers) == 30
    counts: dict[str, int] = {}
    for item in answers:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    # 35/85*30=12.35, 25/85*30=8.82, 15/85*30=5.29, 10/85*30=3.53
    # floors 12/8/5/3 = 28; largest remainders: table (.82), cross (.53)
    assert counts == {"factoid": 12, "table": 9, "multi_passage": 5,
                      "cross_document": 4}


def test_select_is_deterministic_and_duplicate_free():
    pool = synthetic_pool()
    first = select_corpus_items(pool, n_answers=30, n_refusal_candidates=6)
    second = select_corpus_items(pool, n_answers=30, n_refusal_candidates=6)
    assert [i["id"] for i in first["answers"]] == [i["id"] for i in second["answers"]]
    ids = [i["id"] for i in first["answers"]]
    assert len(ids) == len(set(ids))


def test_select_prefers_approved_review_then_item_id():
    pool = [
        gold_item("gold-draft-v1-010", "factoid", review="first_pass"),
        gold_item("gold-draft-v1-002", "factoid", review="second_pass_approved"),
        gold_item("gold-draft-v1-007", "factoid", review="first_pass"),
    ]
    selection = select_corpus_items(pool, n_answers=3, n_refusal_candidates=0)
    assert [i["id"] for i in selection["answers"]] == [
        "gold-draft-v1-002", "gold-draft-v1-007", "gold-draft-v1-010",
    ]


def test_select_raises_when_answer_pool_too_small():
    pool = [gold_item("gold-draft-v1-001", "factoid")]
    with pytest.raises(ValueError, match="pool"):
        select_corpus_items(pool, n_answers=5, n_refusal_candidates=0)


def test_select_refusal_candidates_come_from_unanswerable_pool():
    selection = select_corpus_items(synthetic_pool(), n_answers=2,
                                    n_refusal_candidates=3)
    candidates = selection["refusal_candidates"]
    assert len(candidates) == 3
    assert all(i["category"] == "unanswerable" for i in candidates)
    answer_ids = {i["id"] for i in selection["answers"]}
    assert not answer_ids & {i["id"] for i in candidates}


# ---------------------------------------------------------------------------
# Record building
# ---------------------------------------------------------------------------


def fake_message(row_id: int = 11, *, answer: bool = True) -> object:
    class Msg:
        id = row_id
        answer_json = (
            {
                "outcome": "answer",
                "summary": "summary",
                "paragraphs": [[{
                    "text": "Claim sentence.", "type": "claim", "badge": "verified",
                    "chunk_ids": ["C1"], "quote": "quote", "claim_index": 0,
                }]],
                "citations": [{
                    "claim_index": 0, "verdict": "supported", "chunk_id": "C1",
                    "document_id": 1, "match": "single_block", "quote": "quote",
                    "page_start": 1, "page_end": 1, "blocks": [],
                }],
            }
            if answer
            else None
        )
        verifier_json = [{"status": "ok", "claims": [
            {"claim_index": 0, "text": "Claim sentence.", "quote_ok": True,
             "verdict": "supported", "reason": "r", "status": "supported"},
        ]}]
        trace_json = {
            "outcome": "answer" if answer else "refusal",
            "trace_id": "t" * 32,
            "context": {"labels": {"C1": "chunk-0000"}},
            "pipeline": {"regenerations": 0, "attempts": [
                {"attempt": 1, "outcome": "answer" if answer else "refusal",
                 "total_claims": 1, "removed_count": 0, "removed": []},
            ]},
            "gateway_calls": {"total": 4},
        }

    return Msg()


def test_build_record_answer_outcome():
    item = gold_item("gold-draft-v1-001")
    terminal = {
        "event": "answer",
        "data": {"trace_id": "t" * 32, "message_id": 11, "summary": "summary",
                 "paragraphs": [], "citations": []},
    }
    record = build_record(
        item,
        terminal=terminal,
        assistant_message=fake_message(),
        collection_id=1,
        conversation_id=2,
        config_hash="c" * 64,
        git_sha="s" * 40,
        created_at="2026-12-19T00:00:00.000Z",
    )
    assert record["item_id"] == "gold-draft-v1-001"
    assert record["outcome"] == "answer"
    assert record["answer_json"]["summary"] == "summary"
    assert record["verifier_records"][0]["status"] == "ok"
    assert record["trace"]["context"]["labels"] == {"C1": "chunk-0000"}
    assert record["gold"]["expected_sources"][0]["chunk_ids"] == ["chunk-0000"]
    assert record["gold"]["review_status"] == "second_pass_approved"
    assert record["config_hash"] == "c" * 64
    assert record["git_sha"] == "s" * 40
    assert record["task"] == "P4-T08"


def test_build_record_refusal_outcome():
    item = gold_item("gold-draft-v1-053", "unanswerable", answerable="unanswerable")
    terminal = {
        "event": "refusal",
        "data": {"trace_id": "t" * 32, "message_id": 12,
                 "reason": "The verified context does not support a grounded answer."},
    }
    record = build_record(
        item,
        terminal=terminal,
        assistant_message=fake_message(12, answer=False),
        collection_id=1,
        conversation_id=2,
        config_hash="c" * 64,
        git_sha="s" * 40,
        created_at="2026-12-19T00:00:00.000Z",
    )
    assert record["outcome"] == "refusal"
    assert record["refusal_reason"].startswith("The verified context")
    assert record["answer_json"] is None


# ---------------------------------------------------------------------------
# Removed-claim extraction
# ---------------------------------------------------------------------------


def test_removed_claim_lines_carry_verdict_reason_and_final_association():
    record = gold_record_with_removed()
    lines = removed_claim_lines(record)
    assert len(lines) == 2
    first = lines[0]
    assert first["item_id"] == "gold-draft-v1-001"
    assert first["attempt"] == 1
    assert first["claim_index"] == 1
    assert first["status"] == "unsupported"
    assert first["reason"] == "contradicts context"
    assert first["regenerated"] is True  # a second attempt ran
    assert first["appears_in_final"] is False
    # The second removed claim's text IS displayed -> honest flag, audit catches it.
    assert lines[1]["appears_in_final"] is True


def gold_record_with_removed() -> dict:
    record = build_record(
        gold_item("gold-draft-v1-001"),
        terminal={"event": "answer", "data": {"trace_id": "t" * 32, "message_id": 11}},
        assistant_message=fake_message(),
        collection_id=1,
        conversation_id=2,
        config_hash="c" * 64,
        git_sha="s" * 40,
        created_at="2026-12-19T00:00:00.000Z",
    )
    record["trace"]["pipeline"]["regenerations"] = 1
    record["trace"]["pipeline"]["attempts"] = [
        {
            "attempt": 1,
            "outcome": "answer",
            "removed": [
                {"claim_index": 1, "text": "Removed claim one.",
                 "status": "unsupported", "reason": "contradicts context",
                 "chunk_ids": ["C2"]},
                {"claim_index": 2, "text": "Claim sentence.",
                 "status": "failed", "reason": "quote failed",
                 "chunk_ids": ["C1"]},
            ],
        },
        {"attempt": 2, "outcome": "answer", "removed": []},
    ]
    # fake_message display contains "Claim sentence." -> second removed claim's
    # text appears in the final output.
    return record


# ---------------------------------------------------------------------------
# run_corpus artifact writing
# ---------------------------------------------------------------------------


def test_run_corpus_writes_all_artifacts(tmp_path):
    def fake_chat(item: dict) -> dict:
        if item["category"] == "unanswerable":
            record = build_record(
                item,
                terminal={"event": "refusal",
                          "data": {"trace_id": "t" * 32, "message_id": 9,
                                   "reason": "no grounding"}},
                assistant_message=fake_message(9, answer=False),
                collection_id=1,
                conversation_id=2,
                config_hash="c" * 64,
                git_sha="s" * 40,
                created_at="2026-12-19T00:00:00.000Z",
            )
            record["trace"]["pipeline"] = None  # refusal before pipeline
            return record
        return build_record(
            item,
            terminal={"event": "answer", "data": {"trace_id": "t" * 32,
                                                  "message_id": 11}},
            assistant_message=fake_message(),
            collection_id=1,
            conversation_id=2,
            config_hash="c" * 64,
            git_sha="s" * 40,
            created_at="2026-12-19T00:00:00.000Z",
        )

    items = [
        gold_item("gold-draft-v1-001", "factoid"),
        gold_item("gold-draft-v1-002", "table"),
        gold_item("gold-draft-v1-053", "unanswerable", answerable="unanswerable"),
    ]
    summary = run_corpus(
        items, fake_chat, out_dir=tmp_path,
        config_hash="c" * 64, git_sha="s" * 40,
    )
    assert summary["counts"]["records"] == 3
    assert summary["counts"]["answers"] == 2
    assert summary["counts"]["refusals"] == 1
    assert summary["violations"] == []

    answers_dir = tmp_path / "answers"
    assert sorted(p.name for p in answers_dir.iterdir()) == [
        "gold-draft-v1-001.json", "gold-draft-v1-002.json", "gold-draft-v1-053.json",
    ]
    corpus_lines = (tmp_path / "corpus.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(corpus_lines) == 3
    for line in corpus_lines:
        json.loads(line)  # every line is valid JSON

    metrics = json.loads((tmp_path / "draft_metrics.json").read_text(encoding="utf-8"))
    assert metrics["citation_precision"]["displayed"] == 2
    assert (tmp_path / "answer_corpus.md").exists()
    assert (tmp_path / "refusals.md").exists()
    assert (tmp_path / "removed_claims.jsonl").exists()


def test_run_corpus_surfaces_audit_violations(tmp_path):
    def bad_chat(item: dict) -> dict:
        record = build_record(
            item,
            terminal={"event": "answer", "data": {"trace_id": "t" * 32,
                                                  "message_id": 11}},
            assistant_message=fake_message(),
            collection_id=1,
            conversation_id=2,
            config_hash="c" * 64,
            git_sha="s" * 40,
            created_at="2026-12-19T00:00:00.000Z",
        )
        record["verifier_records"][0]["claims"][0]["verdict"] = "unsupported"
        record["verifier_records"][0]["claims"][0]["status"] = "unsupported"
        record["answer_json"]["citations"][0]["verdict"] = "unsupported"
        return record

    summary = run_corpus(
        [gold_item("gold-draft-v1-001")], bad_chat, out_dir=tmp_path,
        config_hash="c" * 64, git_sha="s" * 40,
    )
    assert summary["violations"]
    assert any(v["violation"] == "unsupported_displayed" for v in summary["violations"])


# ---------------------------------------------------------------------------
# Refusal mechanism classification (live corpus found mislabels: a refusal
# with zero verified claims is the answerer's own abstain=true, not a
# removal-policy refusal)
# ---------------------------------------------------------------------------


def refusal_record(*, pipeline: dict | None) -> dict:
    record = build_record(
        gold_item("gold-draft-v1-053", "unanswerable", answerable="unanswerable"),
        terminal={"event": "refusal",
                  "data": {"trace_id": "t" * 32, "message_id": 12,
                           "reason": "The context does not support a grounded answer."}},
        assistant_message=fake_message(12, answer=False),
        collection_id=1,
        conversation_id=2,
        config_hash="c" * 64,
        git_sha="s" * 40,
        created_at="2026-12-19T00:00:00.000Z",
    )
    record["trace"]["pipeline"] = pipeline
    return record


def test_refusal_mechanism_retrieval_abstention():
    record = refusal_record(pipeline=None)
    assert _refusal_mechanism(record).startswith("retrieval abstention")


def test_refusal_mechanism_all_removed_is_model_insufficiency():
    record = refusal_record(pipeline={"regenerations": 0, "attempts": [
        {"attempt": 1, "outcome": "refusal", "total_claims": 1, "removed_count": 1,
         "all_removed": True, "removed": []},
    ]})
    assert "all claims removed" in _refusal_mechanism(record)
    assert "model insufficiency" in _refusal_mechanism(record)


def test_refusal_mechanism_zero_claims_is_model_abstention():
    # The live corpus's six abstain refusals: the answer payload carried
    # abstain=true with zero claims, so nothing ever reached the verifier.
    record = refusal_record(pipeline={"regenerations": 0, "attempts": [
        {"attempt": 1, "outcome": "refusal", "total_claims": 0, "removed_count": 0,
         "all_removed": False, "removed": []},
    ]})
    assert "model abstention" in _refusal_mechanism(record)
    assert "removal-policy" not in _refusal_mechanism(record)


def test_refusal_mechanism_fallback_is_removal_policy():
    record = refusal_record(pipeline={"regenerations": 1, "attempts": [
        {"attempt": 1, "outcome": "refusal", "total_claims": 2, "removed_count": 1,
         "all_removed": False, "removed": []},
        {"attempt": 2, "outcome": "refusal", "total_claims": 2, "removed_count": 2,
         "all_removed": False, "removed": []},
    ]})
    assert _refusal_mechanism(record) == "removal-policy refusal"


# ---------------------------------------------------------------------------
# Quota-free report re-render
# ---------------------------------------------------------------------------


def test_re_render_rebuilds_reports_from_corpus_jsonl(tmp_path):
    refusal = refusal_record(pipeline={"regenerations": 0, "attempts": [
        {"attempt": 1, "outcome": "refusal", "total_claims": 0, "removed_count": 0,
         "all_removed": False, "removed": []},
    ]})
    answer = build_record(
        gold_item("gold-draft-v1-001"),
        terminal={"event": "answer", "data": {"trace_id": "t" * 32, "message_id": 11}},
        assistant_message=fake_message(),
        collection_id=1,
        conversation_id=2,
        config_hash="c" * 64,
        git_sha="s" * 40,
        created_at="2026-12-19T00:00:00.000Z",
    )
    (tmp_path / "corpus.jsonl").write_text(
        "\n".join(
            json.dumps(r, ensure_ascii=False, sort_keys=True) for r in (answer, refusal)
        ) + "\n",
        encoding="utf-8",
    )
    rc = main(["--re-render", "--out-dir", str(tmp_path)])
    assert rc == 0
    refusals_md = (tmp_path / "refusals.md").read_text(encoding="utf-8")
    assert "model abstention" in refusals_md
    metrics = json.loads((tmp_path / "draft_metrics.json").read_text(encoding="utf-8"))
    assert metrics["counts"]["records"] == 2
    # Re-render never touches the network and needs no --live/--collection-id.


def test_re_render_without_corpus_fails(tmp_path):
    assert main(["--re-render", "--out-dir", str(tmp_path)]) == 2