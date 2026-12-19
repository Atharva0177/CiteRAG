"""P4-T08: draft-quality metrics over the recorded answer corpus (PRD §13).

Every function is pure: recorded corpus rows (as written by
:mod:`packages.eval.run_answer_draft`) in, numbers and violations out. The
metrics the P4 gate needs:

- **citation precision** — displayed claim citations whose ``(document_id,
  chunk_id)`` identity is in that item's gold ``expected_sources``. Chips
  cite context labels (``C1..Cn``); the trace's ``context.labels`` map
  resolves a label to the stored chunk id, so matching is exact, never
  heuristic.
- **unsupported claim rate** — verifier ``unsupported`` verdicts over every
  initial factual claim across the corpus (all attempts counted; the P4 gate
  ceiling is 3%). ``failed``/``unavailable`` claims are counted separately:
  they are fail-closed, not judged unsupported.
- **citation coverage** — gold expected chunks actually cited by the final
  display (the recall preparation P5-T02 measures against).

:func:`audit_corpus` implements the task's Verify rule and must FAIL the
corpus when a displayed claim lacks a valid citation or carries a
failed/unsupported verdict, or when a verifier-removed claim's text appears
in the final output.
"""
from __future__ import annotations

from typing import Any

__all__ = [
    "gold_identities",
    "cited_identities",
    "citation_precision",
    "unsupported_claim_rate",
    "citation_coverage",
    "audit_corpus",
    "measure",
]


def _answer_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        record
        for record in records
        if record.get("outcome") == "answer" and record.get("answer_json")
    ]


def _labels(record: dict[str, Any]) -> dict[str, str]:
    trace = record.get("trace") or {}
    context = trace.get("context") or {}
    return dict(context.get("labels") or {})


def gold_identities(record: dict[str, Any]) -> set[tuple[int, str]]:
    """``(document_id, chunk_id)`` pairs the gold item expects to be cited."""
    identities: set[tuple[int, str]] = set()
    for source in (record.get("gold") or {}).get("expected_sources") or []:
        document_id = source.get("document_id")
        for chunk_id in source.get("chunk_ids") or []:
            identities.add((int(document_id), str(chunk_id)))
    return identities


def cited_identities(
    record: dict[str, Any],
) -> list[tuple[int, int | None, str | None]]:
    """One entry per displayed citation chip: ``(claim_index, document_id, chunk_id)``.

    The chip ``chunk_id`` is the context label; ``_labels`` resolves it to
    the stored chunk id (``None`` when the trace cannot resolve the label —
    such a chip can never match gold and stays visible as unmatched).
    """
    labels = _labels(record)
    answer_json = record.get("answer_json") or {}
    cited: list[tuple[int, int | None, str | None]] = []
    for chip in answer_json.get("citations") or []:
        label = chip.get("chunk_id")
        document_id = chip.get("document_id")
        cited.append((
            int(chip.get("claim_index", -1)),
            int(document_id) if document_id is not None else None,
            labels.get(str(label)),
        ))
    return cited


