"""P5-T07 target_report tests: eight §4 targets checked against committed eval rows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from packages.eval.target_report import (
    TARGETS,
    check_targets,
    find_row,
    load_rows,
    render_markdown,
)

REPO = Path(__file__).resolve().parents[1]
ROWS_PATH = REPO / "proof" / "P5" / "eval_run_rows.jsonl"


def _row(value_overrides: dict[str, float] | None = None) -> dict:
    key_metrics = {
        "recall_at_k_chunk": 1.0,
        "mrr": 0.99,
        "citation_precision": 0.97,
        "citation_recall": 1.0,
        "unsupported_claim_rate": 0.0,
        "refusal_accuracy": 1.0,
        "answer_correctness": 0.92,
        "latency_answer_total_p95_ms": 14000.0,
        "counts": {"records": 100, "answers": 65, "refusals": 35, "failures": 0},
    }
    if value_overrides:
        key_metrics.update(value_overrides)
    return {
        "eval_runs_id": 24,
        "key_metrics": key_metrics,
        "provenance": {"git_sha": "abc123", "config_hash": "deadbeef"},
        "judge": {"language_means": {"combined": {"mean": 0.92, "n": 65}}},
    }


def test_targets_cover_all_eight_metrics():
    assert len(TARGETS) == 8
    assert set(TARGETS) == {
        "recall_at_k_chunk",
        "mrr",
        "citation_precision",
        "citation_recall",
        "unsupported_claim_rate",
        "refusal_accuracy",
        "answer_correctness",
        "latency_answer_total_p95_ms",
    }


def test_check_targets_all_pass(tmp_path):
    rows = [ _row() ]
    row = find_row(rows, 24)
    results = check_targets(row)
    assert len(results) == 8
    assert all(r.passed for r in results)


def test_check_targets_flags_miss():
    row = _row({"mrr": 0.5, "latency_answer_total_p95_ms": 31000.0})
    results = {r.metric: r for r in check_targets(row)}
    assert not results["mrr"].passed
    assert not results["latency_answer_total_p95_ms"].passed
    assert results["recall_at_k_chunk"].passed


def test_check_targets_missing_metric_is_fail():
    row = _row()
    del row["key_metrics"]["mrr"]
    results = {r.metric: r for r in check_targets(row)}
    assert not results["mrr"].passed
    assert results["mrr"].value is None


def test_find_row_missing_raises():
    with pytest.raises(KeyError):
        find_row([_row()], 999)


def test_load_rows_parses_jsonl(tmp_path):
    p = tmp_path / "rows.jsonl"
    p.write_text(json.dumps(_row()) + "\n", encoding="utf-8")
    rows = load_rows(p)
    assert len(rows) == 1
    assert rows[0]["eval_runs_id"] == 24


def test_committed_row24_passes_all_targets():
    rows = load_rows(ROWS_PATH)
    row = find_row(rows, 24)
    results = check_targets(row)
    failed = [r for r in results if not r.passed]
    assert not failed, f"row 24 failed targets: {failed}"


def test_render_markdown_links_raw_artifacts():
    rows = load_rows(ROWS_PATH)
    row = find_row(rows, 24)
    md = render_markdown(row, rows_path=ROWS_PATH)
    assert "eval_run_rows.jsonl" in md
    assert "bundled_run/corpus.jsonl" in md
    assert "30a67d3" in md  # generation git sha from provenance
    for metric in TARGETS:
        assert metric in md