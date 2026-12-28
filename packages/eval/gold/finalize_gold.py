"""P5-T01: derive ``final_v1.jsonl`` from ``draft_v1.jsonl`` with reviewed label edits.

The final gold set (D-F11) is *derived*, never hand-edited: every item is copied from
``draft_v1`` with its ID renumbered (``gold-draft-v1-NNN`` → ``gold-final-v1-NNN``) and
the dataset tag flipped, then the label-accuracy review corrections in
``REVIEWED_EDITS``, ``REVIEWED_REMOVALS``, and ``REVIEWED_ADDITIONS`` (proof/P5/
label_review.md) are applied on top. Determinism: same inputs produce byte-identical
output (sorted keys, stable line order, LF line endings).

Usage:
    python packages/eval/gold/finalize_gold.py [--check]

``--check`` verifies an existing ``final_v1.jsonl`` matches what would be regenerated
(exit 0) without rewriting it. Without the flag the file is (re)written and its SHA-256
printed for the freeze record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRAFT_PATH = HERE / "draft_v1.jsonl"
FINAL_PATH = HERE / "final_v1.jsonl"

# Label-accuracy review corrections (P5-T01, proof/P5/label_review.md). Keyed by the
# DRAFT id; values are field replacements applied after the ID/tag renumber. The 058
# relabel is the only correction — everything else stands as draft second-pass-approved.
REVIEWED_EDITS: dict[str, dict] = {
    "gold-draft-v1-058": {
        "category": "table",
        "expected_answer": (
            "Aetheris Systems states annual PTO accrual in days by tenure tier: 18 days "
            "(144 hrs) per year for 0 to 2 years of service, 22 days (176 hrs) for 3 to 5 "
            "years, and 26 days for 6+ years. Accrual is bi-weekly starting on the first "
            "day of employment."
        ),
        "expected_sources": [
            {
                "document_id": 11,
                "page_no": 1,
                "block_ids": [317],
                "chunk_ids": ["table-part-317-0"],
                "quote": "0 to 2 Years & 18 Days (144 hrs) & 5.54 hrs & 5 Days (40 hrs)",
            },
            {
                "document_id": 11,
                "page_no": 1,
                "block_ids": [316],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "Full-time employees accrue Paid Time Off on a bi-weekly basis "
                    "starting on their first day of employment."
                ),
            },
        ],
        "answerability": {"page": "answerable", "chunk": "answerable"},
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "P5-T01 label re-review (2026-12-22): the draft labeled this near-miss "
                "unanswerable on a 'single figure' reading, but stored block 317 states the "
                "annual accrual in days by tenure tier (18/22/26), which answers the "
                "question directly. Relabeled answerable/table from the stored document "
                "text; see proof/P5/label_review.md."
            ),
        },
    },
}


# Items removed by the P5-T01 review (proof/P5/label_review.md), keyed by DRAFT id.
# 050 asks for the same fact as 052 (Aetheris Q3 2026 total revenue $142.8M, +14.2% YoY
# from $125.0M): 050 anchors it to narrative block 351 with a figure-free prefix quote,
# while 052 anchors the identical answer to the income-statement table row (block 354)
# with a complete verbatim quote. Removing the weaker duplicate keeps the stronger-anchored
# item; paired with the reviewed addition below it restores the ≥15% unanswerable floor
# within the 60–100 size bound (15/100; adding to 101 items would both exceed the bound
# and still miss the floor at 14.85%).
REVIEWED_REMOVALS: frozenset[str] = frozenset({"gold-draft-v1-050"})

# Items added by the P5-T01 review, already in final form (owner decision 2026-12-22:
# restore the unanswerable floor). 101 is a genuine near-miss verified against stored
# document text: doc 1 (Northstar handbook) has no home-office allowance, while doc 2
# (Northwind handbook) does — answering from doc 2 would be a company-attribution error.
REVIEWED_ADDITIONS: list[dict] = [
    {
        "id": "gold-final-v1-101",
        "dataset": "final_v1",
        "question": (
            "What home office equipment allowance does Northstar Analytics provide for "
            "employees who work remotely?"
        ),
        "language": "en",
        "category": "unanswerable",
        "collection": "owner-docs",
        "document_scope": [1, 2],
        "expected_answer": None,
        "expected_sources": [],
        "answerability": {"page": "unanswerable", "chunk": "unanswerable"},
        "review": {
            "status": "first_pass",
            "notes": (
                "P5-T01 floor-restoration addition (2026-12-22, owner decision): the "
                "Northstar employee handbook (doc 1, 2 pages, 30 stored blocks) covers "
                "remote work (block 10: up to three days per week, company-managed device "
                "for restricted data) and travel reimbursement (block 17), but states no "
                "home-office equipment allowance or stipend anywhere. The one-time INR "
                "25,000 home-office allowance and INR 1,200 monthly internet "
                "reimbursement exist only in the Northwind Technologies handbook (doc 2, "
                "block 49) — a different company; answering from doc 2 would be a "
                "company-attribution error. Added so the unanswerable share reaches "
                "15/100 = 15% (D-F11 floor); see proof/P5/label_review.md."
            ),
        },
    },
]


def _renumber(item_id: str) -> str:
    if not item_id.startswith("gold-draft-v1-"):
        raise ValueError(f"unexpected draft id {item_id!r}")
    return "gold-final-v1-" + item_id[len("gold-draft-v1-"):]


def build_final_items(draft_lines: list[str]) -> list[dict]:
    items: list[dict] = []
    edited: set[str] = set()
    removed: set[str] = set()
    for line in draft_lines:
        if not line.strip():
            continue
        item = json.loads(line)
        draft_id = item["id"]
        if not draft_id.startswith("gold-draft-v1-"):
            raise ValueError(f"unexpected draft id {draft_id!r}")
        if draft_id in REVIEWED_REMOVALS:
            removed.add(draft_id)
            continue
        item["id"] = _renumber(draft_id)
        item["dataset"] = "final_v1"
        if draft_id in REVIEWED_EDITS:
            item.update(REVIEWED_EDITS[draft_id])
            edited.add(draft_id)
        items.append(item)
    missing = set(REVIEWED_EDITS) - edited
    if missing:
        raise ValueError(f"reviewed edits reference unknown draft ids: {sorted(missing)}")
    unknown_removals = REVIEWED_REMOVALS - removed
    if unknown_removals:
        raise ValueError(
            f"reviewed removals reference unknown draft ids: {sorted(unknown_removals)}"
        )
    known_ids = {item["id"] for item in items}
    for addition in REVIEWED_ADDITIONS:
        if addition["id"] in known_ids:
            raise ValueError(f"reviewed addition id collision: {addition['id']}")
        known_ids.add(addition["id"])
        items.append(dict(addition))
    return items


def render(items: list[dict]) -> str:
    return "".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for item in items
    )


def composition(items: list[dict]) -> Counter:
    return Counter(item["category"] for item in items)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the existing final_v1.jsonl matches the regenerated bytes",
    )
    args = parser.parse_args(argv)

    draft_lines = DRAFT_PATH.read_text(encoding="utf-8").splitlines()
    items = build_final_items(draft_lines)
    text = render(items)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()

    if args.check:
        if not FINAL_PATH.exists():
            print(f"FAIL: {FINAL_PATH} does not exist")
            return 1
        current = FINAL_PATH.read_bytes()
        if current != text.encode("utf-8"):
            print("FAIL: final_v1.jsonl does not match the regenerated bytes")
            return 1
        print(f"OK: final_v1.jsonl matches ({len(items)} items, sha256 {digest})")
        return 0

    FINAL_PATH.write_text(text, encoding="utf-8", newline="\n")
    counts = composition(items)
    print(f"wrote {FINAL_PATH} ({len(items)} items, sha256 {digest})")
    for name in ("factoid", "table", "multi_passage", "cross_document", "unanswerable"):
        print(f"  {name}: {counts.get(name, 0)}")
    langs = Counter(item["language"] for item in items)
    print(f"  languages: {dict(sorted(langs.items()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())