"""P5-T02: input validation for the full evaluation harness.

Plain-dict validation (no pydantic in this repo): corpus records, judge
score rows, and the eval-run provenance block. Every guard raises a typed
error with the offending item id/field so a run fails loudly instead of
silently producing wrong numbers (D-F10: eval runs must be reproducible;
incomplete provenance fails explicitly).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "JudgeScoreError",
    "ProvenanceError",
    "RecordSchemaError",
    "validate_judge_scores",
    "validate_provenance",
    "validate_records",
]

REQUIRED_RECORD_KEYS = (
    "item_id",
    "question",
    "category",
    "language",
    "outcome",
    "answer_json",
    "verifier_records",
    "trace",
    "gold",
)

REQUIRED_MODELS = ("embed", "rerank", "answer", "verify")


class RecordSchemaError(ValueError):
    """A corpus record is missing keys, duplicated, or has a bad outcome."""


class JudgeScoreError(ValueError):
    """A judge score row is malformed (out of range or duplicated)."""


class ProvenanceError(ValueError):
    """Eval-run provenance is incomplete (config hash, git SHA, identities)."""


def validate_records(records: Sequence[Mapping[str, Any]]) -> None:
    """Every record carries the required keys, a valid outcome, unique item ids."""
    seen: set[str] = set()
    for record in records:
        item_id = str(record.get("item_id", ""))
        for key in REQUIRED_RECORD_KEYS:
            if key not in record:
                raise RecordSchemaError(f"record {item_id!r} missing key {key!r}")
        outcome = record.get("outcome")
        if outcome not in ("answer", "refusal", "failure"):
            raise RecordSchemaError(
                f"record {item_id!r} has outcome {outcome!r} (expected answer/refusal/failure)"
            )
        if outcome == "answer" and not record.get("answer_json"):
            raise RecordSchemaError(f"record {item_id!r} is an answer but carries no answer_json")
        if item_id in seen:
            raise RecordSchemaError(f"duplicate corpus record for item {item_id!r}")
        seen.add(item_id)


def validate_judge_scores(rows: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Judge rows ``{item_id, score}`` -> ``{item_id: score}``; range 0..1, unique ids."""
    scores: dict[str, float] = {}
    for row in rows:
        item_id = str(row.get("item_id", ""))
        score = row.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            raise JudgeScoreError(f"judge row for {item_id!r} has non-numeric score {score!r}")
        if not 0.0 <= float(score) <= 1.0:
            raise JudgeScoreError(f"judge score {score!r} for {item_id!r} outside [0, 1]")
        if item_id in scores:
            raise JudgeScoreError(f"duplicate judge score for item {item_id!r}")
        scores[item_id] = float(score)
    return scores


def validate_provenance(provenance: Mapping[str, Any]) -> None:
    """Eval-run provenance must be complete: hashes, real git SHA, model/prompt identity."""
    config_hash = str(provenance.get("config_hash") or "")
    if not config_hash:
        raise ProvenanceError("provenance incomplete: config_hash is empty")
    git_sha = str(provenance.get("git_sha") or "")
    if not git_sha or git_sha == "unknown":
        raise ProvenanceError(
            "provenance incomplete: git SHA unavailable — commit the tree or pass --git-sha"
        )
    for key in ("gold_sha256", "corpus_sha256"):
        value = str(provenance.get(key) or "")
        if len(value) != 64:
            raise ProvenanceError(f"provenance incomplete: {key} missing or malformed")
    models = provenance.get("models") or {}
    for role in REQUIRED_MODELS:
        if not str(models.get(role) or ""):
            raise ProvenanceError(f"provenance incomplete: model identity for {role!r} missing")
    if not provenance.get("prompt_versions"):
        raise ProvenanceError("provenance incomplete: prompt versions missing")
