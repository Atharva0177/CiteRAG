"""P5-T01: tests for ``packages.eval.gold.finalize_gold``.

The final gold set is derived, never hand-edited — these tests pin the derivation:
ID renumbering, dataset tag flip, the single reviewed label edit (058), unknown-edit
rejection, render determinism, and composition counting.
"""
from __future__ import annotations

import json

import pytest

from packages.eval.gold.finalize_gold import (
    REVIEWED_EDITS,
    build_final_items,
    composition,
    render,
)

_FAKE_DRAFT = [
    json.dumps(
        {
            "id": "gold-draft-v1-001",
            "dataset": "draft_v1",
            "question": "sample question one",
            "language": "en",
            "category": "factoid",
        }
    ),
    json.dumps(
        {
            "id": "gold-draft-v1-058",
            "dataset": "draft_v1",
            "question": "sample question fifty-eight",
            "language": "en",
            "category": "unanswerable",
            "expected_answer": None,
            "expected_sources": [],
        }
    ),
    "",
]


def test_renumber_maps_draft_ids_to_final_ids() -> None:
    items = build_final_items(_FAKE_DRAFT)
    assert [i["id"] for i in items] == ["gold-final-v1-001", "gold-final-v1-058"]
    assert all(i["dataset"] == "final_v1" for i in items)


def test_reviewed_edit_applied_to_058_only() -> None:
    items = build_final_items(_FAKE_DRAFT)
    edited = items[1]
    assert edited["category"] == "table"
    assert edited["expected_answer"] == REVIEWED_EDITS["gold-draft-v1-058"]["expected_answer"]
    assert edited["expected_sources"] == REVIEWED_EDITS["gold-draft-v1-058"]["expected_sources"]
    assert edited["answerability"] == {"page": "answerable", "chunk": "answerable"}
    # unedited item passes through untouched apart from id/tag
    assert items[0]["category"] == "factoid"
    assert "review" not in items[0]


def test_unknown_reviewed_edit_is_rejected() -> None:
    draft = [
        json.dumps({"id": "gold-draft-v1-001", "dataset": "draft_v1"}),
    ]
    with pytest.raises(ValueError, match="unknown draft ids"):
        build_final_items(draft)


def test_bad_draft_id_is_rejected() -> None:
    draft = [json.dumps({"id": "gold-other-v9-001", "dataset": "draft_v1"})]
    with pytest.raises(ValueError, match="unexpected draft id"):
        build_final_items(draft)


def test_render_is_deterministic_sorted_keys_and_lf() -> None:
    items = build_final_items(_FAKE_DRAFT)
    first = render(items)
    second = render(build_final_items(_FAKE_DRAFT))
    assert first == second
    assert "\r" not in first
    lines = [json.loads(line) for line in first.splitlines()]
    assert lines[0]["id"] == "gold-final-v1-001"


def test_composition_counts_categories() -> None:
    items = build_final_items(_FAKE_DRAFT)
    counts = composition(items)
    assert counts["factoid"] == 1
    assert counts["table"] == 1  # 058 relabeled from unanswerable to table