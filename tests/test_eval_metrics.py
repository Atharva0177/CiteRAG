"""P5-T02: full evaluation metric harness — hand-labeled formula tests.

Every formula is verified on small hand-labeled sets (TASKS.md P5-T02
Verify): percentile math, latency populations, citation recall/precision,
unsupported rate, refusal accuracy with separated denominators, judge-based
answer correctness with explicit missing-judge status, provenance guards
that fail the run, and aggregate-vs-per-question reconciliation.
"""
from __future__ import annotations

import json

import pytest

from packages.eval.metrics import (
    answer_correctness,
    citation_recall,
    compute_full_metrics,
    latency_summary,
    percentile,
    reconcile,
    refusal_accuracy,
)
from packages.eval.schemas import (
    JudgeScoreError,
    ProvenanceError,
    RecordSchemaError,
    validate_judge_scores,
    validate_provenance,
    validate_records,
)

# ---------------------------------------------------------------------------
# Hand-labeled fixtures
# ---------------------------------------------------------------------------


def _claim(index: int, cited: bool) -> dict:
    return {
        "type": "claim",
        "claim_index": index,
        "text": f"claim {index}",
        "chunk_ids": ["c1"] if cited else [],
        "quote": "quote" if cited else None,
    }


def _record(
    item_id: str,
    *,
    outcome: str = "answer",
    claims: tuple[int, ...] = (0, 1),
    cited: tuple[int, ...] = (0,),
    chips: list[dict] | None = None,
    latency: dict | None = None,
    gold_sources: list[dict] | None = None,
    verdicts: dict[int, str] | None = None,
    retrieved: list[dict] | None = None,
    language: str = "en",
    category: str = "factoid",
    prompt_version: str = "rewrite_v1",
) -> dict:
    paragraphs = [[_claim(i, cited=i in cited) for i in claims]]
    if chips is None:
        chips = [
            {"claim_index": c, "document_id": 1, "chunk_id": f"lab{c}", "verdict": "supported"}
            for c in cited
        ]
    trace = {
        "context": {"labels": {f"lab{c}": f"chunk-{c}" for c in range(10)}},
        "latency_ms": latency
        or {
            "rewriting": 1.0,
            "retrieving": 2.0,
            "reranking": 3.0,
            "verifying": 4.0,
            "answering": 5.0,
            "total": 15.0,
        },
        "models": {"embed": "e1", "rerank": "r1", "answer": "a1", "verify": "v1", "rewrite": None},
        "gateway_calls": {"embed": 1, "rerank": 1, "answer": 1, "verify": 1, "rewrite": 0, "total": 4},
        "retrieved": retrieved or [],
        "rewrite": {"prompt_version": prompt_version},
    }
    verifier_records = []
    if verdicts is not None:
        verifier_records = [
            {
                "claims": [
                    {"claim_index": i, "verdict": v, "status": "ok"} for i, v in sorted(verdicts.items())
                ]
            }
        ]
    return {
        "item_id": item_id,
        "outcome": outcome,
        "question": f"q {item_id}",
        "category": category,
        "language": language,
        "answer_json": (
            {"paragraphs": paragraphs, "citations": chips, "summary": "s"}
            if outcome == "answer"
            else None
        ),
        "verifier_records": verifier_records,
        "trace": trace,
        "gold": {
            "expected_answer": "A" if outcome == "answer" else None,
            "expected_sources": DEFAULT_SOURCES if gold_sources is None else gold_sources,
        },
    }


DEFAULT_SOURCES = [{"document_id": 1, "page_no": 1, "chunk_ids": ["chunk-0"]}]


def _gold(item_id: str, *, sources: list[dict] | None = None, language: str = "en", category: str = "factoid") -> dict:
    return {
        "id": item_id,
        "category": category,
        "language": language,
        "expected_sources": DEFAULT_SOURCES if sources is None else sources,
    }

# ---------------------------------------------------------------------------
# Percentile + latency
# ---------------------------------------------------------------------------


def test_percentile_nearest_rank():
    assert percentile([100.0, 200.0], 50) == 100.0  # ceil(0.5*2) = 1st of sorted
    assert percentile([100.0, 200.0], 95) == 200.0
    assert percentile([300.0, 100.0, 200.0], 95) == 300.0
    assert percentile([], 50) is None


