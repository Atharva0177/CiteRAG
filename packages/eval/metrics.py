"""P5-T02: full evaluation metric harness (PRD §4, D-F11).

Composes the existing pure metric modules into the complete P5 report:

- **retrieval** — chunk/page Recall@8 and MRR from stored traces via
  :mod:`packages.eval.retrieval_metrics` (LLM-free, conservative misses).
- **citations** — precision, recall (displayed factual claims carrying at
  least one citation chip), and unsupported claim rate via
  :mod:`packages.eval.citation_metrics` plus :func:`citation_recall`.
- **refusal accuracy** — unanswerable gold items correctly refused; the
  denominator is every unanswerable gold item (a missing record counts
  against — a broken pipeline can never inflate the metric). Over-refusals
  of answerable items are reported separately and never enter the
  denominator.
- **answer correctness** — Ultra judge scores (0..1) over answered items.
  With no judge input the status is ``not_judged`` and the value ``None``:
  the harness never invents a correctness number (replay runs stay
  judge-free by design).
- **latency** — per-stage p50/p95 (nearest-rank percentiles) with the
  answer and refusal populations and their denominators separated;
  failures are counted, never folded into either population. ``total`` is
  the question-to-verified-answer latency the PRD p95 gate applies to.
- **slices** — language-level latency and refusal breakdowns so hi/mr
  results stay separate (D-F11).

:func:`reconcile` re-derives every aggregate from the per-question rows and
returns violations for any mismatch (TASKS.md Verify: reconcile aggregates
to per-question rows). Serialization is byte-stable (sorted keys, fixed
separators, ASCII). No LLM, no gateway, no network.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from packages.eval.citation_metrics import (
    citation_coverage,
    citation_precision,
    unsupported_claim_rate,
)
from packages.eval.retrieval_metrics import DEFAULT_K, compute_metrics, report_to_json

__all__ = [
    "FullReport",
    "STAGES",
    "answer_correctness",
    "citation_recall",
    "compute_full_metrics",
    "latency_summary",
    "percentile",
    "reconcile",
    "refusal_accuracy",
]

STAGES = ("rewriting", "retrieving", "reranking", "verifying", "answering", "total")

# ---------------------------------------------------------------------------
# Percentiles
# ---------------------------------------------------------------------------


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile: the ``ceil(q/100 * n)``-th sorted value.

    Deterministic and hand-computable; ``None`` for an empty population.
    """
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(q / 100.0 * len(ordered))
    return float(ordered[max(1, min(rank, len(ordered))) - 1])


# ---------------------------------------------------------------------------
# Latency
# ---------------------------------------------------------------------------


def _population(records: Sequence[Mapping[str, Any]], outcome: str) -> list[Mapping[str, Any]]:
    return [record for record in records if record.get("outcome") == outcome]


