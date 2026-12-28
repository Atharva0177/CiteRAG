"""P5-T03 abstention calibration mechanics — offline, synthetic fixtures only.

Covers (TASKS.md P5-T03, D-P5-01, PRD §7.4 FR-RET-5 / §4 refusal accuracy):
- labeled-score joining from corpus records (rank-1 rerank score + gold
  answerability);
- deterministic leakage-safe fit/holdout split (hash of item_id);
- candidate-threshold sweep semantics matching the production gate
  (refuse only when top_score < threshold; equal passes);
- selection-curve confusion counts (coverage, refusal accuracy, false
  refusals, false acceptances) with predicted outcomes that keep the
  model-caused refusals of the source run;
- the stated selection rule: maximize coverage subject to the refusal-
  accuracy target on the fit split, tie-break deterministic.

No network, no hosted calls. Real-data artifacts live under proof/P5/ and
are replayed by tests/test_abstention.py, not asserted here.
"""
from __future__ import annotations

import json

import pytest

from packages.eval.calibrate_abstention import (
    LabeledScore,
    candidate_thresholds,
    evaluate_threshold,
    fit_holdout_split,
    load_labeled_scores,
    select_threshold,
    selection_curve,
)


def row(item_id: str, label: str, top: float, outcome: str = "answer",
        language: str = "en", category: str = "policy") -> LabeledScore:
    return LabeledScore(
        item_id=item_id, label=label, top_score=top, outcome=outcome,
        language=language, category=category,
    )


# --- labeled-score joining -------------------------------------------------


def test_load_labeled_scores_joins_rank_one_and_labels(tmp_path):
    rec = {
        "item_id": "gold-final-v1-001",
        "language": "hi",
        "category": "leave",
        "outcome": "answer",
        "gold": {"answerability": {"chunk": "answerable", "page": "answerable"}},
        "trace": {"retrieved": [
            {"chunk_id": "c2", "rerank_rank": 2, "rerank_score": -3.0},
            {"chunk_id": "c1", "rerank_rank": 1, "rerank_score": -1.5},
        ]},
    }
    path = tmp_path / "corpus.jsonl"
    path.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    rows = load_labeled_scores(path)
    assert len(rows) == 1
    r = rows[0]
    assert r.item_id == "gold-final-v1-001"
    assert r.label == "answerable"
    assert r.top_score == -1.5  # rank-1 candidate, not list position
    assert r.outcome == "answer"
    assert r.language == "hi"


def test_load_labeled_scores_marks_unanswerable_and_missing_traces(tmp_path):
    rec_a = {
        "item_id": "i-a", "language": "en", "category": "c", "outcome": "refusal",
        "gold": {"answerability": {"chunk": "unanswerable", "page": "unanswerable"}},
        "trace": {"retrieved": [{"chunk_id": "c1", "rerank_rank": 1, "rerank_score": -2.5}]},
    }
    rec_b = {  # empty retrieval: conservative None top score
        "item_id": "i-b", "language": "en", "category": "c", "outcome": "refusal",
        "gold": {"answerability": {"chunk": "unanswerable", "page": "unanswerable"}},
        "trace": {"retrieved": []},
    }
    path = tmp_path / "corpus.jsonl"
    path.write_text(json.dumps(rec_a) + "\n" + json.dumps(rec_b) + "\n", encoding="utf-8")
    rows = {r.item_id: r for r in load_labeled_scores(path)}
    assert rows["i-a"].label == "unanswerable"
    assert rows["i-a"].top_score == -2.5
    assert rows["i-b"].top_score is None


# --- leakage-safe split ----------------------------------------------------


def test_split_is_deterministic_and_disjoint():
    rows = [row(f"item-{i:03d}", "answerable" if i % 3 else "unanswerable", -1.0 - i / 100)
            for i in range(30)]
    fit1, hold1 = fit_holdout_split(rows)
    fit2, hold2 = fit_holdout_split(rows)
    assert [(r.item_id) for r in fit1] == [(r.item_id) for r in fit2]
    assert {r.item_id for r in fit1} & {r.item_id for r in hold1} == set()
    assert {r.item_id for r in fit1} | {r.item_id for r in hold1} == {r.item_id for r in rows}
    # both splits non-empty
    assert fit1 and hold1


# --- sweep semantics -------------------------------------------------------


def test_evaluate_threshold_boundary_matches_gate():
    # Production gate refuses only strictly below threshold; equal passes.
    rows = [row("u1", "unanswerable", -2.5, outcome="answer"),
            row("a1", "answerable", -2.5),
            row("a2", "answerable", -1.0)]
    at = evaluate_threshold(rows, -2.5)
    assert at.false_refusals == 0  # -2.5 is NOT below -2.5
    assert at.false_acceptances == 1  # u1 passes the gate and was answered
    below = evaluate_threshold(rows, -2.4)
    assert below.false_refusals == 1  # a1 (-2.5) is below -2.4
    assert below.false_acceptances == 0  # u1 refused by gate


