"""P4-T08 RED tests: draft citation metrics + corpus audit (PRD §13, P4 gate).

Every function here is pure: records in, numbers/violations out. The recorded
corpus itself is produced by ``packages.eval.run_answer_draft`` (tested
separately); these tests pin the measurement contract the P4 gate relies on:

- citation precision: displayed claim citations vs gold expected sources,
- unsupported claim rate: verifier verdicts over all initial claims,
- citation coverage: gold expected chunks actually cited (recall prep),
- audit: displayed claims must carry valid citations and never carry an
  unsupported / failed-quote verdict or a removed claim's text.
"""
from __future__ import annotations

from packages.eval.citation_metrics import (
    audit_corpus,
    citation_coverage,
    citation_precision,
    measure,
    unsupported_claim_rate,
)

DOC_ID = 7
CHUNK_A = "chunk-0000"
CHUNK_B = "chunk-0001"


def sentence(
    text: str = "The hub supports 32 channels.",
    *,
    claim_index: int = 0,
    chunk_ids: list[str] | None = None,
    quote: str = "The hub supports 32 channels.",
) -> dict:
    return {
        "text": text,
        "type": "claim",
        "badge": "verified",
        "chunk_ids": chunk_ids if chunk_ids is not None else ["C1"],
        "quote": quote,
        "claim_index": claim_index,
    }


def chip(
    claim_index: int = 0,
    *,
    verdict: str = "supported",
    label: str = "C1",
    document_id: int = DOC_ID,
    quote: str = "The hub supports 32 channels.",
) -> dict:
    return {
        "claim_index": claim_index,
        "verdict": verdict,
        "chunk_id": label,
        "document_id": document_id,
        "match": "single_block",
        "quote": quote,
        "page_start": 1,
        "page_end": 1,
        "blocks": [],
    }


def verdict_claim(
    claim_index: int, verdict: str, *, status: str | None = None, quote_ok: bool = True
) -> dict:
    return {
        "claim_index": claim_index,
        "text": f"Claim {claim_index}.",
        "quote_ok": quote_ok,
        "verdict": verdict,
        "reason": "matches context",
        "status": status if status is not None else verdict,
    }


def make_record(
    item_id: str = "gold-draft-v1-001",
    *,
    outcome: str = "answer",
    n_claims: int = 1,
    verdicts: list[str] | None = None,
    cited_labels: list[str] | None = None,
    gold_chunk_ids: list[str] | None = None,
    gold_doc_ids: list[int] | None = None,
    labels: dict[str, str] | None = None,
    summary: str = "summary text",
    attempts: list[dict] | None = None,
) -> dict:
    """One synthetic corpus record with answer paragraphs, chips, verdicts, gold."""
    verdicts = verdicts or ["supported"] * n_claims
    cited_labels = cited_labels if cited_labels is not None else ["C1"][:n_claims]
    paragraphs = [
        [
            sentence(
                f"Claim sentence {i}.",
                claim_index=i,
                chunk_ids=[cited_labels[i]] if i < len(cited_labels) else [],
            )
            for i in range(n_claims)
        ]
    ]
    citations = [
        chip(i, verdict=verdicts[i], label=cited_labels[i])
        for i in range(n_claims)
        if i < len(cited_labels)
    ]
    cids = gold_chunk_ids or [CHUNK_A]
    docs = gold_doc_ids or [DOC_ID] * len(cids)
    gold_sources = [
        {
            "document_id": docs[k],
            "page_no": 1,
            "block_ids": [9 + k],
            "chunk_ids": [cid],
            "quote": f"gold quote {k}",
        }
        for k, cid in enumerate(cids)
    ]
    verifier_claims = [verdict_claim(i, verdicts[i]) for i in range(n_claims)]
    answer_json = None
    if outcome == "answer":
        answer_json = {"summary": summary, "paragraphs": paragraphs, "citations": citations}
    return {
        "schema_version": 1,
        "task": "P4-T08",
        "item_id": item_id,
        "question": "question?",
        "category": "factoid",
        "language": "en",
        "collection_id": 1,
        "conversation_id": 1,
        "trace_id": "t" * 32,
        "outcome": outcome,
        "refusal_reason": None if outcome == "answer" else "all claims removed",
        "error": None,
        "answer_json": answer_json,
        "verifier_records": [
            {"status": "ok", "model": "verify-model", "claims": verifier_claims}
        ],
        "trace": {
            "outcome": outcome,
            "context": {"labels": labels if labels is not None else {"C1": CHUNK_A}},
            "pipeline": {
                "regenerations": 0,
                "attempts": attempts if attempts is not None else [
                    {"attempt": 1, "removed": [], "outcome": outcome}
                ],
            },
            "gateway_calls": {"total": 4},
        },
        "gold": {
            "expected_answer": "expected",
            "expected_sources": gold_sources,
            "answerability": {"page": "answerable"},
            "review_status": "second_pass_approved",
        },
        "config_hash": "c" * 64,
        "git_sha": "s" * 40,
        "created_at": "2026-12-19T00:00:00.000Z",
    }


