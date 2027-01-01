"""Unit tests for the P6-T07 live citation-gate driver.

Pure-function coverage only — the live wiring (stream_chat, repository,
hosted-call guard) is exercised by the real run, never by these tests.
"""
from __future__ import annotations

import json

from packages.eval.run_p6_t07_gate import extract_record, split_gold, write_jsonl


def gold_item(item_id: str = "gold-final-v1-001", *, answerable: bool = True) -> dict:
    return {
        "id": item_id,
        "question": "a question",
        "answerability": {"chunk": "answerable" if answerable else "unanswerable"},
        "expected_sources": [
            {"document_id": 1, "page_no": 1, "block_ids": [5], "quote": "q"}
        ],
        "category": "factoid",
        "language": "en",
    }


def terminal(event: str, data: dict | None = None) -> dict:
    return {"event": event, "data": data or {}}


class TestExtractRecord:
    def test_answer_frame_carries_citations(self):
        citations = [{"document_id": 1, "claim_index": 0, "blocks": []}]
        record = extract_record(
            gold_item(), terminal("answer", {"trace_id": "t1", "citations": citations})
        )
        assert record["gold_id"] == "gold-final-v1-001"
        assert record["question"] == "a question"
        assert record["outcome"] == "answer"
        assert record["refusal"] is False
        assert record["citations"] == citations
        assert record["trace_id"] == "t1"

    def test_answer_frame_without_citations_key(self):
        record = extract_record(gold_item(), terminal("answer", {"trace_id": "t2"}))
        assert record["citations"] == []
        assert record["refusal"] is False

    def test_refusal_frame(self):
        record = extract_record(
            gold_item(), terminal("refusal", {"trace_id": "t3", "reason": "no context"})
        )
        assert record["refusal"] is True
        assert record["outcome"] == "refusal"
        assert record["citations"] == []

    def test_failure_frame_is_not_a_refusal(self):
        record = extract_record(gold_item(), terminal("failure", {"error": "boom"}))
        assert record["outcome"] == "failure"
        assert record["refusal"] is False
        assert record["citations"] == []

    def test_unknown_event_is_failure(self):
        record = extract_record(gold_item(), terminal("weird", {}))
        assert record["outcome"] == "failure"


class TestSplitGold:
    def test_splits_by_answerability_chunk(self):
        rows = [
            gold_item("a"),
            gold_item("b", answerable=False),
            gold_item("c"),
            gold_item("d", answerable=False),
        ]
        answerable, unanswerable = split_gold(rows)
        assert [r["id"] for r in answerable] == ["a", "c"]
        assert [r["id"] for r in unanswerable] == ["b", "d"]

    def test_missing_answerability_counts_as_unanswerable(self):
        row = {"id": "x", "question": "q"}
        answerable, unanswerable = split_gold([row])
        assert answerable == []
        assert [r["id"] for r in unanswerable] == ["x"]


class TestWriteJsonl:
    def test_roundtrip(self, tmp_path):
        rows = [{"gold_id": "a"}, {"gold_id": "b"}]
        out = tmp_path / "records.jsonl"
        write_jsonl(rows, out)
        loaded = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        assert loaded == rows

    def test_blank_lines_skipped_on_read_back(self, tmp_path):
        out = tmp_path / "records.jsonl"
        write_jsonl([{"gold_id": "a"}], out)
        assert out.read_text(encoding="utf-8").strip().count("\n") == 0