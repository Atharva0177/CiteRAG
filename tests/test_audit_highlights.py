"""P6-T07: unit tests for the citation highlight audit (20-citation gate).

The audit compares what a live run actually cited (document, page, block ids,
bbox, quote) against the frozen gold ``expected_sources`` — the data-level
half of "click lands on correct page and highlight matches stored PDF
coordinates". Pure functions over recorded rows; no DB, no network.
"""
from __future__ import annotations

import csv
from pathlib import Path

from packages.eval.audit_highlights import (
    audit_all,
    audit_record,
    select_gate_sample,
    select_sample,
    summarize,
    write_csv,
)


def gold_row(
    gold_id: str = "gold-final-v1-001",
    *,
    answerable: str = "answerable",
    document_id: int = 1,
    page_no: int = 1,
    block_ids: list[int] | None = None,
    quote: str = "the cited sentence",
    extra_sources: list[dict] | None = None,
) -> dict:
    sources = (
        []
        if answerable == "unanswerable"
        else [
            {
                "document_id": document_id,
                "page_no": page_no,
                "block_ids": block_ids if block_ids is not None else [9],
                "chunk_ids": ["chunk-0000"],
                "quote": quote,
            }
        ]
    )
    if extra_sources:
        sources.extend(extra_sources)
    return {
        "id": gold_id,
        "question": "a question",
        "answerability": {"chunk": answerable, "page": answerable},
        "expected_sources": sources,
    }


def block(
    block_id: int,
    page_no: int = 1,
    cls: str = "Text",
    bbox: list | None = None,
    html: str | None = None,
) -> dict:
    return {
        "block_id": block_id,
        "page_no": page_no,
        "order_idx": 0,
        "class": cls,
        "bbox_pdf": bbox if bbox is not None else [60, 100, 240, 180],
        "bbox_px": None,
        "html": html,
    }


def citation(
    blocks: list[dict],
    *,
    document_id: int = 1,
    page_number: int = 1,
    page_start: int | None = None,
    page_end: int | None = None,
    quote: str | None = "the cited sentence",
    match: str = "single_block",
    chunk_id: str = "chunk-0000",
) -> dict:
    return {
        "claim_index": 0,
        "verdict": "supported",
        "chunk_id": chunk_id,
        "document_id": document_id,
        "match": match,
        "page_number": page_number,
        "page_start": page_start if page_start is not None else page_number,
        "page_end": page_end if page_end is not None else page_number,
        "continues_from": None,
        "quote": quote,
        "best_score": 0.97,
        "reason": None,
        "blocks": blocks,
    }


def actual_record(
    gold_id: str = "gold-final-v1-001",
    *,
    refusal: bool = False,
    citations: list[dict] | None = None,
    outcome: str | None = None,
) -> dict:
    return {
        "gold_id": gold_id,
        "question": "a question",
        "refusal": refusal,
        "outcome": outcome if outcome is not None else ("refusal" if refusal else "answer"),
        "citations": citations if citations is not None else [citation([block(9)])],
    }


def test_pass_when_expected_block_page_and_quote_match():
    row = audit_record(gold_row(), actual_record())
    assert row.verdict == "PASS"
    assert row.matched is True
    assert row.bbox_ok is True
    assert row.quote_ok is True
    assert row.reasons == []


def test_fail_on_wrong_page():
    record = actual_record(citations=[citation([block(9, page_no=2)], page_number=2)])
    row = audit_record(gold_row(page_no=1), record)
    assert row.verdict == "FAIL"
    assert any("page" in reason for reason in row.reasons)


def test_fail_on_wrong_block():
    record = actual_record(citations=[citation([block(123)])])
    row = audit_record(gold_row(block_ids=[9]), record)
    assert row.verdict == "FAIL"
    assert row.matched is False
    assert any("block" in reason for reason in row.reasons)


def test_fail_on_missing_or_degenerate_bbox():
    record = actual_record(citations=[citation([block(9, bbox=[60, 100, 60, 180])])])
    row = audit_record(gold_row(), record)
    assert row.verdict == "FAIL"
    assert row.bbox_ok is False


def test_fail_on_missing_quote():
    record = actual_record(citations=[citation([block(9)], quote=None)])
    row = audit_record(gold_row(), record)
    assert row.verdict == "FAIL"
    assert row.quote_ok is False


def test_multi_block_fallback_matches_expected_block():
    # FR-VER-5: the citation carries all chunk blocks; the expected block is
    # among them — a valid best/all-blocks fallback, not a failure.
    blocks = [block(9), block(10, page_no=1), block(11, page_no=2)]
    record = actual_record(
        citations=[citation(blocks, page_number=1, page_start=1, page_end=2, match="all_chunk_blocks")]
    )
    row = audit_record(gold_row(block_ids=[10]), record)
    assert row.verdict == "PASS"
    assert row.matched is True


def test_cross_page_citation_uses_matched_block_page():
    blocks = [block(9, page_no=1), block(10, page_no=2)]
    record = actual_record(
        citations=[citation(blocks, page_number=2, page_start=1, page_end=2, match="all_chunk_blocks")]
    )
    row = audit_record(gold_row(page_no=2, block_ids=[10]), record)
    assert row.verdict == "PASS"
    assert row.actual_page == 2
    assert "cross-page" in row.category


