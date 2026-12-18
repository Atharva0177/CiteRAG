"""P3-T08 RED tests: retrieval error diagnosis (offline, pure computation).

Error analysis attributes each failed gold item to a stage cause — pipeline
failure, parsing/chunking (gold quote absent from the corpus), retrieval miss
(gold chunk outside both top-40s), fusion demotion (outside the fused top-30),
or rerank demotion (fused but outside the final eight) — so the P3 gate can
report evidence-backed diagnoses instead of bare metric drops.

Stage-record ids are compound ``"<document_id>:<chunk_id>"`` keys because chunk
ids repeat across documents (``chunk-0000`` exists in doc 1 and doc 2), so a
bare chunk id would match the wrong document's retrieval.
"""
from __future__ import annotations

import json

from packages.eval.error_analysis import CATEGORIES, StageRecord, analyze_errors, records_from_query_runs


def make_record(
    item_id: str,
    *,
    dense_ids=None,
    lexical_ids=None,
    fused_ids=None,
    final_ids=(),
    reranked=False,
    empty_scope=False,
) -> StageRecord:
    return StageRecord(
        item_id=item_id,
        dense_ids=tuple(dense_ids) if dense_ids is not None else None,
        lexical_ids=tuple(lexical_ids) if lexical_ids is not None else None,
        fused_ids=tuple(fused_ids) if fused_ids is not None else None,
        final_ids=tuple(final_ids),
        reranked=reranked,
        empty_scope=empty_scope,
    )


def rec_same(item_id: str, key: str, *, reranked: bool = True) -> StageRecord:
    """A record where dense/lexical/fused/final all carry the single compound key."""
    ids = [key]
    return StageRecord(
        item_id=item_id,
        dense_ids=tuple(ids),
        lexical_ids=tuple(ids),
        fused_ids=tuple(ids),
        final_ids=tuple(ids),
        reranked=reranked,
        empty_scope=False,
    )


GOLD = [
    {
        "id": "g-001",
        "dataset": "test",
        "question": "q1",
        "language": "en",
        "category": "factoid",
        "document_scope": [1],
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [9],
                "chunk_ids": ["chunk-0000"],
                "quote": "the exact working hours sentence",
            }
        ],
    },
    {
        "id": "g-002",
        "dataset": "test",
        "question": "q2",
        "language": "hi",
        "category": "table",
        "document_scope": [2],
        "expected_sources": [
            {
                "document_id": 2,
                "page_no": 3,
                "block_ids": [1],
                "chunk_ids": ["chunk-0001"],
                "quote": "टेबल पंक्ति मान",
            }
        ],
    },
    {
        "id": "g-003",
        "dataset": "test",
        "question": "q3",
        "language": "en",
        "category": "unanswerable",
        "document_scope": [1],
        "expected_sources": [],
    },
    {
        "id": "g-004",
        "dataset": "test",
        "question": "q4",
        "language": "en",
        "category": "multi_passage",
        "document_scope": [1],
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 2,
                "block_ids": [4],
                "chunk_ids": None,  # chunk-level gold not established
                "quote": "a quote that exists in the corpus",
            }
        ],
    },
]

TEXTS = {
    (1, "chunk-0000"): "prefix the exact working hours sentence suffix",
    (2, "chunk-0001"): "टेबल पंक्ति मान 42",
    (1, "chunk-0009"): "a quote that exists in the corpus",
}


