"""P3-T07 LLM-free retrieval metrics: chunk/page Recall@8 and MRR from stored traces.

Documented formulas (D-F11, PRD §4):

- **Recall@k (chunk level, binary per item)**: ``1.0`` when at least one gold
  chunk id appears in the final ``k`` rerank results (stored ``rerank_rank``
  order is authoritative; metrics never re-rank), else ``0.0``. Multiple valid
  sources: any single hit counts.
- **Recall@k (page level)**: ``1.0`` when any candidate's page span
  ``[page_start, page_end]`` overlaps any gold ``page_no`` inside the final
  ``k`` window, else ``0.0``.
- **MRR**: ``1 / rank`` of the first gold chunk in the stored rerank order,
  ``0.0`` when no gold chunk appears; the corpus MRR is the mean over items.
- **Missing final eight**: when a trace stores fewer than ``k`` candidates the
  metric evaluates against the stored list length — it is never padded.
- **Unanswerable items** (empty ``expected_sources``) are excluded from every
  denominator and reported separately as ``unanswerable_total``.
- **Missing traces**: an answerable item with no stored trace counts as a
  conservative miss (hit ``False``, RR ``0.0``) and is reported as
  ``missing_trace_total`` — a broken pipeline can never inflate the metrics.
- **Zero denominators**: when no item is evaluable for a level the metric is
  ``None`` (JSON ``null``), never a division error.
- **Sources with ``chunk_ids: null``** (chunk-level gold not yet established,
  gold schema) contribute page-level gold only; their chunk metric is ``None``.

Replay is byte-stable: ``report_to_json`` serializes with sorted keys and
fixed separators, so the same traces always produce identical bytes. No LLM,
no gateway, no network — pure computation over stored traces.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

DEFAULT_K = 8  # PRD §4: Recall@8 on the final eight rerank results.


@dataclass(frozen=True)
class ItemMetrics:
    """Per-question diagnostics for one gold item."""

    item_id: str
    category: str
    language: str
    document_ids: tuple[int, ...]
    chunk_hit: bool | None
    page_hit: bool | None
    reciprocal_rank: float | None
    final_count: int
    missing_trace: bool
    unanswerable: bool


@dataclass(frozen=True)
class MetricsReport:
    """Corpus metrics, denominators, per-item diagnostics, and slices."""

    k: int
    dataset: str
    items_total: int
    items_evaluated_chunk: int
    items_evaluated_page: int
    unanswerable_total: int
    missing_trace_total: int
    recall_at_k_chunk: float | None
    recall_at_k_page: float | None
    mrr: float | None
    per_item: tuple[ItemMetrics, ...] = field(default_factory=tuple)
    slices: dict[str, dict[str, dict[str, object]]] = field(default_factory=dict)


def _ordered_chunk_ids(candidates: Sequence[Mapping]) -> list[str]:
    """Chunk ids in stored rerank order (rerank_rank when present, else list order)."""
    entries = list(candidates)
    if entries and all("rerank_rank" in entry for entry in entries):
        entries = sorted(entries, key=lambda entry: entry["rerank_rank"])
    return [str(entry["chunk_id"]) for entry in entries]


def _page_span(entry: Mapping) -> tuple[int, int]:
    start = int(entry["page_start"])
    end = entry.get("page_end")
    return start, start if end is None else max(start, int(end))


def chunk_recall(ranked_chunk_ids: Sequence[str], gold_chunk_ids: set[str], k: int = DEFAULT_K) -> float | None:
    """Binary chunk-level Recall@k: any gold chunk inside the final ``k`` ranks."""
    if not gold_chunk_ids:
        return None  # zero denominator: no chunk-level gold for this item
    return 1.0 if gold_chunk_ids & set(ranked_chunk_ids[:k]) else 0.0


def page_recall(candidates: Sequence[Mapping], gold_pages: set[int], k: int = DEFAULT_K) -> float | None:
    """Binary page-level Recall@k: any candidate page span overlaps a gold page."""
    if not gold_pages:
        return None  # zero denominator: no page-level gold for this item
    for entry in candidates[:k]:
        start, end = _page_span(entry)
        if any(start <= page <= end for page in gold_pages):
            return 1.0
    return 0.0


def reciprocal_rank(ranked_chunk_ids: Sequence[str], gold_chunk_ids: set[str]) -> float | None:
    """1 / rank of the first gold chunk in stored order; 0.0 when absent."""
    if not gold_chunk_ids:
        return None  # zero denominator: no chunk-level gold for this item
    for position, chunk_id in enumerate(ranked_chunk_ids, start=1):
        if chunk_id in gold_chunk_ids:
            return 1.0 / position
    return 0.0


def _slice_entry(items: Sequence[ItemMetrics]) -> dict[str, object]:
    chunk_hits = [item.chunk_hit for item in items if item.chunk_hit is not None]
    page_hits = [item.page_hit for item in items if item.page_hit is not None]
    ranks = [item.reciprocal_rank for item in items if item.reciprocal_rank is not None]
    return {
        "n": len(items),
        "recall_at_k_chunk": sum(chunk_hits) / len(chunk_hits) if chunk_hits else None,
        "recall_at_k_page": sum(page_hits) / len(page_hits) if page_hits else None,
        "mrr": sum(ranks) / len(ranks) if ranks else None,
    }


def compute_metrics(
    gold_items: Sequence[Mapping],
    traces_by_item: Mapping[str, Sequence[Mapping]],
    *,
    k: int = DEFAULT_K,
) -> MetricsReport:
    """Compute chunk/page Recall@k and MRR from stored traces, no LLM calls."""
    per_item: list[ItemMetrics] = []
    chunk_hits: list[float] = []
    page_hits: list[float] = []
    ranks: list[float] = []
    unanswerable_total = 0
    missing_trace_total = 0

    for item in gold_items:
        item_id = str(item["id"])
        sources = list(item.get("expected_sources") or [])
        unanswerable = len(sources) == 0
        if unanswerable:
            unanswerable_total += 1
        chunk_gold: set[str] = set()
        page_gold: set[int] = set()
        document_ids: set[int] = set()
        for source in sources:
            document_ids.add(int(source["document_id"]))
            page_gold.add(int(source["page_no"]))
            for chunk_id in source.get("chunk_ids") or []:
                chunk_gold.add(str(chunk_id))

        candidates = list(traces_by_item.get(item_id) or [])
        missing_trace = item_id not in traces_by_item and not unanswerable
        if missing_trace:
            missing_trace_total += 1
            ranked: list[str] = []
        else:
            ranked = _ordered_chunk_ids(candidates)

        if unanswerable:
            chunk_hit: bool | None = None
            page_hit: bool | None = None
            rr: float | None = None
        elif missing_trace:
            # Conservative miss: the pipeline produced nothing for this item.
            chunk_hit = False if chunk_gold else None
            page_hit = False if page_gold else None
            rr = 0.0 if chunk_gold else None
        else:
            chunk_hit = chunk_recall(ranked, chunk_gold, k) if chunk_gold else None
            page_hit = page_recall(candidates, page_gold, k) if page_gold else None
            rr = reciprocal_rank(ranked, chunk_gold) if chunk_gold else None

        if chunk_hit is not None:
            chunk_hits.append(chunk_hit)
        if page_hit is not None:
            page_hits.append(page_hit)
        if rr is not None:
            ranks.append(rr)

        per_item.append(
            ItemMetrics(
                item_id=item_id,
                category=str(item.get("category", "")),
                language=str(item.get("language", "")),
                document_ids=tuple(sorted(document_ids)),
                chunk_hit=chunk_hit,
                page_hit=page_hit,
                reciprocal_rank=rr,
                final_count=len(candidates),
                missing_trace=missing_trace,
                unanswerable=unanswerable,
            )
        )

    slices: dict[str, dict[str, dict[str, object]]] = {"category": {}, "language": {}, "document": {}}
    for metric in per_item:
        if metric.unanswerable:
            continue
        slices["category"].setdefault(metric.category, []).append(metric)
        slices["language"].setdefault(metric.language, []).append(metric)
        for document_id in metric.document_ids:
            slices["document"].setdefault(str(document_id), []).append(metric)
    resolved_slices: dict[str, dict[str, dict[str, object]]] = {}
    for dimension, groups in slices.items():
        resolved_slices[dimension] = {
            key: _slice_entry(grouped) for key, grouped in sorted(groups.items())
        }

    dataset = str(gold_items[0].get("dataset", "")) if gold_items else ""
    return MetricsReport(
        k=k,
        dataset=dataset,
        items_total=len(per_item),
        items_evaluated_chunk=len(chunk_hits),
        items_evaluated_page=len(page_hits),
        unanswerable_total=unanswerable_total,
        missing_trace_total=missing_trace_total,
        recall_at_k_chunk=sum(chunk_hits) / len(chunk_hits) if chunk_hits else None,
        recall_at_k_page=sum(page_hits) / len(page_hits) if page_hits else None,
        mrr=sum(ranks) / len(ranks) if ranks else None,
        per_item=tuple(per_item),
        slices=resolved_slices,
    )


def report_to_json(report: MetricsReport) -> str:
    """Byte-stable serialization: sorted keys, fixed separators, ASCII output."""
    payload = {
        "k": report.k,
        "dataset": report.dataset,
        "items_total": report.items_total,
        "items_evaluated_chunk": report.items_evaluated_chunk,
        "items_evaluated_page": report.items_evaluated_page,
        "unanswerable_total": report.unanswerable_total,
        "missing_trace_total": report.missing_trace_total,
        "recall_at_k_chunk": report.recall_at_k_chunk,
        "recall_at_k_page": report.recall_at_k_page,
        "mrr": report.mrr,
        "per_item": [
            {
                "item_id": metric.item_id,
                "category": metric.category,
                "language": metric.language,
                "document_ids": list(metric.document_ids),
                "chunk_hit": metric.chunk_hit,
                "page_hit": metric.page_hit,
                "reciprocal_rank": metric.reciprocal_rank,
                "final_count": metric.final_count,
                "missing_trace": metric.missing_trace,
                "unanswerable": metric.unanswerable,
            }
            for metric in report.per_item
        ],
        "slices": report.slices,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


__all__ = [
    "DEFAULT_K",
    "ItemMetrics",
    "MetricsReport",
    "chunk_recall",
    "compute_metrics",
    "page_recall",
    "reciprocal_rank",
    "report_to_json",
]