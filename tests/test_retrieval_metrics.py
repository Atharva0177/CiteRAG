"""P3-T07 LLM-free retrieval metrics: hand-worked formulas, edge cases, replay.

Covers (TASKS.md P3-T07, PRD §4 Recall@8/MRR, §8 trace_json/eval_runs, D-F11):
- chunk- and page-level Recall@8 and MRR computed from stored rerank traces;
- multiple valid sources (any hit counts), unanswerable items (excluded from
  denominators, reported separately), ties (stored rank order is authoritative),
  missing final eight (metric evaluates against the stored list length),
  missing traces (conservative zero-hit, reported separately), and zero
  denominators (metric is None, never a division error);
- byte-stable replay: the same traces always produce identical JSON;
- slice exports by category/language/document for error analysis;
- eval_runs row carries the PRD §8 columns (config hash, git SHA, metrics JSON).

No hosted model calls anywhere in this file; conftest blocks the network.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from packages.eval.retrieval_metrics import (
    DEFAULT_K,
    chunk_recall,
    compute_metrics,
    page_recall,
    reciprocal_rank,
    report_to_json,
)
from packages.eval.run_retrieval import build_eval_run, config_hash, load_gold_items, load_traces

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "draft_v1.jsonl"


def cand(chunk_id: str, document_id: int = 1, page_start: int = 1, page_end: int | None = None,
         rerank_rank: int | None = None) -> dict:
    entry = {"chunk_id": chunk_id, "document_id": document_id, "page_start": page_start}
    entry["page_end"] = page_end if page_end is not None else page_start
    if rerank_rank is not None:
        entry["rerank_rank"] = rerank_rank
    return entry


def gold_item(item_id: str = "gold-draft-v1-001", *, category: str = "factoid",
              language: str = "en", sources: list[dict] | None = None) -> dict:
    if sources is None:
        sources = [{"document_id": 1, "page_no": 1, "block_ids": [9], "chunk_ids": ["chunk-0000"]}]
    return {
        "id": item_id,
        "dataset": "draft_v1",
        "question": "q?",
        "language": language,
        "category": category,
        "expected_sources": sources,
    }


# --- hand-worked chunk-level formulas ------------------------------------

def test_chunk_recall_hand_worked_hit_and_miss():
    ranked = [f"c{i}" for i in range(10)]  # 10 stored candidates, ranks 1..10
    assert chunk_recall(ranked, {"c2"}, k=8) == 1.0  # gold at rank 3: inside final 8
    assert chunk_recall(ranked, {"c8"}, k=8) == 0.0  # gold at rank 9: outside final 8
    assert chunk_recall(ranked, {"c7"}, k=8) == 1.0  # boundary: rank 8 counts


def test_mrr_hand_worked_first_gold_rank():
    ranked = ["a", "b", "gold-x", "d"]
    assert reciprocal_rank(ranked, {"gold-x"}) == pytest.approx(1 / 3)
    assert reciprocal_rank(["a", "b"], {"gold-x"}) == 0.0  # no hit: RR = 0


def test_multiple_valid_sources_any_hit_counts():
    ranked = ["a", "gold-b", "c"]
    gold = {"gold-a", "gold-b", "gold-c"}
    assert chunk_recall(ranked, gold, k=8) == 1.0  # one of several valid sources suffices
    assert reciprocal_rank(ranked, gold) == pytest.approx(1 / 2)  # first valid source at rank 2


def test_ties_use_stored_rank_order():
    # Two candidates that could tie on score: the stored trace order is
    # authoritative (rerank output order), metrics never re-rank.
    ranked = ["x", "gold-y"]
    assert reciprocal_rank(ranked, {"gold-y"}) == pytest.approx(0.5)
    assert reciprocal_rank(list(reversed(ranked)), {"gold-y"}) == pytest.approx(1.0)


# --- page level -----------------------------------------------------------

def test_page_recall_overlap_with_span():
    candidates = [cand("c1", page_start=5, page_end=6), cand("c2", page_start=2, page_end=4)]
    assert page_recall(candidates, {3}, k=8) == 1.0  # span 2-4 covers gold page 3
    assert page_recall(candidates, {7}, k=8) == 0.0


def test_page_recall_respects_top_k_window():
    candidates = [cand("c1", page_start=1), cand("c2", page_start=9)]
    assert page_recall(candidates, {9}, k=1) == 0.0  # gold page outside final-1 window
    assert page_recall(candidates, {1}, k=1) == 1.0


# --- edge cases ------------------------------------------------------------

def test_missing_final_eight_evaluates_against_stored_list():
    # Trace with only 5 candidates (rerank returned fewer than eight):
    # recall is computed against the stored list, not padded.
    ranked = ["a", "b", "gold", "d", "e"]
    assert chunk_recall(ranked, {"gold"}, k=8) == 1.0
    ranked_short = ["a", "b", "d", "e", "f"]  # gold absent entirely
    assert chunk_recall(ranked_short, {"gold"}, k=8) == 0.0


def test_unanswerable_items_excluded_and_zero_denominator_is_none():
    items = [
        gold_item("gold-draft-v1-001", sources=[]),  # unanswerable
        gold_item("gold-draft-v1-002", sources=[]),
    ]
    traces = {"gold-draft-v1-001": [cand("c1")], "gold-draft-v1-002": [cand("c2")]}
    report = compute_metrics(items, traces)
    assert report.items_total == 2
    assert report.unanswerable_total == 2
    assert report.items_evaluated_chunk == 0
    assert report.recall_at_k_chunk is None  # zero denominator: None, never an error
    assert report.recall_at_k_page is None
    assert report.mrr is None


def test_chunk_ids_null_source_is_page_only():
    # Schema allows chunk_ids: null when chunk-level gold is not yet established.
    item = gold_item(sources=[{"document_id": 1, "page_no": 2, "block_ids": [5], "chunk_ids": None}])
    traces = {"gold-draft-v1-001": [cand("c1", page_start=2)]}
    report = compute_metrics([item], traces)
    per_item = report.per_item[0]
    assert per_item.chunk_hit is None  # no chunk-level gold: not evaluable
    assert per_item.page_hit == 1.0
    assert report.items_evaluated_chunk == 0
    assert report.items_evaluated_page == 1


def test_missing_trace_counts_as_conservative_miss():
    items = [gold_item("gold-draft-v1-001"), gold_item("gold-draft-v1-002")]
    traces = {"gold-draft-v1-001": [cand("chunk-0000")]}  # second item has no trace at all
    report = compute_metrics(items, traces)
    assert report.missing_trace_total == 1
    assert report.recall_at_k_chunk == pytest.approx(0.5)  # hit + conservative miss
    assert report.mrr == pytest.approx(0.5)


# --- replay stability and slices -------------------------------------------

def test_byte_stable_replay():
    assert DEFAULT_K == 8  # PRD §4: Recall@8 over the final eight rerank results
    items = [
        gold_item("gold-draft-v1-001"),
        gold_item("gold-draft-v1-002", category="table", language="hi",
                  sources=[{"document_id": 2, "page_no": 3, "block_ids": [1], "chunk_ids": ["t-1"]}]),
    ]
    traces = {
        "gold-draft-v1-001": [cand("chunk-0000")],
        "gold-draft-v1-002": [cand("z", document_id=2, page_start=9), cand("t-1", document_id=2, page_start=3)],
    }
    first = report_to_json(compute_metrics(items, traces))
    second = report_to_json(compute_metrics(items, traces))
    assert first == second  # replaying the same traces is byte-identical
    parsed = json.loads(first)
    assert parsed["recall_at_k_chunk"] == pytest.approx(1.0)


def test_slices_by_category_language_and_document():
    items = [
        gold_item("gold-draft-v1-001", category="factoid", language="en"),
        gold_item("gold-draft-v1-002", category="table", language="hi",
                  sources=[{"document_id": 2, "page_no": 1, "block_ids": [1], "chunk_ids": ["t-1"]}]),
        gold_item("gold-draft-v1-003", category="factoid", language="en",
                  sources=[{"document_id": 1, "page_no": 4, "block_ids": [2], "chunk_ids": ["chunk-99"]}]),
    ]
    traces = {
        "gold-draft-v1-001": [cand("chunk-0000")],
        "gold-draft-v1-002": [cand("t-1", document_id=2, page_start=1)],
        "gold-draft-v1-003": [cand("chunk-50", page_start=4)],  # miss: gold chunk-99 absent
    }
    report = compute_metrics(items, traces)
    slices = report.slices
    assert slices["category"]["factoid"]["n"] == 2
    assert slices["category"]["factoid"]["recall_at_k_chunk"] == pytest.approx(0.5)
    assert slices["language"]["hi"]["n"] == 1
    assert slices["language"]["hi"]["recall_at_k_chunk"] == pytest.approx(1.0)
    assert slices["document"]["1"]["n"] == 2
    assert slices["document"]["2"]["n"] == 1


# --- run_retrieval harness ---------------------------------------------------

def test_gold_loader_reads_draft_v1():
    items = load_gold_items(GOLD_PATH)
    assert len(items) == 100
    assert items[0]["id"] == "gold-draft-v1-001"


def test_trace_loader_reads_jsonl(tmp_path: Path):
    path = tmp_path / "traces.jsonl"
    path.write_text(
        json.dumps({"item_id": "gold-draft-v1-001", "candidates": [cand("chunk-0000")]}) + "\n",
        encoding="utf-8",
    )
    traces = load_traces(path)
    assert list(traces) == ["gold-draft-v1-001"]


def test_config_hash_deterministic_and_content_sensitive(tmp_path: Path):
    (tmp_path / "retrieval.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "models.yaml").write_text("b: 2\n", encoding="utf-8")
    first = config_hash(tmp_path)
    assert first == config_hash(tmp_path)  # deterministic across calls
    (tmp_path / "retrieval.yaml").write_text("a: 999\n", encoding="utf-8")
    assert config_hash(tmp_path) != first  # any config change changes the hash


def test_build_eval_run_row_shape(tmp_path: Path):
    gold = tmp_path / "gold.jsonl"
    gold.write_text(json.dumps(gold_item()) + "\n", encoding="utf-8")
    traces = tmp_path / "traces.jsonl"
    traces.write_text(
        json.dumps({"item_id": "gold-draft-v1-001", "candidates": [cand("chunk-0000")]}) + "\n",
        encoding="utf-8",
    )
    config = tmp_path / "config"
    config.mkdir()
    (config / "retrieval.yaml").write_text("x: 1\n", encoding="utf-8")
    row = build_eval_run(gold, traces, config, git_sha="deadbeef")
    # PRD §8 eval_runs columns: config hash, git SHA, metrics JSON, created timestamp.
    assert set(row) == {"config_hash", "git_sha", "metrics_json", "created_at"}
    assert row["git_sha"] == "deadbeef"
    metrics = json.loads(row["metrics_json"])
    assert metrics["recall_at_k_chunk"] == pytest.approx(1.0)
    assert metrics["mrr"] == pytest.approx(1.0)
    assert row["created_at"]  # timestamp present


# --- migration 0007 -----------------------------------------------------------

def test_0007_eval_runs_migration_files():
    migrations = REPO_ROOT / "apps" / "api" / "migrations"
    up = migrations / "0007_eval_runs.sql"
    down = migrations / "0007_eval_runs_down.sql"
    assert up.is_file() and down.is_file()
    sql = up.read_text(encoding="utf-8")
    assert "CREATE TABLE eval_runs" in sql
    for column in ("config_hash", "git_sha", "metrics_json", "created_at"):
        assert column in sql
    drops = re.findall(r"DROP TABLE IF EXISTS (\w+);", down.read_text(encoding="utf-8"))
    assert drops == ["eval_runs"]