def test_categories_are_closed_set():
    assert set(CATEGORIES) == {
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


def test_success_when_gold_in_final():
    records = {"g-001": rec_same("g-001", "1:chunk-0000"), "g-002": rec_same("g-002", "2:chunk-0001")}
    report = analyze_errors(GOLD, records, TEXTS)
    by_id = {entry.item_id: entry.category for entry in report.records}
    assert by_id["g-001"] == "success"
    assert by_id["g-002"] == "success"
    assert report.counts["success"] == 2


def test_missing_trace_is_conservative_failure():
    report = analyze_errors(GOLD, {}, TEXTS)
    by_id = {entry.item_id: entry.category for entry in report.records}
    assert by_id["g-001"] == "missing_trace"
    assert report.counts["missing_trace"] >= 3  # g-001, g-002, g-004 (g-003 unanswerable excluded)


def test_gold_chunk_outside_both_top40s_is_retrieval_miss():
    records = {"g-001": rec_same("g-001", "1:chunk-0009"), "g-002": rec_same("g-002", "2:chunk-0009")}
    report = analyze_errors(GOLD[:2], records, TEXTS)
    assert report.counts["retrieval_miss"] == 2
    entry = next(r for r in report.records if r.item_id == "g-001")
    assert entry.detail["gold_chunk_ids"] == ["chunk-0000"]


def test_in_top40_but_outside_fused30_is_fusion_demoted():
    dense = ["1:chunk-0000"] + [f"1:fill{i}" for i in range(39)]
    fused = [f"1:fill{i}" for i in range(30)]
    final = [f"1:fill{i}" for i in range(8)]
    records = {
        "g-001": make_record("g-001", dense_ids=dense, fused_ids=fused, final_ids=final, reranked=True),
        "g-002": rec_same("g-002", "2:chunk-0001"),
    }
    report = analyze_errors(GOLD[:2], records, TEXTS)
    entry = next(r for r in report.records if r.item_id == "g-001")
    assert entry.category == "fusion_demoted"
    assert entry.detail["dense_rank"] == 1  # evidence: it WAS retrieved


def test_in_fused30_but_outside_final8_is_rerank_demoted():
    fused = [f"1:fill{i}" for i in range(8)] + ["1:chunk-0000"] + [f"1:fill{i}" for i in range(8, 22)]
    final = [f"1:tail{i}" for i in range(8)]  # gold at fused rank 9 -> outside final eight
    records = {
        "g-001": make_record("g-001", dense_ids=fused, fused_ids=fused, final_ids=final, reranked=True),
        "g-002": rec_same("g-002", "2:chunk-0001"),
    }
    report = analyze_errors(GOLD[:2], records, TEXTS)
    entry = next(r for r in report.records if r.item_id == "g-001")
    assert entry.category == "rerank_demoted"
    assert entry.detail["fused_rank"] == 9


def test_no_rerank_config_attributes_window_truncation_to_fusion():
    fused = [f"1:fill{i}" for i in range(8)] + ["1:chunk-0000"] + [f"1:fill{i}" for i in range(8, 22)]
    records = {
        "g-001": make_record("g-001", dense_ids=fused, fused_ids=fused, final_ids=fused[:8], reranked=False),
        "g-002": rec_same("g-002", "2:chunk-0001", reranked=False),
    }
    report = analyze_errors(GOLD[:2], records, TEXTS)
    entry = next(r for r in report.records if r.item_id == "g-001")
    # Gold at fused rank 9 with no rerank stage: the fused top-8 window truncated it.
    assert entry.category == "fusion_demoted"
    assert entry.detail["fused_rank"] == 9


def test_quote_absent_from_corpus_is_parsing_chunking_cause():
    records = {"g-001": rec_same("g-001", "1:chunk-0009"), "g-002": rec_same("g-002", "2:chunk-0001")}
    texts = dict(TEXTS)
    del texts[(1, "chunk-0000")]  # g-001's quote now unfindable anywhere
    report = analyze_errors(GOLD[:2], records, texts)
    entry = next(r for r in report.records if r.item_id == "g-001")
    assert entry.category == "quote_not_in_corpus"
    assert entry.detail["missing_quote_source_index"] == 0


def test_quote_match_is_whitespace_normalized():
    records = {"g-001": rec_same("g-001", "1:chunk-0000")}
    texts = {(1, "chunk-0000"): "prefix   the exact working\nhours\tsentence suffix"}
    report = analyze_errors(GOLD[:1], records, texts)
    assert report.counts["success"] == 1


def test_block_form_quote_passes_when_block_texts_supplied():
    """P3-T08 Finding 3: gold quotes are stored verbatim against block text.

    A table quote keeps the parser's LaTeX cell separators while the chunking
    pipeline renders the same table with pipe separators, so the quote is
    absent from chunk text yet perfectly valid provenance. With ``block_texts``
    supplied the integrity check must accept the block surface; without it the
    chunk-only verdict stands (backward compatibility).
    """
    gold = [
        {
            "id": "g-100",
            "dataset": "test",
            "question": "q-table",
            "language": "en",
            "category": "table",
            "document_scope": [1],
            "expected_sources": [
                {
                    "document_id": 1,
                    "page_no": 1,
                    "block_ids": [9],
                    "chunk_ids": ["chunk-0000"],
                    "quote": "Storage capacity & 8 litres",
                }
            ],
        }
    ]
    records = {"g-100": rec_same("g-100", "1:chunk-0000")}
    chunk_texts = {(1, "chunk-0000"): "Storage capacity | 8 litres rendered"}
    block_texts = {(1, 9): "\\begin{tabular} Storage capacity & 8 litres \\end{tabular}"}

    # Chunk-only check (block_texts omitted): the LaTeX-form quote is "missing".
    report = analyze_errors(gold, records, chunk_texts)
    assert report.records[0].category == "quote_not_in_corpus"

    # With the provenance surface supplied: the quote is stored data, item scores.
    report = analyze_errors(gold, records, chunk_texts, block_texts=block_texts)
    assert report.records[0].category == "success"


def test_chunk_gold_absent_when_all_chunk_ids_null():
    records = {"g-004": rec_same("g-004", "1:chunk-0009")}
    report = analyze_errors([GOLD[3]], records, TEXTS)
    entry = report.records[0]
    assert entry.category == "chunk_gold_absent"
    assert entry.detail["page_gold"] == [2]


def test_unanswerable_items_excluded_from_categories():
    records = {"g-001": rec_same("g-001", "1:chunk-0000")}
    report = analyze_errors(GOLD, records, TEXTS)
    assert all(entry.item_id != "g-003" for entry in report.records)
    assert report.unanswerable_total == 1


def test_empty_scope_is_its_own_category():
    records = {"g-001": make_record("g-001", final_ids=[], empty_scope=True)}
    report = analyze_errors(GOLD[:1], records, TEXTS)
    assert report.records[0].category == "empty_scope"


def test_page_level_only_miss_reported_when_chunk_hits_but_page_span_misses():
    records = {"g-001": rec_same("g-001", "1:chunk-0000")}
    report = analyze_errors(GOLD[:1], records, TEXTS, page_hits_by_item={"g-001": False})
    assert report.records[0].category == "page_only_miss"


def test_report_json_is_stable_and_counted():
    records = {"g-001": rec_same("g-001", "1:chunk-0000")}
    report = analyze_errors(GOLD, records, TEXTS)
    payload = report.to_json()
    assert payload == report.to_json()  # byte-stable
    parsed = json.loads(payload)
    assert parsed["items_total"] == report.items_total
    assert sum(parsed["counts"].values()) == report.items_total - report.unanswerable_total


def test_records_from_query_runs_maps_harness_output():
    from packages.eval.ablate_retrieval import CONFIGS, run_query
    from tests.test_ablate_retrieval import make_deps

    deps = make_deps()
    run = run_query("q", config=CONFIGS["no_rerank"], deps=deps)
    records = records_from_query_runs("no_rerank", {"g-001": run})
    record = records["g-001"]
    assert record.reranked is False
    assert "1:chunk-0000" in record.dense_ids
    assert record.final_ids == tuple(f"{e['document_id']}:{e['chunk_id']}" for e in run.final)
    lexical_run = run_query("q", config=CONFIGS["no_hybrid_lexical"], deps=make_deps())
    dense_record = records_from_query_runs("no_hybrid_lexical", {"g-001": lexical_run})["g-001"]
    assert dense_record.dense_ids is None  # dense stage never ran