# ---------------------------------------------------------------------------
# Citation precision
# ---------------------------------------------------------------------------


def test_precision_all_cited_chunks_match_gold():
    records = [make_record(gold_chunk_ids=[CHUNK_A], cited_labels=["C1"],
                           labels={"C1": CHUNK_A})]
    report = citation_precision(records)
    assert report["precision"] == 1.0
    assert report["displayed"] == 1
    assert report["matched"] == 1


def test_precision_counts_chunk_mismatch_against_gold():
    # Two claims, both cite C1 (-> CHUNK_A); gold expects CHUNK_A and CHUNK_B.
    records = [
        make_record(
            n_claims=2,
            gold_chunk_ids=[CHUNK_A, CHUNK_B],
            cited_labels=["C1", "C1"],
            labels={"C1": CHUNK_A},
        )
    ]
    report = citation_precision(records)
    # Claim 0 cites CHUNK_A (in gold); claim 1 also cites CHUNK_A but gold's
    # second source is CHUNK_B — precision counts cited identities present in
    # the gold expected set, so both cited identities match.
    assert report["precision"] == 1.0
    # With a cited chunk absent from gold, precision drops:
    records2 = [
        make_record(
            n_claims=1,
            gold_chunk_ids=[CHUNK_B],
            cited_labels=["C1"],
            labels={"C1": CHUNK_A},
        )
    ]
    report2 = citation_precision(records2)
    assert report2["precision"] == 0.0
    assert report2["matched"] == 0
    assert report2["displayed"] == 1


def test_precision_skips_refusal_and_failure_records():
    records = [
        make_record(outcome="refusal"),
        make_record(outcome="failure"),
        make_record(item_id="gold-draft-v1-002"),
    ]
    report = citation_precision(records)
    assert report["displayed"] == 1  # only the answer record counts


def test_precision_none_without_answer_records():
    records = [make_record(outcome="refusal")]
    report = citation_precision(records)
    assert report["precision"] is None
    assert report["displayed"] == 0


def test_precision_uses_document_id_with_chunk_id():
    # Same chunk id string under a different document must NOT match gold.
    records = [
        make_record(
            n_claims=1,
            gold_doc_ids=[99],
            gold_chunk_ids=[CHUNK_A],
            cited_labels=["C1"],
            labels={"C1": CHUNK_A},
        )
    ]
    report = citation_precision(records)
    assert report["precision"] == 0.0


# ---------------------------------------------------------------------------
# Unsupported claim rate
# ---------------------------------------------------------------------------


def test_unsupported_rate_counts_verdicts_over_all_claims():
    records = [
        make_record("gold-draft-v1-001", n_claims=4,
                    verdicts=["supported", "unsupported", "partial", "supported"]),
        make_record("gold-draft-v1-002", n_claims=4,
                    verdicts=["supported"] * 4),
    ]
    report = unsupported_claim_rate(records)
    assert report["claims"] == 8
    assert report["unsupported"] == 1
    assert report["rate"] == 0.125


def test_unsupported_rate_none_without_verifier_records():
    report = unsupported_claim_rate([make_record(outcome="refusal", n_claims=4)])
    # refusal records still ran the verifier; a record with no verifier
    # records contributes nothing and must not divide by zero.
    empty = [
        {
            **make_record(outcome="failure"),
            "verifier_records": [],
        }
    ]
    assert unsupported_claim_rate(empty)["rate"] is None
    assert report["claims"] == 4  # refusal record still carries verdicts


def test_unsupported_rate_counts_failed_and_unavailable_verdicts():
    records = [
        make_record(
            n_claims=2,
            verdicts=["supported", "unsupported"],
        )
    ]
    records[0]["verifier_records"][0]["claims"][1].update(
        {"verdict": None, "status": "unavailable", "quote_ok": True}
    )
    report = unsupported_claim_rate(records)
    # unavailable is not an "unsupported" verdict; it is fail-closed and
    # counted separately so the gate metric stays honest.
    assert report["unsupported"] == 0
    assert report["unavailable"] == 1
    assert report["rate"] == 0.0


# ---------------------------------------------------------------------------
# Citation coverage (recall preparation)
# ---------------------------------------------------------------------------


def test_coverage_full_when_all_expected_chunks_cited():
    records = [
        make_record(
            n_claims=2,
            gold_chunk_ids=[CHUNK_A, CHUNK_B],
            cited_labels=["C1", "C2"],
            labels={"C1": CHUNK_A, "C2": CHUNK_B},
        )
    ]
    report = citation_coverage(records)
    assert report["coverage"] == 1.0
    assert report["expected"] == 2
    assert report["covered"] == 2


