"""P3-T08 retrieval error diagnosis: attribute each failed gold item to a stage.

Bare Recall/MRR drops do not say *why* retrieval failed. This module turns one
config's per-query stage records into an evidence-backed diagnosis, so the P3
gate can report causes instead of symptoms. Every answerable gold item receives
exactly one category from a closed set:

- ``missing_trace``       — the harness produced no record for the item (conservative miss).
- ``empty_scope``         — the item's document scope resolved to no indexed documents.
- ``chunk_gold_absent``   — chunk-level gold was never established (all ``chunk_ids`` null).
- ``quote_not_in_corpus`` — a gold quote is absent from the document's stored data,
  block text and chunk text alike (parsing/chunking cause).
- ``retrieval_miss``      — the gold chunk is outside both top-40 retriever lists.
- ``fusion_demoted``      — retrieved in a top-40 but dropped by fusion (outside fused top-30,
                            or truncated by the fused top-8 window when rerank is off).
- ``rerank_demoted``      — fused but pushed outside the final eight by the rerank stage.
- ``page_only_miss``      — the gold chunk is in the final eight but the page span misses.
- ``success``             — the gold chunk is in the final ``k`` (and the page span, when checked).

Cause precedence is deliberate: a missing quote (a parsing/chunking defect)
outranks any retrieval-stage attribution, because a gold quote that is not in
the corpus cannot be retrieved no matter how good the ranker is.

Stage-record ids are compound ``"<document_id>:<chunk_id>"`` keys: chunk ids
repeat across documents (``chunk-0000`` exists in doc 1 and doc 2), so a bare
chunk id would match the wrong document's retrieval.

Pure computation — no gateway, no hosted calls, no network.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from apps.api.services.retrieval.rerank import RERANK_OUTPUT_TOP_K
from packages.eval.ablate_retrieval import CONFIGS

CATEGORIES = frozenset(
    {
        "success",
        "missing_trace",
        "chunk_gold_absent",
        "quote_not_in_corpus",
        "retrieval_miss",
        "fusion_demoted",
        "rerank_demoted",
        "page_only_miss",
        "empty_scope",
    }
)

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class StageRecord:
    """Per-query stage membership for one item, as compound ``doc:chunk`` ids.

    A ``None`` id tuple means that stage never ran for this config (e.g. the
    dense list under ``no_hybrid_lexical``); an empty tuple means it ran and
    returned nothing.
    """

    item_id: str
    dense_ids: tuple[str, ...] | None
    lexical_ids: tuple[str, ...] | None
    fused_ids: tuple[str, ...] | None
    final_ids: tuple[str, ...]
    reranked: bool
    empty_scope: bool


@dataclass(frozen=True)
class ErrorRecord:
    """One item's diagnosis: its category plus stage evidence."""

    item_id: str
    category: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ErrorReport:
    """Corpus-wide error diagnosis: totals, category counts, per-item records."""

    items_total: int
    unanswerable_total: int
    counts: dict[str, int]
    records: tuple[ErrorRecord, ...]

    def to_json(self) -> str:
        """Byte-stable serialization: sorted keys, fixed separators, ASCII output."""
        payload = {
            "items_total": self.items_total,
            "unanswerable_total": self.unanswerable_total,
            "counts": {category: self.counts.get(category, 0) for category in sorted(CATEGORIES)},
            "records": [
                {"item_id": record.item_id, "category": record.category, "detail": record.detail}
                for record in self.records
            ],
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _normalize(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _quote_found(
    document_id: int,
    quote: str,
    chunk_texts: Mapping[tuple[int, str], str],
    block_texts: Mapping[tuple[int, int], str] | None = None,
) -> bool:
    """True when the whitespace-normalized quote is stored data of ``document_id``.

    The gold contract (``packages/eval/gold/README.md``, "Quote conventions")
    stores quotes verbatim against **block** text — table quotes keep the
    parser's LaTeX cell separators (``&``), while the chunking pipeline renders
    those tables with pipe separators. A chunk-only check therefore rejects
    every table quote that is perfectly retrievable, which is what P3-T08
    Finding 3 measured. Integrity is established when the quote appears in any
    stored surface of the document: chunk text (the retrieval surface) or, when
    supplied, block text (the provenance surface the quotes are written
    against).
    """
    needle = _normalize(quote)
    if not needle:
        return True  # nothing to verify
    for (doc, _chunk_id), text in chunk_texts.items():
        if doc == document_id and needle in _normalize(text):
            return True
    if block_texts:
        for (doc, _block_id), text in block_texts.items():
            if doc == document_id and needle in _normalize(text):
                return True
    return False


def _first_rank(ids: Sequence[str], gold_keys: set[str]) -> int:
    for key in gold_keys:
        if key in ids:
            return ids.index(key) + 1
    return -1


def _attribute_stage(
    record: StageRecord,
    gold_keys: set[str],
    plain_chunk_ids: list[str],
    *,
    k: int,
    page_hit: bool | None,
) -> tuple[str, dict[str, Any]]:
    final_ids = record.final_ids
    if gold_keys & set(final_ids[:k]):
        if page_hit is False:
            return "page_only_miss", {}
        return "success", {}

    dense_hit = record.dense_ids is not None and bool(gold_keys & set(record.dense_ids))
    lexical_hit = record.lexical_ids is not None and bool(gold_keys & set(record.lexical_ids))
    if not (dense_hit or lexical_hit):
        return "retrieval_miss", {"gold_chunk_ids": plain_chunk_ids}

    fused_ids = record.fused_ids
    in_fused = fused_ids is not None and bool(gold_keys & set(fused_ids))
    if fused_ids is not None and not in_fused:
        # Retrieved in a top-40 but fusion dropped it (outside the fused top-30).
        detail: dict[str, Any] = {}
        if dense_hit:
            detail["dense_rank"] = _first_rank(record.dense_ids, gold_keys)
        elif lexical_hit:
            detail["lexical_rank"] = _first_rank(record.lexical_ids, gold_keys)
        return "fusion_demoted", detail

    # Fused (or fusion not recorded) but outside the final eight.
    detail = {}
    if in_fused:
        detail["fused_rank"] = _first_rank(fused_ids, gold_keys)
    if record.reranked:
        return "rerank_demoted", detail
    # No rerank stage: the fused top-k window truncated the gold chunk.
    return "fusion_demoted", detail


def analyze_errors(
    gold_items: Sequence[Mapping],
    records_by_item: Mapping[str, StageRecord],
    chunk_texts: Mapping[tuple[int, str], str],
    *,
    k: int = RERANK_OUTPUT_TOP_K,
    page_hits_by_item: Mapping[str, bool] | None = None,
    block_texts: Mapping[tuple[int, int], str] | None = None,
) -> ErrorReport:
    """Diagnose every answerable gold item from its stage record.

    ``page_hits_by_item`` is optional: when supplied, an item whose gold chunk
    is in the final ``k`` but whose page span misses is reported as
    ``page_only_miss`` instead of ``success``.

    ``block_texts`` is optional: when supplied, a gold quote stored verbatim
    against block text (the documented quote convention) counts as present even
    if the chunking pipeline rendered the block differently — see
    :func:`_quote_found`.
    """
    counts: dict[str, int] = {category: 0 for category in CATEGORIES}
    records: list[ErrorRecord] = []
    unanswerable_total = 0

    for item in gold_items:
        item_id = str(item["id"])
        sources = list(item.get("expected_sources") or [])
        if not sources:
            unanswerable_total += 1
            continue

        gold_keys: set[str] = set()
        plain_chunk_ids: list[str] = []
        page_gold: list[int] = []
        for source in sources:
            document_id = int(source["document_id"])
            page_no = int(source["page_no"])
            if page_no not in page_gold:
                page_gold.append(page_no)
            for chunk_id in source.get("chunk_ids") or []:
                gold_keys.add(f"{document_id}:{chunk_id}")
                plain_chunk_ids.append(str(chunk_id))

        record = records_by_item.get(item_id)
        if record is None:
            category, detail = "missing_trace", {}
        elif record.empty_scope:
            category, detail = "empty_scope", {}
        elif not gold_keys:
            category, detail = "chunk_gold_absent", {"page_gold": page_gold}
        else:
            missing_quote_index = None
            for index, source in enumerate(sources):
                quote = source.get("quote")
                if quote and not _quote_found(
                    int(source["document_id"]), str(quote), chunk_texts, block_texts
                ):
                    missing_quote_index = index
                    break
            if missing_quote_index is not None:
                category, detail = "quote_not_in_corpus", {"missing_quote_source_index": missing_quote_index}
            else:
                page_hit = page_hits_by_item.get(item_id) if page_hits_by_item is not None else None
                category, detail = _attribute_stage(record, gold_keys, plain_chunk_ids, k=k, page_hit=page_hit)

        counts[category] += 1
        records.append(ErrorRecord(item_id=item_id, category=category, detail=detail))

    return ErrorReport(
        items_total=len(gold_items),
        unanswerable_total=unanswerable_total,
        counts=counts,
        records=tuple(records),
    )


def records_from_query_runs(
    config_name: str, runs_by_item: Mapping[str, Any]
) -> dict[str, StageRecord]:
    """Convert harness :class:`~packages.eval.ablate_retrieval.QueryRun` objects to stage records.

    Stage membership reflects which stages the config actually ran: a stage the
    config disables yields ``None`` (not an empty tuple), so error analysis never
    mistakes "this stage was off" for "this stage returned nothing".
    """
    config = CONFIGS[config_name]
    records: dict[str, StageRecord] = {}
    for item_id, run in runs_by_item.items():
        dense_ids = tuple(f"{c.document_id}:{c.chunk_id}" for c in run.dense) if config.dense else None
        lexical_ids = tuple(f"{c.document_id}:{c.chunk_id}" for c in run.lexical) if config.lexical else None
        fused_ids = tuple(f"{c.document_id}:{c.chunk_id}" for c in run.fused) if run.fused else None
        final_ids = tuple(f"{entry['document_id']}:{entry['chunk_id']}" for entry in run.final)
        records[item_id] = StageRecord(
            item_id=item_id,
            dense_ids=dense_ids,
            lexical_ids=lexical_ids,
            fused_ids=fused_ids,
            final_ids=final_ids,
            reranked=config.rerank,
            empty_scope=run.empty_scope,
        )
    return records


__all__ = [
    "CATEGORIES",
    "ErrorRecord",
    "ErrorReport",
    "StageRecord",
    "analyze_errors",
    "records_from_query_runs",
]