def test_unanswerable_item_passes_on_refusal():
    record = actual_record(refusal=True, citations=[])
    row = audit_record(gold_row(answerable="unanswerable"), record)
    assert row.verdict == "PASS"


def test_unanswerable_item_fails_when_answered():
    record = actual_record(refusal=False, citations=[citation([block(9)])])
    row = audit_record(gold_row(answerable="unanswerable"), record)
    assert row.verdict == "FAIL"


def test_missing_record_fails_honestly():
    row = audit_record(gold_row(), None)
    assert row.verdict == "FAIL"
    assert row.reasons


def test_table_and_text_categories_are_tagged():
    table_record = actual_record(
        citations=[citation([block(9, cls="Table", html="<table>...</table>")])]
    )
    assert audit_record(gold_row(), table_record).category == "table"
    text_record = actual_record(citations=[citation([block(9, cls="Text")])])
    assert audit_record(gold_row(), text_record).category == "text"


def test_select_sample_covers_categories_deterministically_and_caps():
    rows = []
    # 10 text, 5 table, 5 multi-block, 5 cross-page → sample of 20 must
    # include every category present and never exceed the cap.
    for i in range(10):
        rows.append(audit_record(gold_row(f"g-{i:03d}"), actual_record(f"g-{i:03d}")))
    for i in range(10, 15):
        rows.append(
            audit_record(
                gold_row(f"g-{i:03d}"),
                actual_record(f"g-{i:03d}", citations=[citation([block(9, cls="Table")])]),
            )
        )
    for i in range(15, 20):
        rows.append(
            audit_record(
                gold_row(f"g-{i:03d}"),
                actual_record(f"g-{i:03d}", citations=[citation([block(9), block(10)])]),
            )
        )
    for i in range(20, 25):
        rows.append(
            audit_record(
                gold_row(f"g-{i:03d}"),
                actual_record(
                    f"g-{i:03d}",
                    citations=[citation([block(9), block(10, page_no=2)], page_start=1, page_end=2)],
                ),
            )
        )
    sample = select_sample(rows, n=20)
    assert len(sample) == 20
    categories = {row.category for row in sample}
    assert {"text", "table", "multi-block", "cross-page"} <= categories
    # Deterministic: same input rows → same selection order.
    assert [row.gold_id for row in select_sample(rows, n=20)] == [row.gold_id for row in sample]


def test_select_sample_returns_all_when_fewer_than_n():
    rows = [audit_record(gold_row("g-001"), actual_record("g-001"))]
    assert len(select_sample(rows, n=20)) == 1


def test_write_csv_roundtrip(tmp_path: Path):
    rows = [
        audit_record(gold_row("g-001"), actual_record("g-001")),
        audit_record(
            gold_row("g-002", answerable="unanswerable"),
            actual_record("g-002", refusal=True, citations=[]),
        ),
    ]
    out = tmp_path / "audit.csv"
    write_csv(rows, out)
    with out.open(newline="", encoding="utf-8") as fh:
        parsed = list(csv.DictReader(fh))
    assert len(parsed) == 2
    assert parsed[0]["gold_id"] == "g-001"
    assert parsed[0]["verdict"] == "PASS"
    assert parsed[1]["verdict"] == "PASS"


def test_summarize_counts_pass_and_fail():
    rows = [
        audit_record(gold_row("g-001"), actual_record("g-001")),
        audit_record(gold_row("g-002"), actual_record("g-002", citations=[citation([block(999)])])),
    ]
    summary = summarize(rows)
    assert summary["total"] == 2
    assert summary["pass"] == 1
    assert summary["fail"] == 1
    assert summary["gate_20_of_20"] is False


def test_audit_all_joins_by_gold_id():
    rows = audit_all(
        [gold_row("g-001"), gold_row("g-002")],
        [actual_record("g-001")],  # g-002 missing on purpose
    )
    assert len(rows) == 2
    by_id = {row.gold_id: row for row in rows}
    assert by_id["g-001"].verdict == "PASS"
    assert by_id["g-002"].verdict == "FAIL"

# --- P6-T07 gate population: outcome/cited tracking -------------------------
#
# The 20-citation gate samples *citations* — items the live run actually
# answered with citation records. Refusal/failure/missing rows stay audited
# and visible (honest verdicts, proof-doc counts); they simply have no
# highlight to sample. select_gate_sample makes that population rule explicit.


def test_row_carries_outcome_and_cited_for_answer():
    row = audit_record(gold_row(), actual_record())
    assert row.outcome == "answer"
    assert row.cited is True


def test_answerable_item_refused_is_honest_fail_with_outcome():
    row = audit_record(
        gold_row(), actual_record(refusal=True, citations=[], outcome="refusal")
    )
    assert row.outcome == "refusal"
    assert row.cited is False
    assert row.verdict == "FAIL"


