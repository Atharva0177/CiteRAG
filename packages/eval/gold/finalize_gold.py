"""P5-T01: derive ``final_v1.jsonl`` from ``draft_v1.jsonl`` with reviewed label edits.

The final gold set (D-F11) is *derived*, never hand-edited: every item is copied from
``draft_v1`` with its ID renumbered (``gold-draft-v1-NNN`` → ``gold-final-v1-NNN``) and
the dataset tag flipped, then the label-accuracy review corrections in
``REVIEWED_EDITS``, ``REVIEWED_REMOVALS``, and ``REVIEWED_ADDITIONS`` (proof/P5/
label_review.md) are applied on top.

2027-01-02 re-pin (D-P5-08): on top of the reviewed edits, every source's ``chunk_ids``
is remapped to the chunks carrying its ``block_ids`` in the current index, via the
committed ``block_chunk_map.json`` artifact (block -> [[document_id, chunk_id], ...],
extracted from ``chunk_blocks JOIN chunks`` on the landed fact-level index). Expected
blocks are chunk-invariant; the old pins were stale strings from the superseded 56-chunk
index whose id namespace is reused by the new index for different content. Quotes,
expected answers, categories, and answerability labels are untouched. Determinism: same
inputs produce byte-identical output (sorted keys, stable line order, LF line endings).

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
# D-P5-08 re-pin artifact: {block_id: [[document_id, chunk_id], ...]} for the landed
# fact-level index (2027-01-02, 215 blocks, sha256 b26e6318...6810). Committed; the
# derivation is deterministic given draft + edits + this snapshot.
BLOCK_CHUNK_MAP_PATH = HERE / "block_chunk_map.json"


def load_block_chunk_map(path: Path | str | None = None) -> dict[str, list[list]]:
    """Load and normalize the committed block->chunk artifact."""
    target = Path(path) if path is not None else BLOCK_CHUNK_MAP_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {
        str(key): [[int(doc), str(chunk)] for doc, chunk in pairs]
        for key, pairs in raw.items()
    }


def repin_expected_sources(item: dict, block_chunk_map: dict[str, list[list]]) -> None:
    """Remap every source's chunk_ids to the chunks carrying its expected blocks.

    Fail-closed: a block missing from the artifact, or a mapped pair whose document
    disagrees with the source's document_id, raises instead of guessing. Sources with
    no block_ids (none exist in the frozen gold; kept for contract completeness) pass
    through unchanged. Items with empty expected_sources are a no-op.
    """
    sources = item.get("expected_sources") or []
    if not sources:
        return
    # Copy-on-write: build_final_items shares source dicts/lists with the module-level
    # REVIEWED_EDITS data (item.update(...)), so the repin must never mutate them in
    # place — the edit data stays byte-identical for the static tests.
    new_sources: list[dict] = []
    for src in sources:
        blocks = src.get("block_ids") or []
        if not blocks:
            new_sources.append(src)
            continue
        doc = src["document_id"]
        mapped: set[str] = set()
        for block in blocks:
            key = str(block)
            if key not in block_chunk_map:
                raise ValueError(
                    f"{item.get('id', '?')}: block {block} not in block-chunk map"
                )
            for mapped_doc, chunk_id in block_chunk_map[key]:
                if mapped_doc != doc:
                    raise ValueError(
                        f"{item.get('id', '?')}: document mismatch for block {block}: "
                        f"map says doc {mapped_doc}, source says doc {doc}"
                    )
                mapped.add(chunk_id)
        new_src = dict(src)
        new_src["chunk_ids"] = sorted(mapped)
        new_sources.append(new_src)
    item["expected_sources"] = new_sources

# Label-accuracy review corrections (P5-T01, proof/P5/label_review.md). Keyed by the
# DRAFT id; values are field replacements applied after the ID/tag renumber. Besides the
# 058 relabel, the 2026-12-24 citation-source revision (row-22 corpus audit, D-P5-06)
# adds: twin expansions for parser double-ingested duplicate tables, three new
# equivalent-representation/narrative sources (052 chart, 065/086 narrative), and the
# 002/059 compound-entry splits. 025 intentionally unchanged (table-pinned question;
# the narrative citation in row 22 is a model miss, not a label error).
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
    # --- 2026-12-24 citation-source revision (row-22 corpus audit, D-P5-06) ----------
    # Evidence: storage/gold_audit_out.txt, storage/block_full_dump.txt; every added
    # quote is a verbatim substring of the stored block text (containment-checked).
    "gold-draft-v1-002": {
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [12],
                "chunk_ids": ["table-part-12-0"],
                "quote": "Annual leave & 18 working days",
            },
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [13],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "Unused annual leave may carry forward up to 5 days into the next "
                    "calendar year."
                ),
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "P5-T01 second-pass approval. 2026-12-24 revision (row-22 audit, "
                "D-P5-06): the compound source (blocks 12+13, one narrative quote) "
                "conflated two facts — the 18-working-days table row and the "
                "carry-forward paragraph — so a citation of either fact alone could "
                "never match. Split into one entry per fact; the table row quote is "
                "the stored LaTeX row substring."
            ),
        },
    },
    "gold-draft-v1-010": {
        "expected_sources": [
            {
                "document_id": 3,
                "page_no": 1,
                "block_ids": [64, 65],
                "chunk_ids": ["table-part-64-0", "table-part-65-0"],
                "quote": "Storage capacity & 8 litres",
            },
            {
                "document_id": 3,
                "page_no": 1,
                "block_ids": [63],
                "chunk_ids": ["chunk-0000"],
                "quote": "The storage tank capacity",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Two valid sources carry the answer: the specification table and the "
                "overview paragraph (stored block 63). 2026-12-24 revision (D-P5-06): "
                "block 65 / table-part-65-0 is an exact duplicate of block 64 (parser "
                "double-ingestion of the same spec table); added to the table source so "
                "a citation of either occurrence matches. Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-029": {
        "expected_sources": [
            {
                "document_id": 7,
                "page_no": 1,
                "block_ids": [183, 184],
                "chunk_ids": ["table-part-183-0", "table-part-184-0"],
                "quote": r"Sugarcane & 1,105 & 26.2\% & January to March, or July to August",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Table row quote is a verbatim substring of the stored LaTeX table text "
                "(block 183, chunk table-part-183-0). 2026-12-24 revision (D-P5-06): "
                "block 184 / table-part-184-0 is an exact duplicate (parser "
                "double-ingestion); added to the source. Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-032": {
        "expected_sources": [
            {
                "document_id": 8,
                "page_no": 1,
                "block_ids": [211, 212],
                "chunk_ids": ["table-part-211-0", "table-part-212-0"],
                "quote": "Department head + Finance & At least two comparable quotes",
            },
            {
                "document_id": 8,
                "page_no": 2,
                "block_ids": [230],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "A ■72,000 software renewal requires department-head and Finance "
                    "approval plus two comparable quotes."
                ),
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Approval matrix table and worked example both answer; quote from block "
                "230 contains the stored rupee glyph (U+25A0) exactly as parsed. "
                "2026-12-24 revision (D-P5-06): block 212 / table-part-212-0 is an exact "
                "duplicate of block 211 (parser double-ingestion); added to the table "
                "source. Quotes unchanged."
            ),
        },
    },
    "gold-draft-v1-033": {
        "expected_sources": [
            {
                "document_id": 8,
                "page_no": 1,
                "block_ids": [211, 212],
                "chunk_ids": ["table-part-211-0", "table-part-212-0"],
                "quote": "CEO + Finance Controller & Written business case and legal review",
            },
            {
                "document_id": 8,
                "page_no": 2,
                "block_ids": [230],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "A ■6,20,000 annual services contract requires CEO and Finance "
                    "Controller approval, a written business case, and legal review."
                ),
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Same two sources as gold-draft-v1-032 (different band row and example); "
                "rupee glyph quoted verbatim. 2026-12-24 revision (D-P5-06): block 212 / "
                "table-part-212-0 duplicate added to the table source. Quotes unchanged."
            ),
        },
    },
    "gold-draft-v1-036": {
        "expected_sources": [
            {
                "document_id": 9,
                "page_no": 1,
                "block_ids": [242, 243],
                "chunk_ids": ["table-part-242-0", "table-part-243-0"],
                "quote": r"Below 95.0\% & 50\%",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Table row quote is a verbatim substring of the stored LaTeX table text "
                "(block 242, chunk table-part-242-0). 2026-12-24 revision (D-P5-06): "
                "block 243 / table-part-243-0 is an exact duplicate (parser "
                "double-ingestion); added to the source. Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-052": {
        "expected_sources": [
            {
                "document_id": 13,
                "page_no": 1,
                "block_ids": [354],
                "chunk_ids": ["table-part-354-0"],
                "quote": r"Total Revenue & \$125.0 & \$136.4 & \$142.8 & +14.2\%",
            },
            {
                "document_id": 13,
                "page_no": 1,
                "block_ids": [353],
                "chunk_ids": ["chart-353"],
                "quote": "| Total Revenue | $125.0 | $136.4 | $142.8 | +14.2% |",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Table row quote is a verbatim substring of the stored LaTeX table text "
                "(block 354, chunk table-part-354-0); escaped dollar signs match the "
                "stored text exactly. 2026-12-24 revision (D-P5-06): the corpus also "
                "stores the same income-statement row as a chart-type chunk (block 353, "
                "chart-353, Markdown rendering of the identical Total Revenue row); a "
                "citation of the chart representation carries the asked fact, so it is "
                "added as an equivalent representation."
            ),
        },
    },
    "gold-draft-v1-059": {
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [12],
                "chunk_ids": ["table-part-12-0"],
                "quote": "Annual leave & 18 working days",
            },
            {
                "document_id": 1,
                "page_no": 1,
                "block_ids": [13],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "Unused annual leave may carry forward up to 5 days into the next "
                    "calendar year."
                ),
            },
            {
                "document_id": 2,
                "page_no": 1,
                "block_ids": [37],
                "chunk_ids": ["chunk-0000"],
                "quote": "Up to 10 unused days may be carried forward to the next year.",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Cross-document comparison across two HR handbooks; both sides verified "
                "verbatim. 2026-12-24 revision (D-P5-06): the Northstar side was a "
                "compound entry (blocks 12+13, one quote) conflating the 18-day table "
                "fact with the carry-forward narrative; split into two entries mirroring "
                "gold-draft-v1-002. Northwind entry unchanged."
            ),
        },
    },
    "gold-draft-v1-062": {
        "expected_sources": [
            {
                "document_id": 1,
                "page_no": 2,
                "block_ids": [27, 28],
                "chunk_ids": ["table-part-27-0", "table-part-28-0"],
                "quote": "Expense reimbursement & finance@northstar.example",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Hindi-language question over English source (D-F11 multilingual-query "
                "intent). Table quote is the row substring without the trailing double "
                "backslash. 2026-12-24 revision (D-P5-06): the duplicate contact table "
                "at block 28 / table-part-28-0 (page 2, like block 27) is added to the "
                "source so a citation of either occurrence matches. Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-065": {
        "expected_sources": [
            {
                "document_id": 5,
                "page_no": 1,
                "block_ids": [125],
                "chunk_ids": ["table-part-125-0"],
                "quote": "09:31 & Incident declared SEV-2; customer support notified",
            },
            {
                "document_id": 5,
                "page_no": 1,
                "block_ids": [119],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "Incident INC-2026-071 affected telemetry ingestion for a subset of "
                    "Atlas Sensor Hub customers on 12 October 2026."
                ),
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Marathi-language question over English source. Timeline table row; "
                "resolution row of the same table is used by gold-draft-v1-076. "
                "2026-12-24 revision (D-P5-06): the SEV-2 declaration date (12 October "
                "2026) is also carried by the incident narrative (block 119, "
                "chunk-0000) and the answer summary uses it; the narrative source is "
                "added."
            ),
        },
    },
    "gold-draft-v1-067": {
        "expected_sources": [
            {
                "document_id": 6,
                "page_no": 1,
                "block_ids": [148, 149],
                "chunk_ids": ["table-part-148-0", "table-part-149-0"],
                "quote": r"Profit after tax (PAT) & 812 & 590 & +37.6\%",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Hindi-language question over English source. LaTeX escape \\% preserved "
                "in quote. 2026-12-24 revision (D-P5-06): block 149 / table-part-149-0 "
                "is an exact duplicate of block 148 (parser double-ingestion); added to "
                "the source. Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-068": {
        "expected_sources": [
            {
                "document_id": 6,
                "page_no": 1,
                "block_ids": [152, 153],
                "chunk_ids": ["table-part-152-0", "table-part-153-0"],
                "quote": r"Wind & 1,050 & 31.2\% & 2,870",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "2026-12-24 revision (D-P5-06): block 153 / table-part-153-0 is an exact "
                "duplicate of block 152 (parser double-ingestion); added to the source. "
                "Quote unchanged."
            ),
        },
    },
    "gold-draft-v1-077": {
        "expected_sources": [
            {
                "document_id": 6,
                "page_no": 1,
                "block_ids": [150],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "Revenue growth was driven by higher generation volumes from new "
                    "capacity and improved plant"
                ),
            },
            {
                "document_id": 6,
                "page_no": 1,
                "block_ids": [148, 149],
                "chunk_ids": ["table-part-148-0", "table-part-149-0"],
                "quote": r"Revenue from operations & 4,820 & 3,950 & +22.0\%",
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Hindi-language question. Narrative + financial-table pairing; dividend "
                "detail from the same narrative block (next stored line). "
                "gold-draft-v1-067/086 use other rows of block 148. 2026-12-24 revision "
                "(D-P5-06): block 149 / table-part-149-0 duplicate added to the table "
                "source. Quotes unchanged."
            ),
        },
    },
    "gold-draft-v1-086": {
        "expected_sources": [
            {
                "document_id": 6,
                "page_no": 1,
                "block_ids": [148, 149],
                "chunk_ids": ["table-part-148-0", "table-part-149-0"],
                "quote": r"Revenue from operations & 4,820 & 3,950 & +22.0\%",
            },
            {
                "document_id": 13,
                "page_no": 1,
                "block_ids": [354],
                "chunk_ids": ["table-part-354-0"],
                "quote": r"Total Revenue & \$125.0 & \$136.4 & \$142.8 & +14.2\%",
            },
            {
                "document_id": 13,
                "page_no": 1,
                "block_ids": [351],
                "chunk_ids": ["chunk-0000"],
                "quote": (
                    "**$142.8 million**, representing a **14.2% year-over-year (YoY)** "
                    "increase from $125.0 million in Q3 2025."
                ),
            },
        ],
        "review": {
            "status": "second_pass_approved",
            "notes": (
                "Cross-company revenue comparison from two financial tables; LaTeX "
                "escapes (\\%, \\$) preserved verbatim in quotes. 2026-12-24 revision "
                "(D-P5-06): (1) block 149 / table-part-149-0 duplicate added to the "
                "Helios source; (2) unlike table-pinned gold-draft-v1-052, this question "
                "does not pin a table — the Aetheris narrative (block 351, chunk-0000) "
                "states the asked figure verbatim, so it is added as an equivalent "
                "source."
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


def build_final_items(
    draft_lines: list[str], *, block_chunk_map: dict[str, list[list]] | None = None
) -> list[dict]:
    if block_chunk_map is None:
        block_chunk_map = load_block_chunk_map()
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
    # D-P5-08 re-pin: remap chunk_ids through the committed block->chunk artifact.
    for item in items:
        repin_expected_sources(item, block_chunk_map)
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