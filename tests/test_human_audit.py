"""P5-T06 human audit: deterministic 20% selection, worksheet, disagreement join."""

import pytest

from packages.eval.human_audit import (
    AuditJoinError,
    build_worksheet,
    join_audit,
    select_audit_sample,
)


def gold_item(item_id: str = "gold-final-v1-001", language: str = "en") -> dict:
    return {
        "id": item_id,
        "language": language,
        "question": "What are the standard working hours?",
        "expected_answer": "9:30 a.m. to 6:00 p.m., Monday through Friday.",
    }


def answer_record(item_id: str = "gold-final-v1-001", language: str = "en", **extra) -> dict:
    record = {
        "item_id": item_id,
        "language": language,
        "outcome": "answer",
        "answer_json": {
            "abstain": False,
            "abstain_reason": None,
            "summary": "Standard hours are 9:30 to 6:00.",
            "paragraphs": [
                [
                    {"text": "Work runs 9:30 a.m.", "type": "fact", "chunk_ids": ["C1"], "quote": None},
                ],
            ],
        },
    }
    record.update(extra)
    return record


def population(n_en: int = 55, n_hi: int = 5, n_mr: int = 5) -> list[dict]:
    records = []
    counter = 0
    for language, count in (("en", n_en), ("hi", n_hi), ("mr", n_mr)):
        for _ in range(count):
            counter += 1
            records.append(
                answer_record(f"gold-final-v1-{counter:03d}", language=language)
            )
    return records


def test_selection_is_deterministic_for_the_same_seed():
    records = population()
    first_ids, first_meta = select_audit_sample(records, seed="p5-t06")
    second_ids, second_meta = select_audit_sample(records, seed="p5-t06")
    assert first_ids == second_ids
    assert first_meta == second_meta


def test_selection_changes_with_a_different_seed():
    records = population()
    first_ids, _ = select_audit_sample(records, seed="p5-t06")
    other_ids, _ = select_audit_sample(records, seed="other-seed")
    assert first_ids != other_ids


def test_selection_takes_twenty_percent_stratified_by_language():
    records = population(n_en=55, n_hi=5, n_mr=5)
    ids, meta = select_audit_sample(records, seed="p5-t06", ratio=0.2)
    assert len(ids) == 13  # 20% of 65, largest-remainder across strata
    assert meta["strata"] == {
        "en": {"population": 55, "selected": 11},
        "hi": {"population": 5, "selected": 1},
        "mr": {"population": 5, "selected": 1},
    }
    assert meta["population"] == 65
    assert meta["selected"] == 13
    assert meta["seed"] == "p5-t06"
    assert meta["ratio"] == 0.2


def test_selection_covers_only_answered_items_with_payloads():
    records = population(n_en=10, n_hi=0, n_mr=0)
    records.append({"item_id": "gold-final-v1-090", "outcome": "refusal", "answer_json": None})
    records.append({"item_id": "gold-final-v1-091", "outcome": "failure", "answer_json": None})
    ids, meta = select_audit_sample(records, seed="p5-t06")
    assert meta["population"] == 10
    assert "gold-final-v1-090" not in ids
    assert "gold-final-v1-091" not in ids


def test_selection_metadata_records_a_population_hash():
    records = population(n_en=10, n_hi=0, n_mr=0)
    _ids, meta = select_audit_sample(records, seed="p5-t06")
    assert len(meta["population_sha256"]) == 64
    assert meta["item_ids"] == sorted(meta["item_ids"])


def test_selection_rejects_out_of_range_ratio():
    with pytest.raises(ValueError, match="ratio"):
        select_audit_sample(population(n_en=10, n_hi=0, n_mr=0), seed="s", ratio=0.0)
    with pytest.raises(ValueError, match="ratio"):
        select_audit_sample(population(n_en=10, n_hi=0, n_mr=0), seed="s", ratio=1.5)


def test_worksheet_carries_judge_input_and_blank_human_columns():
    records = population(n_en=10, n_hi=0, n_mr=0)
    ids, _meta = select_audit_sample(records, seed="p5-t06")
    by_id = {record["item_id"]: record for record in records}
    golds = {item["id"]: item for item in (gold_item(item_id) for item_id in ids)}
    rows = build_worksheet(ids, golds=golds, records=by_id)
    assert len(rows) == len(ids)
    row = rows[0]
    assert row["item_id"] in ids
    assert row["language"] == "en"
    assert row["question"] == golds[row["item_id"]]["question"]
    assert row["gold_answer"] == golds[row["item_id"]]["expected_answer"]
    assert "Standard hours are 9:30 to 6:00." in row["candidate_answer"]
    # Human columns exist and are blank until the auditor fills them in.
    assert row["human_score"] == ""
    assert row["human_rationale"] == ""
    assert row["human_decision"] == ""


def test_join_audit_flags_disagreements_and_computes_rates():
    human_rows = [
        {"item_id": "gold-final-v1-001", "human_score": 1.0},
        {"item_id": "gold-final-v1-002", "human_score": 0.0},  # judge said 1.0
        {"item_id": "gold-final-v1-003", "human_score": 0.5},  # judge said 1.0: partial band
    ]
    judge_scores = {
        "gold-final-v1-001": 1.0,
        "gold-final-v1-002": 1.0,
        "gold-final-v1-003": 1.0,
    }
    languages = {
        "gold-final-v1-001": "en",
        "gold-final-v1-002": "en",
        "gold-final-v1-003": "hi",
    }
    report = join_audit(human_rows, judge_scores=judge_scores, languages=languages)
    assert report["n"] == 3
    assert report["agreements"] == 1
    assert report["disagreements"] == 2
    assert report["agreement_rate"] == pytest.approx(1 / 3)
    assert {row["item_id"] for row in report["disagreement_rows"]} == {
        "gold-final-v1-002",
        "gold-final-v1-003",
    }
    assert report["per_language"]["en"] == {"n": 2, "agreements": 1, "disagreements": 1}
    assert report["per_language"]["hi"] == {"n": 1, "agreements": 0, "disagreements": 1}


def test_join_audit_accepts_exact_match_only_within_threshold():
    human_rows = [{"item_id": "gold-final-v1-001", "human_score": 0.75}]
    judge_scores = {"gold-final-v1-001": 1.0}
    report = join_audit(human_rows, judge_scores=judge_scores, languages={"gold-final-v1-001": "en"})
    # |0.75 - 1.0| = 0.25 <= 0.25 threshold: agreement, not a disagreement.
    assert report["disagreements"] == 0
    assert report["agreements"] == 1


def test_join_audit_requires_a_judge_score_for_every_sampled_item():
    human_rows = [{"item_id": "gold-final-v1-001", "human_score": 1.0}]
    with pytest.raises(AuditJoinError, match="gold-final-v1-002"):
        join_audit(
            human_rows + [{"item_id": "gold-final-v1-002", "human_score": 1.0}],
            judge_scores={"gold-final-v1-001": 1.0},
            languages={"gold-final-v1-001": "en", "gold-final-v1-002": "en"},
        )


def test_join_audit_rejects_missing_human_scores():
    human_rows = [{"item_id": "gold-final-v1-001", "human_score": ""}]
    with pytest.raises(AuditJoinError, match="human_score"):
        join_audit(
            human_rows,
            judge_scores={"gold-final-v1-001": 1.0},
            languages={"gold-final-v1-001": "en"},
        )