def test_row_outcome_failure_and_missing():
    failure = audit_record(
        gold_row(), actual_record(citations=[], outcome="failure")
    )
    assert failure.outcome == "failure"
    assert failure.cited is False
    missing = audit_record(gold_row("g-missing"), None)
    assert missing.outcome == "missing"
    assert missing.cited is False


def test_unanswerable_row_outcome_and_cited():
    refused = audit_record(
        gold_row(answerable="unanswerable"),
        actual_record(refusal=True, citations=[], outcome="refusal"),
    )
    assert refused.category == "refusal"
    assert refused.outcome == "refusal"
    assert refused.cited is False
    assert refused.verdict == "PASS"


def test_outcome_derived_from_refusal_flag_without_explicit_field():
    record = actual_record(refusal=True, citations=[])
    del record["outcome"]
    row = audit_record(gold_row(), record)
    assert row.outcome == "refusal"


def test_select_gate_sample_filters_to_answered_with_citations():
    rows = [
        audit_record(gold_row("g-ans"), actual_record("g-ans")),  # answer + cited
        audit_record(
            gold_row("g-wrongblock"),
            actual_record("g-wrongblock", citations=[citation([block(999)])]),
        ),  # answer + cited, wrong block — stays in the population
        audit_record(
            gold_row("g-ref"),
            actual_record("g-ref", refusal=True, citations=[], outcome="refusal"),
        ),
        audit_record(
            gold_row("g-fail"),
            actual_record("g-fail", citations=[], outcome="failure"),
        ),
        audit_record(gold_row("g-miss"), None),
        audit_record(
            gold_row("g-unans", answerable="unanswerable"),
            actual_record("g-unans", refusal=True, citations=[], outcome="refusal"),
        ),
    ]
    gate = select_gate_sample(rows, n=10)
    assert {row.gold_id for row in gate} == {"g-ans", "g-wrongblock"}
    assert all(row.outcome == "answer" and row.cited for row in gate)


def test_write_csv_includes_outcome_and_cited(tmp_path: Path):
    row = audit_record(gold_row(), actual_record())
    out = tmp_path / "audit.csv"
    write_csv([row], out)
    with out.open(encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert "outcome" in header
    assert "cited" in header


# --- P6-T07 multi-source matching (frozen D-P5-06 revision) ------------------
#
# Gold items legitimately carry several expected_sources: the anchor plus
# reviewed equivalent representations (052's chart-353, 075's acceptance-table
# second source). P5's frozen citation-precision matcher accepts a cited
# identity from ANY expected source; the highlight audit must agree, otherwise
# a correct citation of a reviewed equivalent source fails the gate for the
# wrong reason. The anchor source still wins when cited (deterministic, and
# the audit reports the anchor's page/blocks), but a citation matching a
# non-anchor expected source is a match, not a FAIL.


def test_citation_of_second_expected_source_matches():
    # Anchor is the table (block 354); the run cited the reviewed equivalent
    # chart source (block 353, page 1) — the same fact, an accepted source.
    gold = gold_row(
        block_ids=[354],
        extra_sources=[
            {"document_id": 1, "page_no": 1, "block_ids": [353], "chunk_ids": ["chart-353"], "quote": "total revenue"},
        ],
    )
    record = actual_record(citations=[citation([block(353, page_no=1)])])
    row = audit_record(gold, record)
    assert row.verdict == "PASS"
    assert row.matched is True
    assert row.actual_page == 1


def test_anchor_source_wins_when_both_cited():
    # Two citations: the anchor (block 9) and the second source (block 10).
    # The audit must report the anchor as the matched region.
    gold = gold_row(
        block_ids=[9],
        extra_sources=[
            {"document_id": 1, "page_no": 1, "block_ids": [10], "chunk_ids": ["chunk-0001"], "quote": "also"},
        ],
    )
    record = actual_record(
        citations=[
            citation([block(10)], chunk_id="chunk-0001"),
            citation([block(9)], chunk_id="chunk-0000"),
        ]
    )
    row = audit_record(gold, record)
    assert row.verdict == "PASS"
    assert row.expected_block_ids == [9]
    assert row.actual_block_ids == [9]


def test_wrong_block_fails_when_all_sources_checked():
    # Block 123 is in NO expected source — honest FAIL even with the
    # multi-source rule in place.
    gold = gold_row(
        block_ids=[9],
        extra_sources=[
            {"document_id": 1, "page_no": 1, "block_ids": [10], "chunk_ids": ["chunk-0001"], "quote": "also"},
        ],
    )
    record = actual_record(citations=[citation([block(123)])])
    row = audit_record(gold, record)
    assert row.verdict == "FAIL"
    assert row.matched is False


def test_second_source_page_mismatch_fails():
    # The cited block is a valid second source, but on the wrong page.
    gold = gold_row(
        block_ids=[9],
        extra_sources=[
            {"document_id": 1, "page_no": 2, "block_ids": [10], "chunk_ids": ["chunk-0001"], "quote": "also"},
        ],
    )
    record = actual_record(citations=[citation([block(10, page_no=1)], page_number=1)])
    row = audit_record(gold, record)
    assert row.verdict == "FAIL"
    assert any("page" in reason for reason in row.reasons)
