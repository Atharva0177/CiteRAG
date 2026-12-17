"""P3-T05 abstention gate: mechanics, refusal path, unset-threshold safety — offline.

Covers (TASKS.md P3-T05, PRD §7.4 FR-RET-5, §4 refusal accuracy, §17):
- top rerank score compared against a threshold; below threshold refuses with a
  clear reason and skips generation;
- the production threshold stays explicitly unset pending P5 labeled calibration
  (D-P5-01): unset disables the gate, synthetic fixture thresholds are never
  presented as calibrated values;
- missing/NaN/invalid rerank scores take a safe refusal path instead of guessing;
- every decision persists score, threshold version, and outcome, and the
  calibration trace is ready for answerability labels to be joined later.

Network is blocked by conftest; no hosted calls anywhere in this file.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from apps.api.model_config import ModelConfigError, load_retrieval
from apps.api.services.abstention import (
    ABSTENTION_UNCALIBRATED,
    AbstentionDecision,
    calibration_trace,
    evaluate_abstention,
)
from apps.api.services.retrieval.rerank import RerankedCandidate

ROOT = Path(__file__).resolve().parents[1]


def cand(chunk_id: str, rerank_rank: int, rerank_score: float | None) -> RerankedCandidate:
    return RerankedCandidate(
        chunk_id=chunk_id, document_id=1, collection_id=1,
        dense_rank=rerank_rank, dense_score=0.9 - rerank_rank / 100,
        lexical_rank=None, lexical_score=None,
        rrf_rank=rerank_rank, rrf_score=1.0 / (60 + rerank_rank),
        rerank_rank=rerank_rank, rerank_score=rerank_score,
        page_start=1, page_end=1, section_path=None, chunk_type="text",
    )


# P0-measured logit range is negative ([-4.1254, -0.6472], D-P0-05); fixture
# thresholds are synthetic and are never presented as calibrated values.
SYNTHETIC_VERSION = "synthetic-fixture-not-calibrated"


def test_below_threshold_refuses_with_reason():
    ranked = [cand("c1", 1, -2.0), cand("c2", 2, -3.0)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    assert isinstance(d, AbstentionDecision)
    assert d.answerable is False
    assert d.reason == "below_threshold"
    assert d.top_score == -2.0
    assert d.threshold == -1.0
    assert d.threshold_version == SYNTHETIC_VERSION
    assert d.gate_enabled is True


def test_equal_to_threshold_is_answerable():
    # FR-RET-5: below threshold refuses — equal passes (boundary fixtures).
    ranked = [cand("c1", 1, -1.0)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is True
    assert d.reason == "at_or_above_threshold"


def test_above_threshold_is_answerable():
    ranked = [cand("c1", 1, -0.7)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is True
    assert d.reason == "at_or_above_threshold"


def test_top_score_comes_from_rank_one_not_list_position():
    # Unsorted input: the rank-1 candidate carries the low score.
    ranked = [cand("c2", 2, -0.8), cand("c1", 1, -3.0)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is False
    assert d.top_score == -3.0


def test_empty_candidates_refuse_regardless_of_threshold():
    for threshold in (-1.0, None):
        d = evaluate_abstention([], threshold=threshold, threshold_version=SYNTHETIC_VERSION)
        assert d.answerable is False
        assert d.reason == "no_candidates"
        assert d.top_score is None


def test_unset_threshold_disables_gate_before_calibration():
    # D-P5-01: production threshold unset => no threshold-based refusal yet.
    ranked = [cand("c1", 1, -4.0)]
    d = evaluate_abstention(ranked, threshold=None)
    assert d.answerable is True
    assert d.reason == "gate_disabled_uninitialized"
    assert d.gate_enabled is False
    assert d.threshold is None
    assert d.threshold_version == ABSTENTION_UNCALIBRATED


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), "x", True])
def test_invalid_top_score_takes_safe_refusal_path(bad):
    ranked = [cand("c1", 1, bad)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is False
    assert d.reason == "invalid_score"
    assert d.top_score is None  # unusable scores are not persisted as if valid


def test_decision_persists_score_version_and_outcome():
    ranked = [cand("c1", 1, -2.5)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    payload = d.to_dict()
    assert payload["answerable"] is False
    assert payload["reason"] == "below_threshold"
    assert payload["top_score"] == -2.5
    assert payload["threshold"] == -1.0
    assert payload["threshold_version"] == SYNTHETIC_VERSION


def test_calibration_trace_is_ready_for_later_labels():
    ranked = [cand("c1", 1, -2.5), cand("c2", 2, -0.8)]
    d = evaluate_abstention(ranked, threshold=-1.0, threshold_version=SYNTHETIC_VERSION)
    trace = calibration_trace(d, ranked)
    assert trace["answerable"] is False
    assert trace["reason"] == "below_threshold"
    assert trace["threshold"] == -1.0
    assert trace["threshold_version"] == SYNTHETIC_VERSION
    assert trace["answerability_label"] is None  # joined later in P5, never guessed now
    scores = {row["chunk_id"]: row["rerank_score"] for row in trace["candidate_scores"]}
    assert scores == {"c1": -2.5, "c2": -0.8}
    ranks = [row["rerank_rank"] for row in trace["candidate_scores"]]
    assert ranks == [1, 2]


def test_production_config_threshold_is_explicitly_unset():
    frozen = load_retrieval(ROOT / "config/retrieval.yaml")
    assert frozen.abstention_threshold is None  # unset pending P5 calibration (D-P5-01)
    raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
    assert "abstention_threshold" in raw["retrieval"]  # explicit, not absent-by-accident
    assert raw["retrieval"]["abstention_threshold"] is None


def test_loader_rejects_non_numeric_or_non_finite_threshold(tmp_path):
    for bad in ("abc", float("nan"), float("inf")):
        raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
        raw["retrieval"]["abstention_threshold"] = bad
        path = tmp_path / "retrieval.yaml"
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        with pytest.raises(ModelConfigError):
            load_retrieval(path)


def test_negative_thresholds_are_supported():
    # Observed rerank logits are negative (D-P0-05); thresholds must accept them.
    ranked = [cand("c1", 1, -4.1)]
    d = evaluate_abstention(ranked, threshold=-4.5, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is True