def citation_precision(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Fraction of displayed citation chips whose identity is in the gold set."""
    displayed = matched = 0
    per_record: list[dict[str, Any]] = []
    for record in _answer_records(records):
        gold = gold_identities(record)
        record_matched = 0
        for _claim_index, document_id, chunk_id in cited_identities(record):
            displayed += 1
            if document_id is not None and chunk_id is not None:
                if (document_id, chunk_id) in gold:
                    matched += 1
                    record_matched += 1
        per_record.append({"item_id": record.get("item_id"), "matched": record_matched})
    return {
        "precision": (matched / displayed) if displayed else None,
        "matched": matched,
        "displayed": displayed,
        "per_record": per_record,
    }


def unsupported_claim_rate(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Verifier ``unsupported`` verdicts over all initial claims (all attempts)."""
    claims = unsupported = unavailable = 0
    for record in records:
        for verifier_record in record.get("verifier_records") or []:
            for claim in verifier_record.get("claims") or []:
                claims += 1
                verdict = claim.get("verdict")
                status = claim.get("status")
                if verdict == "unsupported":
                    unsupported += 1
                elif status in ("failed", "unavailable") or verdict is None:
                    unavailable += 1
    return {
        "rate": (unsupported / claims) if claims else None,
        "unsupported": unsupported,
        "unavailable": unavailable,
        "claims": claims,
    }


def citation_coverage(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Gold expected chunks actually cited by the final display (per item)."""
    expected_total = covered_total = 0
    # Missing entries carry the item id: two items can miss the same gold
    # chunk, and the report must attribute each miss to its item.
    missing: list[tuple[Any, int, str]] = []
    for record in _answer_records(records):
        gold = gold_identities(record)
        cited = {
            (document_id, chunk_id)
            for _claim, document_id, chunk_id in cited_identities(record)
            if document_id is not None and chunk_id is not None
        }
        expected_total += len(gold)
        covered_total += len(gold & cited)
        missing.extend(
            sorted((record.get("item_id"), document_id, chunk_id) for document_id, chunk_id in gold - cited)
        )
    return {
        "coverage": (covered_total / expected_total) if expected_total else None,
        "expected": expected_total,
        "covered": covered_total,
        "missing": missing,
    }


def _displayed_claims(record: dict[str, Any]) -> list[dict[str, Any]]:
    answer_json = record.get("answer_json") or {}
    claims: list[dict[str, Any]] = []
    for paragraph in answer_json.get("paragraphs") or []:
        for sentence in paragraph or []:
            if sentence.get("type") == "claim":
                claims.append(sentence)
    return claims


def _final_verdicts(record: dict[str, Any]) -> dict[int, dict[str, Any]]:
    verifier_records = record.get("verifier_records") or []
    if not verifier_records:
        return {}
    last = verifier_records[-1] or {}
    return {
        int(claim["claim_index"]): claim
        for claim in last.get("claims") or []
        if claim.get("claim_index") is not None
    }


def audit_corpus(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """P4 gate Verify rule: returns violations; an empty list means the pass.

    A violation is raised when a displayed claim

    - lacks a valid citation (no cited chunk ids or no quote),
    - carries an ``unsupported`` verdict (chip or final verifier record),
    - carries a failed structural/quote check or an ``unavailable`` verdict,
    - or when a verifier-removed claim's text appears in the final output.
    """
    violations: list[dict[str, Any]] = []
    for record in records:
        item_id = record.get("item_id")
        if record.get("outcome") != "answer" or not record.get("answer_json"):
            continue
        answer_json = record["answer_json"]
        chip_verdicts: dict[int, list[str]] = {}
        for chip in answer_json.get("citations") or []:
            chip_verdicts.setdefault(int(chip.get("claim_index", -1)), []).append(
                str(chip.get("verdict"))
            )
        final_verdicts = _final_verdicts(record)

        for position, sentence in enumerate(_displayed_claims(record)):
            claim_index = sentence.get("claim_index")
            claim_index = int(claim_index) if claim_index is not None else position
            kinds: set[str] = set()
            if not sentence.get("chunk_ids") or not sentence.get("quote"):
                kinds.add("claim_without_citation")
            verdicts = chip_verdicts.get(claim_index, [])
            final_claim = final_verdicts.get(claim_index)
            if "unsupported" in verdicts or (
                final_claim is not None and final_claim.get("verdict") == "unsupported"
            ):
                kinds.add("unsupported_displayed")
            if final_claim is not None and (
                final_claim.get("status") in ("failed", "unavailable")
                or final_claim.get("verdict") is None
            ):
                kinds.add("failed_check_displayed")
            for kind in sorted(kinds):
                violations.append({
                    "item_id": item_id,
                    "violation": kind,
                    "claim_index": claim_index,
                    "detail": str(sentence.get("text", ""))[:200],
                })

        # A removed claim's text must never reappear in the final output.
        removed_texts = [
            removed.get("text")
            for attempt in ((record.get("trace") or {}).get("pipeline") or {}).get(
                "attempts"
            ) or []
            for removed in attempt.get("removed") or []
            if removed.get("text")
        ]
        if removed_texts:
            displayed_texts = {
                str(sentence.get("text", "")) for sentence in _displayed_claims(record)
            }
            summary = str(answer_json.get("summary") or "")
            for text in removed_texts:
                if text in displayed_texts or (summary and text in summary):
                    violations.append({
                        "item_id": item_id,
                        "violation": "removed_claim_displayed",
                        "claim_index": None,
                        "detail": str(text)[:200],
                    })
    return violations


def measure(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate the corpus measurement the P4 gate reports."""
    return {
        "counts": {
            "records": len(records),
            "answers": sum(1 for r in records if r.get("outcome") == "answer"),
            "refusals": sum(1 for r in records if r.get("outcome") == "refusal"),
            "failures": sum(1 for r in records if r.get("outcome") == "failure"),
        },
        "citation_precision": citation_precision(records),
        "unsupported_claim_rate": unsupported_claim_rate(records),
        "citation_coverage": citation_coverage(records),
        "audit_violations": audit_corpus(records),
    }