def test_coverage_lists_missing_expected_chunks():
    records = [
        make_record(
            n_claims=1,
            gold_chunk_ids=[CHUNK_A, CHUNK_B],
            cited_labels=["C1"],
            labels={"C1": CHUNK_A},
        )
    ]
    report = citation_coverage(records)
    assert report["coverage"] == 0.5
    # Missing entries carry the item id so two items missing the same gold
    # chunk are distinguishable in the report (draft_metrics.md).
    assert report["missing"] == [("gold-draft-v1-001", DOC_ID, CHUNK_B)]


def test_coverage_none_without_answer_records():
    report = citation_coverage([make_record(outcome="refusal")])
    assert report["coverage"] is None
    assert report["expected"] == 0


# ---------------------------------------------------------------------------
# Audit (P4 gate Verify: script FAILS on these)
# ---------------------------------------------------------------------------


def test_audit_passes_clean_corpus():
    records = [
        make_record(),
        make_record("gold-draft-v1-002", n_claims=2,
                    gold_chunk_ids=[CHUNK_A, CHUNK_B],
                    cited_labels=["C1", "C2"],
                    labels={"C1": CHUNK_A, "C2": CHUNK_B}),
        make_record("gold-draft-v1-003", outcome="refusal"),
    ]
    assert audit_corpus(records) == []


def test_audit_flags_displayed_claim_without_citation():
    record = make_record(n_claims=1)
    record["answer_json"]["paragraphs"][0][0]["chunk_ids"] = []
    violations = audit_corpus([record])
    assert any(v["violation"] == "claim_without_citation" for v in violations)


def test_audit_flags_displayed_claim_without_quote():
    record = make_record(n_claims=1)
    record["answer_json"]["paragraphs"][0][0]["quote"] = ""
    violations = audit_corpus([record])
    assert any(v["violation"] == "claim_without_citation" for v in violations)


def test_audit_flags_unsupported_verdict_on_displayed_claim():
    record = make_record(n_claims=1, verdicts=["unsupported"])
    violations = audit_corpus([record])
    assert any(v["violation"] == "unsupported_displayed" for v in violations)
    assert violations[0]["item_id"] == record["item_id"]


def test_audit_flags_failed_quote_verdict_on_displayed_claim():
    record = make_record(n_claims=1, verdicts=["supported"])
    record["verifier_records"][0]["claims"][0].update(
        {"verdict": None, "status": "failed", "quote_ok": False}
    )
    violations = audit_corpus([record])
    assert any(v["violation"] == "failed_check_displayed" for v in violations)


def test_audit_flags_removed_claim_text_in_final_output():
    # The helper's displayed sentence text is "Claim sentence 0."; a removed
    # claim reusing that text must be flagged.
    removed_text = "Claim sentence 0."
    record = make_record(n_claims=1)
    record["trace"]["pipeline"]["attempts"] = [
        {
            "attempt": 1,
            "outcome": "answer",
            "removed": [
                {
                    "claim_index": 1,
                    "text": removed_text,
                    "status": "unsupported",
                    "reason": "contradicts context",
                    "chunk_ids": ["C2"],
                }
            ],
        }
    ]
    violations = audit_corpus([record])
    assert any(v["violation"] == "removed_claim_displayed" for v in violations)


def test_audit_ignores_removed_claims_absent_from_final_output():
    record = make_record(n_claims=1)
    record["trace"]["pipeline"]["attempts"] = [
        {
            "attempt": 1,
            "outcome": "answer",
            "removed": [
                {
                    "claim_index": 1,
                    "text": "A completely different removed sentence.",
                    "status": "unsupported",
                    "reason": "contradicts context",
                    "chunk_ids": ["C2"],
                }
            ],
        }
    ]
    assert audit_corpus([record]) == []


# ---------------------------------------------------------------------------
# Aggregate measure
# ---------------------------------------------------------------------------


def test_measure_aggregates_all_metrics_and_counts():
    records = [
        make_record(),
        make_record("gold-draft-v1-002", n_claims=2,
                    verdicts=["supported", "partial"],
                    gold_chunk_ids=[CHUNK_A, CHUNK_B],
                    cited_labels=["C1", "C1"],
                    labels={"C1": CHUNK_A}),
        make_record("gold-draft-v1-003", outcome="refusal",
                    verdicts=["unsupported", "unsupported"], n_claims=2),
    ]
    result = measure(records)
    assert result["counts"]["records"] == 3
    assert result["counts"]["answers"] == 2
    assert result["counts"]["refusals"] == 1
    assert result["citation_precision"]["displayed"] == 3  # 1 + 2 chips
    assert result["unsupported_claim_rate"]["claims"] == 5
    assert result["unsupported_claim_rate"]["unsupported"] == 2
    assert result["citation_coverage"]["expected"] == 3  # A (rec 1) + A, B (rec 2)
    assert result["audit_violations"] == []  # partial survives with a badge