def test_evaluate_threshold_keeps_model_refusals():
    # The source run had the gate disabled; model/verifier refusals persist
    # at every candidate threshold (predicted outcome only worsens for
    # unanswerables the gate now catches).
    rows = [row("u1", "unanswerable", -1.0, outcome="refusal"),
            row("u2", "unanswerable", -3.0, outcome="answer"),
            row("a1", "answerable", -2.0, outcome="answer"),
            row("a2", "answerable", -4.0, outcome="answer")]
    m = evaluate_threshold(rows, -2.5)
    # u1 stays refused (model-caused, gate passes it); u2 caught by gate.
    assert m.unanswerable_refused == 2
    assert m.refusal_accuracy == pytest.approx(1.0)
    assert m.coverage == pytest.approx(0.5)  # a1 answered, a2 (-4.0) gate-refused
    assert m.false_refusals == 1  # a2
    assert m.false_acceptances == 0


def test_candidate_thresholds_separate_adjacent_scores():
    rows = [row("a", "answerable", -1.0), row("b", "answerable", -2.0),
            row("c", "unanswerable", -3.0), row("d", "unanswerable", -0.5, outcome="answer")]
    cands = candidate_thresholds(rows)
    # every candidate sits strictly between (or beyond) observed scores
    assert cands == sorted(cands)
    assert any(-2.0 < t < -1.0 for t in cands)
    assert any(-3.0 < t < -2.0 for t in cands)
    assert cands[0] < -3.0 and cands[-1] > -1.0  # refuse-all / refuse-nothing ends
    # applying a separating candidate reproduces the intended grouping:
    # with mid in (-2.0, -1.0), answerable a (-1.0) passes, answerable b
    # (-2.0) and unanswerable c (-3.0) are refused -> one false refusal.
    mid = [t for t in cands if -2.0 < t < -1.0][0]
    m = evaluate_threshold(rows, mid)
    assert m.false_refusals == 1  # b
    assert m.false_acceptances == 1  # d (-0.5) passes the gate, was answered
    # with a candidate in (-3.0, -2.0) only c is refused -> no false refusals;
    # d (-0.5, unanswerable, answered) passes the gate -> one false acceptance.
    low = [t for t in cands if -3.0 < t < -2.0][0]
    m2 = evaluate_threshold(rows, low)
    assert m2.false_refusals == 0
    assert m2.false_acceptances == 1


def test_candidate_thresholds_handles_none_scores():
    rows = [row("a", "answerable", -1.0), row("b", "unanswerable", None)]
    cands = candidate_thresholds(rows)
    assert cands  # None scores never break the sweep


# --- selection curve + rule ------------------------------------------------


def test_selection_curve_reports_fit_holdout_all():
    rows = [row(f"item-{i:03d}", "unanswerable" if i < 6 else "answerable",
                -2.5 + i * 0.05, outcome="answer" if i < 6 else "answer")
            for i in range(20)]
    curve = selection_curve(rows, target=0.9)
    assert curve  # non-empty; flat rows keyed by "split"
    for split in ("fit", "holdout", "all"):
        split_rows = [p for p in curve if p["split"] == split]
        assert split_rows
        for point in split_rows:
            assert set(point) >= {
                "threshold", "coverage", "refusal_accuracy",
                "false_refusals", "false_acceptances", "n_answerable", "n_unanswerable",
            }


def test_select_threshold_meets_target_and_maximizes_coverage():
    # Fit split: unanswerables cluster low, answerables high -> a middle
    # threshold meets the target without refusing everything.
    fit = [row(f"u{i}", "unanswerable", -3.0 + i * 0.01, outcome="answer") for i in range(5)]
    fit += [row(f"a{i}", "answerable", -1.0 + i * 0.01) for i in range(10)]
    hold = [row(f"hu{i}", "unanswerable", -2.9, outcome="answer") for i in range(3)]
    hold += [row(f"ha{i}", "answerable", -0.5) for i in range(5)]
    chosen = select_threshold(fit, hold, target=0.9)
    assert chosen.threshold is not None
    fit_at = evaluate_threshold(fit, chosen.threshold)
    assert fit_at.refusal_accuracy >= 0.9
    # no higher-coverage candidate on fit also meets the target
    better = [t for t in candidate_thresholds(fit)
              if evaluate_threshold(fit, t).refusal_accuracy >= 0.9
              and evaluate_threshold(fit, t).coverage > fit_at.coverage]
    assert better == []
    # holdout was measured, never used for selection
    assert chosen.holdout is not None
    assert chosen.holdout.refusal_accuracy is not None


def test_select_threshold_raises_when_no_unanswerables():
    # Zero unanswerable items: refusal accuracy has a zero denominator and no
    # candidate can be shown to meet the target.
    rows = [row(f"a{i}", "answerable", -2.0 - i * 0.01) for i in range(5)]
    with pytest.raises(ValueError):
        select_threshold(rows, rows, target=0.9)
