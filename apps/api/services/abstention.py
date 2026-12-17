"""Abstention gate mechanics (P3-T05, FR-RET-5) — no guessed production threshold.

The gate compares the top rerank score (the ``rerank_rank == 1`` candidate)
against a configured threshold. Below threshold the pipeline skips generation
and returns a clear refusal with a reason. The production threshold lives in
``config/retrieval.yaml`` as ``abstention_threshold`` and is explicitly UNSET
(null) until P5 labeled calibration resolves D-P5-01; while unset the gate is
disabled and no threshold-based refusal fires. Synthetic fixture thresholds are
for tests only and must never be presented as calibrated values — decisions
carry the threshold version they used.

Safe behavior for unusable scores: a missing, non-numeric, bool, NaN, or
infinite top score is a refusal (``invalid_score``), never a silent pass —
the pipeline does not generate from evidence it cannot evaluate. Empty
candidate lists refuse too (``no_candidates``): there is nothing to answer
from regardless of the gate state.

Every decision persists the score, threshold, threshold version, and outcome
(``AbstentionDecision.to_dict``), and ``calibration_trace`` produces a
label-joinable record for the P5 selection-curve report — the
``answerability_label`` slot stays None until labeled data is joined later.
P0 score-range probes are measured facts about the route, never a universal
threshold source (D-P5-01).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from apps.api.services.retrieval.rerank import RerankedCandidate

__all__ = [
    "ABSTENTION_UNCALIBRATED",
    "AbstentionDecision",
    "calibration_trace",
    "evaluate_abstention",
]

ABSTENTION_UNCALIBRATED = "uncalibrated"


@dataclass(frozen=True)
class AbstentionDecision:
    """One abstention outcome, persisted with score, threshold version, result."""

    answerable: bool
    reason: str  # at_or_above_threshold | below_threshold | no_candidates | invalid_score | gate_disabled_uninitialized
    top_score: float | None
    threshold: float | None
    threshold_version: str | None
    gate_enabled: bool

    def to_dict(self) -> dict:
        return {
            "answerable": self.answerable,
            "reason": self.reason,
            "top_score": self.top_score,
            "threshold": self.threshold,
            "threshold_version": self.threshold_version,
            "gate_enabled": self.gate_enabled,
        }


def _valid_score(score: object) -> bool:
    return (isinstance(score, (int, float))
            and not isinstance(score, bool)
            and math.isfinite(score))


def _top_reranked(reranked: Sequence[RerankedCandidate]) -> RerankedCandidate | None:
    """The rank-1 candidate by rerank rank — never by list position."""
    for cand in reranked:
        if cand.rerank_rank == 1:
            return cand
    return None


def evaluate_abstention(
    reranked: Sequence[RerankedCandidate],
    *,
    threshold: float | None,
    threshold_version: str | None = None,
) -> AbstentionDecision:
    """Decide whether generation may run for the reranked candidates.

    ``threshold`` is the configured abstention threshold; ``None`` means
    explicitly unset (D-P5-01) and disables the gate. Equal-to-threshold
    passes: FR-RET-5 refuses only *below* threshold.
    """
    gate_enabled = threshold is not None
    version = threshold_version if threshold_version is not None else ABSTENTION_UNCALIBRATED

    if not reranked:
        return AbstentionDecision(
            answerable=False, reason="no_candidates", top_score=None,
            threshold=threshold, threshold_version=version, gate_enabled=gate_enabled,
        )

    top = _top_reranked(reranked)
    score = top.rerank_score if top is not None else None
    if not _valid_score(score):
        return AbstentionDecision(
            answerable=False, reason="invalid_score", top_score=None,
            threshold=threshold, threshold_version=version, gate_enabled=gate_enabled,
        )
    top_score = float(score)

    if not gate_enabled:
        return AbstentionDecision(
            answerable=True, reason="gate_disabled_uninitialized", top_score=top_score,
            threshold=None, threshold_version=ABSTENTION_UNCALIBRATED, gate_enabled=False,
        )
    if top_score < threshold:  # type: ignore[operator]
        return AbstentionDecision(
            answerable=False, reason="below_threshold", top_score=top_score,
            threshold=threshold, threshold_version=version, gate_enabled=True,
        )
    return AbstentionDecision(
        answerable=True, reason="at_or_above_threshold", top_score=top_score,
        threshold=threshold, threshold_version=version, gate_enabled=True,
    )


def calibration_trace(
    decision: AbstentionDecision,
    reranked: Sequence[RerankedCandidate],
) -> dict:
    """Persist-ready trace for P5 threshold calibration.

    Carries every candidate's rerank score/rank plus the decision facts; the
    ``answerability_label`` slot is joined later from labeled gold-set data —
    it is never inferred from P0 score-range probes or synthetic fixtures.
    """
    ordered = sorted(reranked, key=lambda c: c.rerank_rank)
    return {
        "answerable": decision.answerable,
        "reason": decision.reason,
        "top_score": decision.top_score,
        "threshold": decision.threshold,
        "threshold_version": decision.threshold_version,
        "gate_enabled": decision.gate_enabled,
        "answerability_label": None,
        "candidate_scores": [
            {
                "rerank_rank": c.rerank_rank,
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "rerank_score": c.rerank_score,
            }
            for c in ordered
        ],
    }