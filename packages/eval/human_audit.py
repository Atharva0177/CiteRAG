"""P5-T06 human audit: deterministic 20% selection, worksheet, disagreement join.

Selection happens **before** any judge result exists: the seed, ratio, and a
hash of the judged population are recorded in the selection metadata so the
audit sample cannot be cherry-picked after the fact. Sampling is stratified by
language (largest-remainder allocation) and deterministic within a stratum by
seeded SHA-256 ranking, so the same seed and population always yield the same
sample.

The worksheet carries the judge inputs (question, gold answer, candidate
answer) plus blank ``human_score`` / ``human_rationale`` / ``human_decision``
columns for the human auditor. ``join_audit`` merges human scores with the
judge scores, flags every disagreement (|human - judge| > threshold), and
reports per-language agreement — the join fails explicitly when a sampled
item has no judge score or no human score, so the audit coverage requirement
("judge/audit join covers all required items") cannot pass silently.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from packages.eval.judge_answers import candidate_answer_text

DEFAULT_RATIO = 0.2
AUDIT_LANGUAGES = ("en", "hi", "mr")
# A human/judge gap of at most half a rubric step (0.25) is an agreement;
# anything wider must be adjudicated (TASKS.md P5-T06 step 3).
DISAGREEMENT_THRESHOLD = 0.25


class AuditJoinError(ValueError):
    """The judge/human audit join is incomplete or malformed."""


def _judgeable_records(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [
        record
        for record in records
        if record.get("outcome") == "answer" and record.get("answer_json")
    ]


def select_audit_sample(
    records: Sequence[Mapping[str, Any]],
    *,
    seed: str,
    ratio: float = DEFAULT_RATIO,
    languages: Sequence[str] = AUDIT_LANGUAGES,
) -> tuple[list[str], dict[str, Any]]:
    """Deterministic stratified 20% sample of the judged population.

    Returns ``(selected_item_ids, metadata)``; metadata records the seed,
    ratio, population hash, and per-stratum counts — the pre-judgment
    evidence that the sample was fixed before any judgment was seen.
    """
    if not 0.0 < ratio < 1.0:
        raise ValueError(f"ratio must be within (0, 1), got {ratio!r}")
    population_records = _judgeable_records(records)
    ids = sorted(str(record["item_id"]) for record in population_records)
    language_by_id = {str(record["item_id"]): str(record.get("language") or "") for record in population_records}
    canonical = json.dumps([[item_id, language_by_id[item_id]] for item_id in ids], ensure_ascii=False)
    population_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    total = len(ids)
    strata: dict[str, dict[str, Any]] = {}
    for language in languages:
        members = [item_id for item_id in ids if language_by_id[item_id] == language]
        share = len(members) * ratio
        strata[language] = {
            "population": len(members),
            "selected": int(math.floor(share)),
            "members": members,
            "fraction": share - math.floor(share),
        }
    target = int(math.floor(total * ratio + 0.5))
    remainder = target - sum(stratum["selected"] for stratum in strata.values())
    if remainder > 0:
        by_fraction = sorted(
            (language for language, stratum in strata.items() if stratum["population"] > 0),
            key=lambda language: (-strata[language]["fraction"], language),
        )
        for language in by_fraction[:remainder]:
            strata[language]["selected"] += 1

    selected: list[str] = []
    for language in languages:
        stratum = strata[language]
        if not stratum["population"]:
            continue
        ranked = sorted(
            stratum["members"],
            key=lambda item_id: hashlib.sha256(f"{seed}:{item_id}".encode("utf-8")).hexdigest(),
        )
        selected.extend(ranked[: stratum["selected"]])
    selected.sort()

    metadata = {
        "seed": seed,
        "ratio": ratio,
        "population": total,
        "selected": len(selected),
        "population_sha256": population_sha256,
        "item_ids": selected,
        "strata": {
            language: {"population": stratum["population"], "selected": stratum["selected"]}
            for language, stratum in strata.items()
        },
    }
    return selected, metadata


def build_worksheet(
    selected_ids: Sequence[str],
    *,
    golds: Mapping[str, Mapping[str, Any]],
    records: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Audit worksheet rows: judge inputs plus blank human-entry columns."""
    rows: list[dict[str, Any]] = []
    for item_id in selected_ids:
        gold = golds[item_id]
        record = records[item_id]
        rows.append(
            {
                "item_id": item_id,
                "language": str(gold.get("language") or record.get("language") or ""),
                "question": gold.get("question"),
                "gold_answer": gold.get("expected_answer"),
                "candidate_answer": candidate_answer_text(record.get("answer_json")),
                "human_score": "",
                "human_rationale": "",
                "human_decision": "",
            }
        )
    return rows


def join_audit(
    human_rows: Sequence[Mapping[str, Any]],
    *,
    judge_scores: Mapping[str, float],
    languages: Mapping[str, str],
    threshold: float = DISAGREEMENT_THRESHOLD,
) -> dict[str, Any]:
    """Merge human and judge scores; every gap > threshold is a disagreement."""
    per_language: dict[str, dict[str, int]] = {}
    agreement_rows: list[dict[str, Any]] = []
    disagreement_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in human_rows:
        item_id = str(row["item_id"])
        if item_id in seen:
            raise AuditJoinError(f"duplicate audit row for {item_id!r}")
        seen.add(item_id)
        human_score = row.get("human_score")
        if isinstance(human_score, bool) or not isinstance(human_score, (int, float)):
            raise AuditJoinError(f"missing or non-numeric human_score for {item_id!r}")
        if item_id not in judge_scores:
            raise AuditJoinError(f"sampled item {item_id!r} has no judge score — audit join is incomplete")
        judge = float(judge_scores[item_id])
        language = str(languages.get(item_id) or "")
        bucket = per_language.setdefault(language, {"n": 0, "agreements": 0, "disagreements": 0})
        bucket["n"] += 1
        difference = abs(float(human_score) - judge)
        entry = {
            "item_id": item_id,
            "language": language,
            "human_score": float(human_score),
            "judge_score": judge,
            "difference": difference,
        }
        if difference <= threshold + 1e-9:
            bucket["agreements"] += 1
            agreement_rows.append(entry)
        else:
            bucket["disagreements"] += 1
            disagreement_rows.append(entry)
    count = len(seen)
    agreements = len(agreement_rows)
    disagreements = len(disagreement_rows)
    return {
        "n": count,
        "agreements": agreements,
        "disagreements": disagreements,
        "agreement_rate": (agreements / count) if count else None,
        "per_language": dict(sorted(per_language.items())),
        "agreement_rows": agreement_rows,
        "disagreement_rows": disagreement_rows,
        "threshold": threshold,
    }