def test_latency_summary_separates_answer_and_refusal_populations():
    records = [
        _record("a1", latency={"total": 100.0}),
        _record("a2", latency={"total": 200.0}),
        _record("r1", outcome="refusal", latency={"total": 300.0}),
        _record("f1", outcome="failure", latency={"total": 999.0}),
    ]
    summary = latency_summary(records)
    assert summary["answer"]["n"] == 2
    assert summary["answer"]["stages"]["total"]["p50"] == 100.0
    assert summary["answer"]["stages"]["total"]["p95"] == 200.0
    assert summary["refusal"]["n"] == 1
    assert summary["refusal"]["stages"]["total"]["p50"] == 300.0
    assert summary["failures"] == 1  # failures excluded from both populations
    # Missing stage entries do not fabricate percentiles.
    assert summary["answer"]["stages"]["retrieving"]["n"] == 0
    assert summary["answer"]["stages"]["retrieving"]["p95"] is None


# ---------------------------------------------------------------------------
# Citation recall / unsupported rate
# ---------------------------------------------------------------------------


def test_citation_recall_hand_labeled():
    # a1: 3 claims, 2 cited; a2: 2 claims, 2 cited -> 4/5.
    records = [
        _record("a1", claims=(0, 1, 2), cited=(0, 1)),
        _record("a2", claims=(0, 1), cited=(0, 1)),
        _record("r1", outcome="refusal"),  # refusal records carry no claims
    ]
    result = citation_recall(records)
    assert result["recall"] == pytest.approx(0.8)
    assert result["claims"] == 5
    assert result["cited_claims"] == 4


def test_citation_recall_none_when_no_claims():
    records = [_record("r1", outcome="refusal")]
    assert citation_recall(records)["recall"] is None


def test_unsupported_rate_via_full_metrics():
    records = [
        _record("a1", verdicts={0: "unsupported", 1: "supported"}),
        _record("a2", verdicts={0: "unsupported"}),
    ]
    report = compute_full_metrics([_gold("a1"), _gold("a2")], records)
    unsupported = report.payload()["citations"]["unsupported"]
    assert unsupported["unsupported"] == 2
    assert unsupported["claims"] == 3
    assert unsupported["rate"] == pytest.approx(2 / 3)


# ---------------------------------------------------------------------------
# Refusal accuracy — separated denominators
# ---------------------------------------------------------------------------


def test_refusal_accuracy_correct_refusal_and_over_refusal():
    records = [
        _record("u1", outcome="refusal", gold_sources=[]),  # unanswerable, refused: correct
        _record("u2", outcome="answer", gold_sources=[]),  # unanswerable, answered: wrong
        _record("a1", outcome="refusal"),  # answerable, refused: over-refusal
        _record("a2"),  # answerable, answered: fine
    ]
    gold = [
        _gold("u1", sources=[]),
        _gold("u2", sources=[]),
        _gold("a1"),
        _gold("a2"),
    ]
    result = refusal_accuracy(records, gold)
    assert result["unanswerable_total"] == 2
    assert result["correctly_refused"] == 1
    assert result["accuracy"] == pytest.approx(0.5)
    assert result["incorrectly_answered"] == ["u2"]
    assert result["over_refusals"] == ["a1"]  # reported separately, never in the denominator
    assert result["no_record"] == []


def test_refusal_accuracy_missing_record_counts_against():
    # u2 has no corpus record: the pipeline produced nothing for an
    # unanswerable item, which is not a correct refusal (conservative miss).
    records = [_record("u1", outcome="refusal", gold_sources=[])]
    gold = [_gold("u1", sources=[]), _gold("u2", sources=[])]
    result = refusal_accuracy(records, gold)
    assert result["accuracy"] == pytest.approx(0.5)
    assert result["no_record"] == ["u2"]


# ---------------------------------------------------------------------------
# Answer correctness (judge) — explicit missing status
# ---------------------------------------------------------------------------


def test_answer_correctness_with_judge_scores():
    records = [_record("a1"), _record("a2")]
    result = answer_correctness(records, {"a1": 1.0, "a2": 0.5})
    assert result["status"] == "complete"
    assert result["correctness"] == pytest.approx(0.75)
    assert result["missing_items"] == []


