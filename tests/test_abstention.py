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

import json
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


CALIBRATED_VERSION = "recal-2027-01-02-v1"  # chunk-rework rev-3; supersedes recal-2027-01-01-v1 (-2.471109)
RECAL_SELECTION_PATH = (
    ROOT / "proof" / "P5" / "chunk_rework_2027-01-02" / "abstention_recalibration_selection_rev3.json"
)
REV3_SCORES_PATH = (
    ROOT / "proof" / "P5" / "chunk_rework_2027-01-02" / "abstention_labeled_scores.jsonl"
)


def _raw_retrieval() -> dict:
    return yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))


def _configured_threshold() -> float:
    """The rev-3 threshold is config-owned; no literal pin — the value is
    selected by the recalibration run (D-P5-01 rev-3) and the selection
    artifact must agree with it (asserted in the replay test)."""
    return float(_raw_retrieval()["retrieval"]["abstention_threshold"])


def test_production_config_pins_calibrated_threshold_and_version():
    frozen = load_retrieval(ROOT / "config/retrieval.yaml")
    assert frozen.abstention_threshold == _configured_threshold()
    assert frozen.abstention_threshold_version == CALIBRATED_VERSION
    raw = _raw_retrieval()["retrieval"]
    # explicit keys, not absent-by-accident
    assert raw["abstention_threshold"] == _configured_threshold()
    assert raw["abstention_threshold_version"] == CALIBRATED_VERSION


def test_selected_threshold_replays_offline_over_labeled_run():
    # Chunk-rework rev-3 (2027-01-02): the offline gate replays the configured
    # threshold over every labeled item of the rev-3 run — no network, no
    # quota. The rev-2 artifacts (proof/P5/abstention_labeled_scores.jsonl and
    # abstention_recalibration_selection.json) stay committed and byte-frozen;
    # the rev-3 selection JSON is the new artifact of record.
    scores_path = REV3_SCORES_PATH
    selection_path = RECAL_SELECTION_PATH
    assert scores_path.exists(), "run the rev-3 gold + join first (plan Task 10)"
    threshold = _configured_threshold()
    labeled = [json.loads(line) for line in
               scores_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(labeled) == 100  # every labeled item is replayed
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    # config == selection artifact == replayed value (consistency, no literal pin)
    assert selection["selected_threshold"] == pytest.approx(threshold)
    assert selection.get("threshold_version", CALIBRATED_VERSION) == CALIBRATED_VERSION
    refused = 0
    unanswerable = 0
    for r in labeled:
        top = r["top_score"]
        gate_refuses = top is None or top < threshold
        predicted_refusal = gate_refuses or r["source_outcome"] == "refusal"
        if r["label"] == "unanswerable":
            unanswerable += 1
            refused += int(predicted_refusal)
    assert unanswerable == 15
    assert refused / unanswerable >= 0.90  # PRD §4 refusal-accuracy gate
    # coverage tradeoff is documented, not hidden: the replay recomputes it and
    # requires agreement with the selection artifact (no magic number).
    # Aggregation follows the documented selection rule (evaluate_threshold):
    # predicted refusal iff the gate refuses OR the source run refused; a
    # gate-passed source *failure* counts as gate-covered. The rev-3 run had 3
    # transient NIM JSON failures (gold-final-v1-083/086/088, documented in the
    # provenance source_run_notes); rev-2 data had zero failures, so the rev-2
    # selection numbers are identical under either aggregation.
    answered = sum(
        1 for r in labeled
        if r["label"] == "answerable"
        and not (r["top_score"] is None or r["top_score"] < threshold
                 or r["source_outcome"] == "refusal")
    )
    assert answered / 85 == pytest.approx(selection["all"]["coverage"], abs=1e-6)


def test_loader_rejects_non_numeric_or_non_finite_threshold(tmp_path):
    for bad in ("abc", float("nan"), float("inf")):
        raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
        raw["retrieval"]["abstention_threshold"] = bad
        path = tmp_path / "retrieval.yaml"
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
        with pytest.raises(ModelConfigError):
            load_retrieval(path)


def test_loader_requires_version_when_threshold_set(tmp_path):
    raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
    del raw["retrieval"]["abstention_threshold_version"]
    path = tmp_path / "retrieval.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ModelConfigError):
        load_retrieval(path)
    raw["retrieval"]["abstention_threshold_version"] = "  "  # blank rejected too
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ModelConfigError):
        load_retrieval(path)


def test_loader_rejects_version_without_threshold(tmp_path):
    raw = yaml.safe_load((ROOT / "config/retrieval.yaml").read_text(encoding="utf-8"))
    raw["retrieval"]["abstention_threshold"] = None
    path = tmp_path / "retrieval.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ModelConfigError):
        load_retrieval(path)
    del raw["retrieval"]["abstention_threshold_version"]
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    frozen = load_retrieval(path)  # unset + no version = pre-P5 state, still valid
    assert frozen.abstention_threshold is None
    assert frozen.abstention_threshold_version is None


def test_negative_thresholds_are_supported():
    # Observed rerank logits are negative (D-P0-05); thresholds must accept them.
    ranked = [cand("c1", 1, -4.1)]
    d = evaluate_abstention(ranked, threshold=-4.5, threshold_version=SYNTHETIC_VERSION)
    assert d.answerable is True