def _stage_summary(population: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    stages: dict[str, Any] = {}
    for stage in STAGES:
        values = [
            float((record.get("trace") or {}).get("latency_ms", {}).get(stage))
            for record in population
            if (record.get("trace") or {}).get("latency_ms", {}).get(stage) is not None
        ]
        stages[stage] = {
            "n": len(values),
            "p50": percentile(values, 50),
            "p95": percentile(values, 95),
        }
    return {"n": len(population), "stages": stages}


def latency_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per-stage p50/p95 with answer/refusal populations separated."""
    return {
        "answer": _stage_summary(_population(records, "answer")),
        "refusal": _stage_summary(_population(records, "refusal")),
        "failures": sum(1 for record in records if record.get("outcome") == "failure"),
    }


def _latency_by_language(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    by_language: dict[str, dict[str, Any]] = {}
    languages = sorted({str(record.get("language") or "") for record in records})
    for language in languages:
        subset = [record for record in records if str(record.get("language") or "") == language]
        by_language[language] = {
            "answer": _stage_summary(_population(subset, "answer")),
            "refusal": _stage_summary(_population(subset, "refusal")),
        }
    return by_language


# ---------------------------------------------------------------------------
# Citation recall
# ---------------------------------------------------------------------------


def _displayed_claims(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    answer_json = record.get("answer_json") or {}
    claims: list[dict[str, Any]] = []
    for paragraph in answer_json.get("paragraphs") or []:
        for sentence in paragraph or []:
            if sentence.get("type") == "claim":
                claims.append(sentence)
    return claims


def _claim_indices(record: Mapping[str, Any]) -> list[int]:
    """Displayed claim indices, falling back to display position (audit rule)."""
    indices: list[int] = []
    for position, sentence in enumerate(_displayed_claims(record)):
        claim_index = sentence.get("claim_index")
        indices.append(int(claim_index) if claim_index is not None else position)
    return indices


def _cited_claim_indices(record: Mapping[str, Any]) -> set[int]:
    answer_json = record.get("answer_json") or {}
    cited: set[int] = set()
    for chip in answer_json.get("citations") or []:
        claim_index = chip.get("claim_index")
        if claim_index is not None:
            cited.add(int(claim_index))
    return cited


def citation_recall(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Fraction of displayed factual claims carrying at least one citation chip."""
    claims = cited_claims = 0
    per_record: list[dict[str, Any]] = []
    for record in records:
        if record.get("outcome") != "answer" or not record.get("answer_json"):
            continue
        indices = _claim_indices(record)
        cited = _cited_claim_indices(record)
        record_cited = sum(1 for index in indices if index in cited)
        claims += len(indices)
        cited_claims += record_cited
        per_record.append({"item_id": record.get("item_id"), "claims": len(indices), "cited": record_cited})
    return {
        "recall": (cited_claims / claims) if claims else None,
        "claims": claims,
        "cited_claims": cited_claims,
        "per_record": per_record,
    }


# ---------------------------------------------------------------------------
# Refusal accuracy
# ---------------------------------------------------------------------------


def _outcome_by_item(records: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    return {str(record.get("item_id")): str(record.get("outcome")) for record in records}


def refusal_accuracy(
    records: Sequence[Mapping[str, Any]],
    gold_items: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Unanswerable gold items correctly refused; over-refusals reported apart.

    Denominator: every unanswerable gold item (empty ``expected_sources``).
    A missing corpus record counts against the metric — it is listed in
    ``no_record`` and never excluded.
    """
    outcomes = _outcome_by_item(records)
    unanswerable_total = correctly_refused = 0
    incorrectly_answered: list[str] = []
    no_record: list[str] = []
    over_refusals: list[str] = []
    for item in gold_items:
        item_id = str(item["id"])
        unanswerable = len(item.get("expected_sources") or []) == 0
        outcome = outcomes.get(item_id)
        if unanswerable:
            unanswerable_total += 1
            if outcome is None:
                no_record.append(item_id)
            elif outcome == "refusal":
                correctly_refused += 1
            else:
                incorrectly_answered.append(item_id)
        elif outcome == "refusal":
            over_refusals.append(item_id)
    return {
        "accuracy": (correctly_refused / unanswerable_total) if unanswerable_total else None,
        "unanswerable_total": unanswerable_total,
        "correctly_refused": correctly_refused,
        "incorrectly_answered": incorrectly_answered,
        "no_record": no_record,
        "over_refusals": over_refusals,
    }


# ---------------------------------------------------------------------------
# Answer correctness (judge)
# ---------------------------------------------------------------------------


def answer_correctness(
    records: Sequence[Mapping[str, Any]],
    judge_scores: Mapping[str, float] | None,
) -> dict[str, Any]:
    """Judge-score mean over answered items; explicit ``not_judged`` status.

    The harness never fabricates a correctness number: without judge input
    the status is ``not_judged`` and the value ``None``.
    """
    answered = [str(record.get("item_id")) for record in records if record.get("outcome") == "answer"]
    scores = dict(judge_scores or {})
    judged = {item_id: scores[item_id] for item_id in answered if item_id in scores}
    missing_items = [item_id for item_id in answered if item_id not in scores]
    if not scores:
        status = "not_judged"
    elif missing_items:
        status = "partial"
    else:
        status = "complete"
    return {
        "correctness": (sum(judged.values()) / len(judged)) if judged else None,
        "judged": len(judged),
        "total_answered": len(answered),
        "missing_items": missing_items,
        "status": status,
    }


# ---------------------------------------------------------------------------
# Full report
# ---------------------------------------------------------------------------


def _retrieval_payload(gold_items, records, k):
    # An empty retrieval list is a conservative miss (no stored trace), never
    # a silently zero-denominator item.
    traces_by_item = {
        str(record.get("item_id")): list((record.get("trace") or {}).get("retrieved") or [])
        for record in records
        if (record.get("trace") or {}).get("retrieved")
    }
    report = compute_metrics(gold_items, traces_by_item, k=k)
    return report


@dataclass(frozen=True)
class FullReport:
    """Complete P5 metric report: payload dict + byte-stable serialization."""

    data: dict[str, Any] = field(default_factory=dict)

    def payload(self) -> dict[str, Any]:
        return self.data

    def to_json(self) -> str:
        return json.dumps(self.data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_full_metrics(
    gold_items: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
    *,
    judge_scores: Mapping[str, float] | None = None,
    k: int = DEFAULT_K,
) -> FullReport:
    """Compose retrieval, citation, refusal, correctness, and latency metrics."""
    precision = citation_precision(records)
    precision_by_item = {
        str(entry["item_id"]): entry for entry in precision.get("per_record") or []
    }
    rows = _per_item_rows_with_precision(records, precision_by_item)

    retrieval_report = _retrieval_payload(gold_items, records, k)
    latency = latency_summary(records)
    latency["by_language"] = _latency_by_language(records)

    payload: dict[str, Any] = {
        "k": k,
        "retrieval": json.loads(report_to_json(retrieval_report)),
        "citations": {
            "precision": precision,
            "recall": citation_recall(records),
            "unsupported": unsupported_claim_rate(records),
            "coverage": citation_coverage(records),
        },
        "refusal": refusal_accuracy(records, gold_items),
        "correctness": answer_correctness(records, judge_scores),
        "latency": latency,
        "counts": {
            "records": len(records),
            "answers": sum(1 for r in records if r.get("outcome") == "answer"),
            "refusals": sum(1 for r in records if r.get("outcome") == "refusal"),
            "failures": sum(1 for r in records if r.get("outcome") == "failure"),
        },
        # Unanswerable gold ids: the reconciliation denominator source.
        "gold_unanswerable": [
            str(item["id"]) for item in gold_items if not (item.get("expected_sources") or [])
        ],
        "per_item": rows,
    }
    return FullReport(data=payload)


def _per_item_rows_with_precision(
    records: Sequence[Mapping[str, Any]],
    precision_by_item: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for record in records:
        item_id = str(record.get("item_id"))
        entry = precision_by_item.get(item_id) or {}
        is_answer = record.get("outcome") == "answer" and bool(record.get("answer_json"))
        indices = _claim_indices(record) if is_answer else []
        cited = _cited_claim_indices(record) if is_answer else set()
        answer_json = record.get("answer_json") or {}
        rows.append({
            "item_id": item_id,
            "outcome": record.get("outcome"),
            "claims": len(indices),
            "cited_claims": sum(1 for index in indices if index in cited),
            # citation_metrics' per-record breakdown carries only ``matched``;
            # the displayed-chip count is the record's own citation list.
            "chips": len(answer_json.get("citations") or []) if is_answer else 0,
            "chips_matched": int(entry.get("matched", 0)) if entry else 0,
            "latency_total": (record.get("trace") or {}).get("latency_ms", {}).get("total"),
        })
    return rows


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


def reconcile(payload: Mapping[str, Any]) -> list[str]:
    """Re-derive aggregates from per-question rows; return violation strings.

    An honest report yields an empty list. Any mismatch between a reported
    aggregate and its per-question derivation is a violation (the P5 gate
    must never ship unreconciled numbers).
    """
    violations: list[str] = []
    rows = payload.get("per_item") or []
    citations = payload.get("citations") or {}

    total_claims = sum(int(row.get("claims", 0)) for row in rows)
    total_cited = sum(int(row.get("cited_claims", 0)) for row in rows)
    recall_reported = (citations.get("recall") or {}).get("recall")
    recall_expected = (total_cited / total_claims) if total_claims else None
    if recall_reported != recall_expected:
        violations.append(
            f"citation_recall: reported {recall_reported!r}, per-question derivation {recall_expected!r}"
        )

    total_chips = sum(int(row.get("chips", 0)) for row in rows)
    total_matched = sum(int(row.get("chips_matched", 0)) for row in rows)
    precision_reported = (citations.get("precision") or {}).get("precision")
    precision_expected = (total_matched / total_chips) if total_chips else None
    if precision_reported != precision_expected:
        violations.append(
            f"citation_precision: reported {precision_reported!r}, per-question derivation {precision_expected!r}"
        )

    refusal = payload.get("refusal") or {}
    refusal_rows = [row for row in rows if _row_unanswerable(payload, row)]
    correctly_refused = sum(1 for row in refusal_rows if row.get("outcome") == "refusal")
    unanswerable_total = int(refusal.get("unanswerable_total", 0))
    if unanswerable_total != len(refusal_rows) + len(refusal.get("no_record") or []):
        violations.append(
            f"refusal denominators: unanswerable_total {unanswerable_total} does not match "
            f"per-question rows {len(refusal_rows)} + no_record {len(refusal.get('no_record') or [])}"
        )
    accuracy_reported = refusal.get("accuracy")
    accuracy_expected = (correctly_refused / unanswerable_total) if unanswerable_total else None
    if accuracy_reported != accuracy_expected:
        violations.append(
            f"refusal_accuracy: reported {accuracy_reported!r}, per-question derivation {accuracy_expected!r}"
        )

    for population in ("answer", "refusal"):
        summary = (payload.get("latency") or {}).get(population) or {}
        expected_n = sum(1 for row in rows if row.get("outcome") == population)
        if int(summary.get("n", -1)) != expected_n:
            violations.append(
                f"latency.{population}: n {summary.get('n')} does not match per-question rows {expected_n}"
            )
        total_values = [
            float(row["latency_total"]) for row in rows
            if row.get("outcome") == population and row.get("latency_total") is not None
        ]
        reported_total = (summary.get("stages") or {}).get("total") or {}
        if reported_total.get("p95") != percentile(total_values, 95):
            violations.append(f"latency.{population}.total.p95 does not reconcile with per-question rows")
    return violations


def _row_unanswerable(payload: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether a per-question row belongs to the unanswerable gold population."""
    for item in payload.get("gold_unanswerable") or []:
        if str(item) == str(row.get("item_id")):
            return True
    return False