def test_answer_correctness_missing_judge_is_explicit():
    records = [_record("a1"), _record("a2")]
    result = answer_correctness(records, None)
    assert result["status"] == "not_judged"
    assert result["correctness"] is None
    partial = answer_correctness(records, {"a1": 1.0})
    assert partial["status"] == "partial"
    assert partial["missing_items"] == ["a2"]
    assert partial["correctness"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Full metrics composition + retrieval reuse
# ---------------------------------------------------------------------------


def test_compute_full_metrics_retrieval_from_corpus_traces():
    retrieved = [
        {"chunk_id": "chunk-0", "rerank_rank": 1, "page_start": 1, "page_end": 1, "document_id": 1},
        {"chunk_id": "chunk-9", "rerank_rank": 2, "page_start": 2, "page_end": 2, "document_id": 1},
    ]
    records = [_record("a1", retrieved=retrieved), _record("a2")]  # a2: no trace stored
    gold = [_gold("a1"), _gold("a2")]
    report = compute_full_metrics(gold, records)
    retrieval = report.payload()["retrieval"]
    assert retrieval["recall_at_k_chunk"] == pytest.approx(0.5)  # hit + conservative miss
    assert retrieval["missing_trace_total"] == 1
    assert retrieval["mrr"] == pytest.approx(0.5)


def test_report_json_is_byte_stable():
    records = [_record("a1"), _record("r1", outcome="refusal", gold_sources=[])]
    gold = [_gold("a1"), _gold("r1", sources=[])]
    first = compute_full_metrics(gold, records).to_json()
    second = compute_full_metrics(gold, records).to_json()
    assert first == second
    json.loads(first)  # valid JSON


def test_by_language_slices_separate_hi_mr():
    records = [
        _record("h1", language="hi", latency={"total": 10.0}),
        _record("h2", language="hi", outcome="refusal", gold_sources=[], latency={"total": 20.0}),
        _record("m1", language="mr", outcome="refusal", gold_sources=[], latency={"total": 30.0}),
    ]
    gold = [
        _gold("h1", language="hi"),
        _gold("h2", sources=[], language="hi"),
        _gold("m1", sources=[], language="mr"),
    ]
    report = compute_full_metrics(gold, records)
    by_language = report.payload()["latency"]["by_language"]
    assert by_language["hi"]["answer"]["stages"]["total"]["p50"] == 10.0
    assert by_language["hi"]["refusal"]["stages"]["total"]["p50"] == 20.0
    assert by_language["mr"]["refusal"]["stages"]["total"]["p50"] == 30.0


# ---------------------------------------------------------------------------
# Reconciliation: aggregates must equal per-question rows
# ---------------------------------------------------------------------------


def test_reconcile_passes_on_honest_report():
    records = [
        _record("a1", claims=(0, 1), cited=(0, 1), chips=[
            {"claim_index": 0, "document_id": 1, "chunk_id": "lab0", "verdict": "supported"},
            {"claim_index": 1, "document_id": 1, "chunk_id": "lab1", "verdict": "supported"},
        ]),
        _record("a2", claims=(0,), cited=(0,)),
        _record("u1", outcome="refusal", gold_sources=[]),
    ]
    gold = [_gold("a1"), _gold("a2"), _gold("u1", sources=[])]
    payload = compute_full_metrics(gold, records).payload()
    assert reconcile(payload) == []


def test_reconcile_detects_corrupted_aggregate():
    records = [_record("a1", claims=(0, 1, 2), cited=(0, 1)), _record("a2")]
    gold = [_gold("a1"), _gold("a2")]
    payload = compute_full_metrics(gold, records).payload()
    payload["citations"]["recall"]["recall"] = 0.99  # corrupted aggregate
    violations = reconcile(payload)
    assert any("citation_recall" in v for v in violations)


# ---------------------------------------------------------------------------
# Schema + provenance guards
# ---------------------------------------------------------------------------


def test_validate_records_rejects_bad_records():
    good = _record("a1")
    validate_records([good])  # passes
    with pytest.raises(RecordSchemaError):
        validate_records([{**good, "outcome": "maybe"}])
    with pytest.raises(RecordSchemaError):
        validate_records([good, {**good, "item_id": "a1"}])  # duplicate id
    missing = {k: v for k, v in good.items() if k != "trace"}
    with pytest.raises(RecordSchemaError):
        validate_records([missing])


def test_validate_judge_scores_range_and_uniqueness():
    assert validate_judge_scores([{"item_id": "a1", "score": 0.5}]) == {"a1": 0.5}
    with pytest.raises(JudgeScoreError):
        validate_judge_scores([{"item_id": "a1", "score": 1.5}])
    with pytest.raises(JudgeScoreError):
        validate_judge_scores([{"item_id": "a1", "score": 0.5}, {"item_id": "a1", "score": 1.0}])


def _valid_provenance() -> dict:
    return {
        "config_hash": "c" * 64,
        "git_sha": "d" * 40,
        "gold_sha256": "e" * 64,
        "corpus_sha256": "f" * 64,
        "models": {"embed": "e1", "rerank": "r1", "answer": "a1", "verify": "v1"},
        "prompt_versions": ["rewrite_v1"],
    }


def test_validate_provenance_fails_explicitly_on_incomplete():
    validate_provenance(_valid_provenance())  # passes
    with pytest.raises(ProvenanceError):
        validate_provenance({**_valid_provenance(), "git_sha": "unknown"})
    with pytest.raises(ProvenanceError):
        validate_provenance({**_valid_provenance(), "config_hash": ""})
    with pytest.raises(ProvenanceError):
        validate_provenance({**_valid_provenance(), "models": {"embed": "e1"}})
    with pytest.raises(ProvenanceError):
        validate_provenance({**_valid_provenance(), "prompt_versions": []})


# ---------------------------------------------------------------------------
# run_full: the --gold file is the citation authority
# ---------------------------------------------------------------------------


def test_run_full_rescores_stale_corpus_snapshot_against_gold_file(tmp_path):
    """--gold file overrides stale gold snapshots embedded in corpus records.

    D-P5-06 rescore use case: a corpus recorded under the old gold must be
    rescored against the current frozen gold. The record's embedded snapshot
    (written by run_answer_draft at run time) is stale here — the chip cites
    the source the revision added, which only the gold file knows about.
    """
    from packages.eval.run_full import run_full

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "settings.yaml").write_text("a: 1\n", encoding="utf-8")

    gold_item = {
        "id": "a1",
        "category": "factoid",
        "language": "en",
        "expected_answer": "A",
        "expected_sources": [
            {"document_id": 1, "page_no": 1, "chunk_ids": ["chunk-0", "chunk-9"]},
        ],
        "answerability": {},
        "review": {"status": "second_pass_approved"},
    }
    record = {
        "item_id": "a1",
        "question": "q a1",
        "category": "factoid",
        "language": "en",
        "outcome": "answer",
        "answer_json": {
            "paragraphs": [[
                {
                    "type": "claim",
                    "claim_index": 0,
                    "text": "claim 0",
                    "chunk_ids": ["lab0"],
                    "quote": "quote",
                },
            ]],
            "citations": [
                {"claim_index": 0, "document_id": 1, "chunk_id": "lab0", "verdict": "supported"}
            ],
            "summary": "s",
        },
        "verifier_records": [],
        "trace": {
            "context": {"labels": {"lab0": "chunk-9"}},
            "latency_ms": {"total": 1.0},
            "models": {
                "embed": "e1",
                "rerank": "r1",
                "answer": "a1",
                "verify": "v1",
                "rewrite": None,
            },
            "retrieved": [],
            "rewrite": {"prompt_version": "rewrite_v1"},
        },
        # Stale pre-revision snapshot: only chunk-0 expected, chip cites chunk-9.
        "gold": {
            "expected_answer": "A",
            "expected_sources": [{"document_id": 1, "page_no": 1, "chunk_ids": ["chunk-0"]}],
            "answerability": {},
            "review_status": "second_pass_approved",
        },
    }
    gold_path = tmp_path / "gold.jsonl"
    gold_path.write_text(json.dumps(gold_item) + "\n", encoding="utf-8")
    corpus_path = tmp_path / "corpus.jsonl"
    corpus_path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    result = run_full(gold_path, corpus_path, config_dir, git_sha="d" * 40)
    precision = result["metrics"]["citations"]["precision"]
    assert precision["displayed"] == 1
    assert precision["matched"] == 1  # gold-file authority: chunk-9 is expected
    assert precision["precision"] == pytest.approx(1.0)


def test_build_provenance_rejects_unknown_git_sha(tmp_path):
    from packages.eval.run_full import build_provenance

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "settings.yaml").write_text("a: 1\n", encoding="utf-8")
    gold_path = tmp_path / "gold.jsonl"
    gold_path.write_text(json.dumps(_gold("a1")) + "\n", encoding="utf-8")
    corpus_path = tmp_path / "corpus.jsonl"
    corpus_path.write_text(json.dumps(_record("a1")) + "\n", encoding="utf-8")
    records = [_record("a1")]
    with pytest.raises(ProvenanceError, match="git"):
        build_provenance(
            config_dir, gold_path, corpus_path, records, git_sha="unknown"
        )
