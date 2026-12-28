"""P5-T01/P5-T06: tests for ``packages.eval.gold.finalize_gold``.

The final gold set is derived, never hand-edited — these tests pin the derivation:
ID renumbering, dataset tag flip, the reviewed label edits (058 plus the 2026-12-24
citation-source revision from the row-22 corpus audit), the reviewed removal (050) and
addition (101), unknown-edit/removal rejection, addition id-collision rejection, render
determinism, and composition counting.
"""
from __future__ import annotations

import json

import pytest

from packages.eval.gold import finalize_gold
from packages.eval.gold.finalize_gold import (
    REVIEWED_ADDITIONS,
    REVIEWED_EDITS,
    REVIEWED_REMOVALS,
    build_final_items,
    composition,
    render,
)


def _draft_stub(num: str, *, category: str = "factoid", **extra: object) -> str:
    item: dict = {
        "id": f"gold-draft-v1-{num}",
        "dataset": "draft_v1",
        "question": f"sample question {num}",
        "language": "en",
        "category": category,
    }
    item.update(extra)
    return json.dumps(item)


# Every id referenced by REVIEWED_EDITS must exist in the draft, or build_final_items
# rejects the whole set. The revision stubs (2026-12-24 citation-source revision) exist
# only so the derivation tests can pin the edits against a minimal draft.
_FAKE_DRAFT = [
    _draft_stub("001"),
    _draft_stub("002"),
    _draft_stub("010"),
    _draft_stub("029"),
    _draft_stub("032"),
    _draft_stub("033"),
    _draft_stub("036"),
    _draft_stub("050"),
    _draft_stub("052"),
    _draft_stub("058", category="unanswerable", expected_answer=None, expected_sources=[]),
    _draft_stub("059"),
    _draft_stub("062"),
    _draft_stub("065"),
    _draft_stub("067"),
    _draft_stub("068"),
    _draft_stub("077"),
    _draft_stub("086"),
    "",
]


def test_renumber_maps_draft_ids_to_final_ids() -> None:
    items = build_final_items(_FAKE_DRAFT)
    # 050 is removed by review; the reviewed addition (101) is appended last.
    assert [i["id"] for i in items] == [
        "gold-final-v1-001",
        "gold-final-v1-002",
        "gold-final-v1-010",
        "gold-final-v1-029",
        "gold-final-v1-032",
        "gold-final-v1-033",
        "gold-final-v1-036",
        "gold-final-v1-052",
        "gold-final-v1-058",
        "gold-final-v1-059",
        "gold-final-v1-062",
        "gold-final-v1-065",
        "gold-final-v1-067",
        "gold-final-v1-068",
        "gold-final-v1-077",
        "gold-final-v1-086",
        "gold-final-v1-101",
    ]
    assert all(i["dataset"] == "final_v1" for i in items)


def test_reviewed_edit_applied_to_058_only() -> None:
    items = {i["id"]: i for i in build_final_items(_FAKE_DRAFT)}
    edited = items["gold-final-v1-058"]
    assert edited["category"] == "table"
    assert edited["expected_answer"] == REVIEWED_EDITS["gold-draft-v1-058"]["expected_answer"]
    assert edited["expected_sources"] == REVIEWED_EDITS["gold-draft-v1-058"]["expected_sources"]
    assert edited["answerability"] == {"page": "answerable", "chunk": "answerable"}
    # unedited item passes through untouched apart from id/tag
    assert items["gold-final-v1-001"]["category"] == "factoid"
    assert "review" not in items["gold-final-v1-001"]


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
    assert counts["factoid"] == 15  # 17 stubs minus 050 (removed) and 058 (relabeled)
    assert counts["table"] == 1  # 058 relabeled from unanswerable to table
    assert counts["unanswerable"] == 1  # reviewed addition 101


def test_reviewed_removal_drops_050() -> None:
    assert REVIEWED_REMOVALS == frozenset({"gold-draft-v1-050"})
    items = build_final_items(_FAKE_DRAFT)
    assert all(i["id"] != "gold-final-v1-050" for i in items)


def test_unknown_removal_is_rejected() -> None:
    # All edit keys present (so the edits check passes); only the 050 removal is unknown.
    draft = [line for line in _FAKE_DRAFT if "gold-draft-v1-050" not in line]
    with pytest.raises(ValueError, match="reviewed removals"):
        build_final_items(draft)


def test_reviewed_addition_appended_in_final_form() -> None:
    assert len(REVIEWED_ADDITIONS) == 1
    items = build_final_items(_FAKE_DRAFT)
    addition = items[-1]
    assert addition["id"] == "gold-final-v1-101"
    assert addition["dataset"] == "final_v1"
    assert addition["category"] == "unanswerable"
    assert addition["language"] == "en"
    assert addition["expected_answer"] is None
    assert addition["expected_sources"] == []
    assert addition["answerability"] == {"page": "unanswerable", "chunk": "unanswerable"}
    assert addition["review"]["status"] == "first_pass"


def test_addition_id_collision_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    collision = dict(REVIEWED_ADDITIONS[0])
    collision["id"] = "gold-final-v1-001"
    monkeypatch.setattr(finalize_gold, "REVIEWED_ADDITIONS", [collision])
    with pytest.raises(ValueError, match="collision"):
        finalize_gold.build_final_items(_FAKE_DRAFT)


