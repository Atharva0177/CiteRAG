"""P6-T07: citation highlight audit — the 20-citation gate (PRD §14 P6, §15).

Compares what a live run actually cited against the frozen gold
``expected_sources`` (``packages/eval/gold/final_v1.jsonl``): document, page,
block ids, bbox well-formedness, and quote availability. This is the
data-level half of the T07 acceptance — "click lands on correct page and
highlight matches stored PDF coordinates" — the UI/geometry half lives in the
Playwright specs (``apps/web/tests/e2e/citation_gate.spec.ts``).

Record contract (written by the live run driver, one JSON object per line):

    {"gold_id": ..., "question": ..., "refusal": bool,
     "citations": [<wire CitationResolution rows, as streamed in the answer
                    event: document_id, page_number, page_start, page_end,
                    quote, blocks[{block_id, page_no, class, bbox_pdf, ...}]>]}

Every function is pure (recorded rows in, audit rows out); ``main`` wires the
CLI. Matching rules (FR-VER-5 aware):

- an item is audited against **every** ``expected_sources`` entry in its gold
  row (rev-3 multi-source gold, D-P5-06): a citation matches when it matches
  any expected source, and the anchor (``expected_sources[0]``) wins the
  report when it matches — the same any-source rule P5's frozen precision
  matcher (``citation_metrics.gold_identities``) applies;
- a citation **matches** an expected source when it carries the same
  ``document_id`` and at least one stored ``block_id`` from the expectation —
  best-block **and** all-chunk-blocks fallbacks both count;
- the page check compares the expectation's ``page_no`` against the matched
  block's stored page **and** the citation's ``page_number`` (the page the
  viewer opens on);
- ``bbox_ok`` requires a well-formed, non-degenerate ``bbox_pdf``;
- ``quote_ok`` requires a non-empty citation quote (the acceptance's "citation
  quote is available");
- unanswerable items pass only on a clean refusal with no citations.

``select_sample`` picks the audit sample deterministically: rarest categories
first (table / multi-block / cross-page / refusal / text), round-robin, so the
20 sampled citations cannot all come from one easy corner of the corpus.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "AuditRow",
    "audit_record",
    "audit_all",
    "select_sample",
    "summarize",
    "write_csv",
    "main",
]

# Category priority for sample coverage: rarest/most interesting first.
_CATEGORY_ORDER = ["table", "multi-block", "cross-page", "refusal", "text"]


@dataclass(frozen=True)
class AuditRow:
    """One audited gold item: expected vs actual citation regions."""

    gold_id: str
    document_id: int | None
    expected_page: int | None
    expected_block_ids: list[int]
    actual_page: int | None
    actual_block_ids: list[int]
    matched: bool
    bbox_ok: bool
    quote_ok: bool
    category: str
    verdict: str
    reasons: list[str] = field(default_factory=list)
    outcome: str = "missing"
    cited: bool = False


def _outcome_and_cited(actual: dict[str, Any] | None) -> tuple[str, bool]:
    """Run outcome + citation presence from a live record.

    ``outcome`` is read from the record when present; without it the refusal
    flag is the best honest fallback. Missing record → ``("missing", False)``.
    """
    if actual is None:
        return "missing", False
    outcome = actual.get("outcome")
    if not outcome:
        outcome = "refusal" if actual.get("refusal") else "answer"
    return str(outcome), bool(actual.get("citations"))


def _wellformed_bbox(bbox: Any) -> bool:
    if not isinstance(bbox, list) or len(bbox) != 4:
        return False
    if not all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in bbox):
        return False
    left, top, right, bottom = bbox
    return right > left and bottom > top


def _category(citation: dict[str, Any], matched_block: dict[str, Any]) -> str:
    page_start = citation.get("page_start")
    page_end = citation.get("page_end")
    if page_start is not None and page_end is not None and page_start != page_end:
        return "cross-page"
    blocks = citation.get("blocks") or []
    if len(blocks) > 1:
        return "multi-block"
    cls = str(matched_block.get("class") or "")
    if cls.lower() == "table" or matched_block.get("html") is not None:
        return "table"
    return "text"


def _audit_unanswerable(gold: dict[str, Any], actual: dict[str, Any] | None) -> AuditRow:
    reasons: list[str] = []
    if actual is None:
        reasons.append("no live record for this gold item")
    elif not actual.get("refusal"):
        reasons.append("expected a refusal; the run answered")
    elif actual.get("citations"):
        reasons.append("refusal carried citations")
    outcome, cited = _outcome_and_cited(actual)
    return AuditRow(
        gold_id=str(gold["id"]),
        document_id=None,
        expected_page=None,
        expected_block_ids=[],
        actual_page=None,
        actual_block_ids=[],
        matched=False,
        bbox_ok=False,
        quote_ok=False,
        category="refusal",
        verdict="PASS" if not reasons else "FAIL",
        reasons=reasons,
        outcome=outcome,
        cited=cited,
    )


def audit_record(gold: dict[str, Any], actual: dict[str, Any] | None) -> AuditRow:
    """Audit one gold item against its live record (None = missing)."""
    gold_id = str(gold["id"])
    answerability = gold.get("answerability") or {}
    expected_sources = gold.get("expected_sources") or []
    if answerability.get("chunk") == "unanswerable" or not expected_sources:
        return _audit_unanswerable(gold, actual)

    if actual is None:
        return AuditRow(
            gold_id=gold_id,
            document_id=None,
            expected_page=None,
            expected_block_ids=[],
            actual_page=None,
            actual_block_ids=[],
            matched=False,
            bbox_ok=False,
            quote_ok=False,
            category="text",
            verdict="FAIL",
            reasons=["no live record for this gold item"],
            outcome="missing",
            cited=False,
        )

    # Frozen D-P5-06 revision: gold items may carry several expected_sources —
    # the anchor plus reviewed equivalent representations (052's chart-353,
    # 075's acceptance-table second source). P5's citation-precision matcher
    # accepts an identity from ANY expected source; the highlight audit agrees.
    # The anchor still wins when cited (deterministic reporting); a citation
    # matching a non-anchor expected source is a match, not a FAIL.
    expected = expected_sources[0]
    expected_doc = expected["document_id"]
    expected_page = expected["page_no"]
    expected_blocks = [int(b) for b in expected["block_ids"]]

    citations = actual.get("citations") or []
    matched_citation: dict[str, Any] | None = None
    matched_block: dict[str, Any] | None = None
    for source_index, source in enumerate(expected_sources):
        source_doc = source["document_id"]
        source_page = source["page_no"]
        source_blocks = [int(b) for b in source["block_ids"]]
        for citation in citations:
            if citation.get("document_id") != source_doc:
                continue
            for block in citation.get("blocks") or []:
                if int(block.get("block_id", -1)) in source_blocks:
                    matched_citation = citation
                    matched_block = block
                    expected_doc, expected_page = source_doc, source_page
                    expected_blocks = source_blocks
                    break
            if matched_block is not None:
                break
        if matched_block is not None:
            break

    reasons: list[str] = []
    if matched_block is None:
        reasons.append(
            f"no citation carries any expected source "
            f"(documents {sorted({s['document_id'] for s in expected_sources})}, "
            f"blocks {expected_blocks})"
        )
        category = "text"
    else:
        category = _category(matched_citation, matched_block)
        actual_page = int(matched_block["page_no"])
        if actual_page != expected_page:
            reasons.append(f"page {actual_page} != expected page {expected_page}")
        page_number = matched_citation.get("page_number")
        if page_number is not None and int(page_number) != expected_page:
            reasons.append(
                f"viewer opens page {page_number}, expected region page {expected_page}"
            )

    bbox_ok = matched_block is not None and _wellformed_bbox(matched_block.get("bbox_pdf"))
    if matched_block is not None and not bbox_ok:
        reasons.append("matched block bbox_pdf missing or degenerate")

    quote = (matched_citation or {}).get("quote") if matched_citation else None
    quote_ok = isinstance(quote, str) and quote.strip() != ""
    if matched_block is not None and not quote_ok:
        reasons.append("citation quote missing or empty")

    matched = matched_block is not None
    verdict = "PASS" if matched and not reasons else "FAIL"
    outcome, cited = _outcome_and_cited(actual)
    return AuditRow(
        gold_id=gold_id,
        document_id=expected_doc,
        expected_page=expected_page,
        expected_block_ids=expected_blocks,
        actual_page=int(matched_block["page_no"]) if matched_block is not None else None,
        actual_block_ids=(
            [int(b["block_id"]) for b in (matched_citation or {}).get("blocks", [])]
            if matched_citation is not None
            else []
        ),
        matched=matched,
        bbox_ok=bbox_ok,
        quote_ok=quote_ok,
        category=category,
        verdict=verdict,
        reasons=reasons,
        outcome=outcome,
        cited=cited,
    )


def audit_all(gold_rows: list[dict[str, Any]], actual_records: list[dict[str, Any]]) -> list[AuditRow]:
    """Join gold rows to live records by gold_id; missing records fail honestly."""
    by_id = {str(record["gold_id"]): record for record in actual_records}
    return [audit_record(gold, by_id.get(str(gold["id"]))) for gold in gold_rows]


def select_sample(rows: list[AuditRow], n: int = 20) -> list[AuditRow]:
    """Deterministic coverage sample: rarest categories first, round-robin.

    Verdicts are *not* consulted — the sample must stay honest, not curated
    to pass. Order within a category is input order (gold_id-sorted upstream).
    """
    buckets: dict[str, list[AuditRow]] = {}
    for row in rows:
        buckets.setdefault(row.category, []).append(row)

    # Rare categories first; ties by category name for determinism.
    def order_key(name: str) -> tuple[int, int, str]:
        rank = (
            _CATEGORY_ORDER.index(name)
            if name in _CATEGORY_ORDER
            else len(_CATEGORY_ORDER)
        )
        return (len(buckets[name]), rank, name)

    order = sorted(buckets, key=order_key)
    cursors = {name: 0 for name in buckets}
    sample: list[AuditRow] = []
    while len(sample) < n and any(cursors[name] < len(buckets[name]) for name in order):
        for name in order:
            if len(sample) >= n:
                break
            index = cursors[name]
            if index < len(buckets[name]):
                cursors[name] = index + 1
                sample.append(buckets[name][index])
    return sample


def select_gate_sample(rows: list[AuditRow], n: int = 20) -> list[AuditRow]:
    """The 20-citation gate population: items the run answered *with citations*.

    Refusal/failure/missing rows stay audited and visible (honest verdicts,
    proof-doc counts) — they simply have no highlight to sample. The filter
    never consults verdicts: an answered row that cited the wrong block is
    still in the population and can still fail the gate.
    """
    population = [row for row in rows if row.outcome == "answer" and row.cited]
    return select_sample(population, n=n)


def summarize(rows: list[AuditRow]) -> dict[str, Any]:
    passed = sum(1 for row in rows if row.verdict == "PASS")
    failed = sum(1 for row in rows if row.verdict == "FAIL")
    return {
        "total": len(rows),
        "pass": passed,
        "fail": failed,
        "gate_20_of_20": failed == 0 and len(rows) >= 20,
    }


_CSV_COLUMNS = [
    "gold_id",
    "document_id",
    "expected_page",
    "expected_block_ids",
    "actual_page",
    "actual_block_ids",
    "matched",
    "bbox_ok",
    "quote_ok",
    "category",
    "outcome",
    "cited",
    "verdict",
    "reasons",
]


def write_csv(rows: list[AuditRow], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "gold_id": row.gold_id,
                    "document_id": row.document_id,
                    "expected_page": row.expected_page,
                    "expected_block_ids": ";".join(str(b) for b in row.expected_block_ids),
                    "actual_page": row.actual_page,
                    "actual_block_ids": ";".join(str(b) for b in row.actual_block_ids),
                    "matched": str(row.matched).lower(),
                    "bbox_ok": str(row.bbox_ok).lower(),
                    "quote_ok": str(row.quote_ok).lower(),
                    "category": row.category,
                    "outcome": row.outcome,
                    "cited": str(row.cited).lower(),
                    "verdict": row.verdict,
                    "reasons": "; ".join(row.reasons),
                }
            )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", type=Path, required=True, help="frozen gold jsonl")
    parser.add_argument("--actual", type=Path, required=True, help="live-run citation records jsonl")
    parser.add_argument("--out", type=Path, required=True, help="audit CSV output")
    parser.add_argument("--sample", type=int, default=20, help="sample size (0 = audit every row)")
    parser.add_argument(
        "--population", choices=("all", "gate"), default="all",
        help="all = sample every audited row; gate = sample only rows the run "
             "answered with citations (refusal/failure/missing stay audited and "
             "counted, never silently dropped)",
    )
    args = parser.parse_args(argv)

    gold_rows = _read_jsonl(args.gold)
    actual_records = _read_jsonl(args.actual)
    rows = audit_all(gold_rows, actual_records)
    if args.population == "gate":
        excluded = [row for row in rows if not (row.outcome == "answer" and row.cited)]
        counts: dict[str, int] = {}
        for row in excluded:
            key = f"{row.category}/{row.outcome}"
            counts[key] = counts.get(key, 0) + 1
        print(f"gate population: {len(rows) - len(excluded)} answered-with-citations "
              f"rows; excluded (still audited, counted): {json.dumps(counts, sort_keys=True)}")
        rows = [row for row in rows if row.outcome == "answer" and row.cited]
    sample = select_sample(rows, n=args.sample) if args.sample > 0 else rows
    write_csv(sample, args.out)
    summary = summarize(sample)
    print(json.dumps(summary, indent=2))
    for row in sample:
        if row.verdict == "FAIL":
            print(f"FAIL {row.gold_id}: {'; '.join(row.reasons)}", file=sys.stderr)
    return 0 if summary["gate_20_of_20"] else 1


if __name__ == "__main__":
    raise SystemExit(main())