# --- 2026-12-24 citation-source revision (row-22 corpus audit, D-P5-06) -------------

_REVISION_IDS = frozenset(
    {
        "gold-draft-v1-002",
        "gold-draft-v1-010",
        "gold-draft-v1-029",
        "gold-draft-v1-032",
        "gold-draft-v1-033",
        "gold-draft-v1-036",
        "gold-draft-v1-052",
        "gold-draft-v1-059",
        "gold-draft-v1-062",
        "gold-draft-v1-065",
        "gold-draft-v1-067",
        "gold-draft-v1-068",
        "gold-draft-v1-077",
        "gold-draft-v1-086",
    }
)


def test_revision_edit_set_is_complete() -> None:
    assert set(REVIEWED_EDITS) == _REVISION_IDS | {"gold-draft-v1-058"}


@pytest.mark.parametrize("draft_id", sorted(_REVISION_IDS))
def test_revision_edits_carry_second_pass_review(draft_id: str) -> None:
    assert REVIEWED_EDITS[draft_id]["review"]["status"] == "second_pass_approved"


@pytest.mark.parametrize("draft_id", sorted(_REVISION_IDS))
def test_revision_source_entries_have_exactly_five_keys(draft_id: str) -> None:
    for src in REVIEWED_EDITS[draft_id]["expected_sources"]:
        assert set(src) == {"document_id", "page_no", "block_ids", "chunk_ids", "quote"}


# Twin expansions: the parser double-ingested identical tables; the duplicate block and
# chunk are added to the existing source entry (quote unchanged, still a substring).
_TWIN_EXPANSIONS = {
    "gold-draft-v1-010": (0, [64, 65], "table-part-65-0"),
    "gold-draft-v1-029": (0, [183, 184], "table-part-184-0"),
    "gold-draft-v1-032": (0, [211, 212], "table-part-212-0"),
    "gold-draft-v1-033": (0, [211, 212], "table-part-212-0"),
    "gold-draft-v1-036": (0, [242, 243], "table-part-243-0"),
    "gold-draft-v1-062": (0, [27, 28], "table-part-28-0"),
    "gold-draft-v1-067": (0, [148, 149], "table-part-149-0"),
    "gold-draft-v1-068": (0, [152, 153], "table-part-153-0"),
    "gold-draft-v1-077": (1, [148, 149], "table-part-149-0"),
    "gold-draft-v1-086": (0, [148, 149], "table-part-149-0"),
}


@pytest.mark.parametrize("draft_id", sorted(_TWIN_EXPANSIONS))
def test_twin_expansion_adds_duplicate_block_and_chunk(draft_id: str) -> None:
    idx, blocks, chunk = _TWIN_EXPANSIONS[draft_id]
    src = REVIEWED_EDITS[draft_id]["expected_sources"][idx]
    assert src["block_ids"] == blocks
    assert src["chunk_ids"][-1] == chunk
    assert len(src["chunk_ids"]) == len(src["block_ids"])


def test_052_adds_chart_representation_source() -> None:
    srcs = REVIEWED_EDITS["gold-draft-v1-052"]["expected_sources"]
    assert len(srcs) == 2
    assert srcs[1] == {
        "document_id": 13,
        "page_no": 1,
        "block_ids": [353],
        "chunk_ids": ["chart-353"],
        "quote": "| Total Revenue | $125.0 | $136.4 | $142.8 | +14.2% |",
    }


def test_065_adds_narrative_date_source() -> None:
    srcs = REVIEWED_EDITS["gold-draft-v1-065"]["expected_sources"]
    assert len(srcs) == 2
    assert srcs[1]["document_id"] == 5
    assert srcs[1]["block_ids"] == [119]
    assert srcs[1]["chunk_ids"] == ["chunk-0000"]
    assert "12 October 2026" in srcs[1]["quote"]


def test_086_adds_narrative_revenue_source() -> None:
    srcs = REVIEWED_EDITS["gold-draft-v1-086"]["expected_sources"]
    assert len(srcs) == 3
    assert srcs[2]["document_id"] == 13
    assert srcs[2]["block_ids"] == [351]
    assert srcs[2]["chunk_ids"] == ["chunk-0000"]
    assert "$142.8 million" in srcs[2]["quote"]


def test_002_compound_source_split_into_two() -> None:
    srcs = REVIEWED_EDITS["gold-draft-v1-002"]["expected_sources"]
    assert [s["block_ids"] for s in srcs] == [[12], [13]]
    assert srcs[0]["chunk_ids"] == ["table-part-12-0"]
    assert srcs[1]["chunk_ids"] == ["chunk-0000"]
    assert srcs[0]["quote"] == "Annual leave & 18 working days"


def test_059_doc1_side_split_doc2_side_kept() -> None:
    srcs = REVIEWED_EDITS["gold-draft-v1-059"]["expected_sources"]
    assert [(s["document_id"], s["block_ids"]) for s in srcs] == [
        (1, [12]),
        (1, [13]),
        (2, [37]),
    ]