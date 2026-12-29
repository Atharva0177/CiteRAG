"""Schema + provenance validator for the draft retrieval gold set (P3-T06).

Enforces ``schema.json`` (the canonical contract) without adding a runtime
dependency — the frozen toolchain has no jsonschema, so the checks below mirror
it field-by-field. Provenance validation resolves every labeled source against
stored rows in PostgreSQL (documents/pages/blocks/chunks) and verifies each
``quote`` appears verbatim in the stored block text. Nothing here is optional:
an item whose labels do not resolve fails the run.

Usage:
    python packages/eval/gold/validate_draft.py \
        [--dsn postgresql://.../citerag_gold] [--dataset packages/eval/gold/draft_v1.jsonl] \
        [--dataset-tag draft_v1|final_v1]

Exit 0 = all items valid; exit 1 = at least one failure (every failure printed).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_DSN = "postgresql://postgres@127.0.0.1:55440/citerag_gold"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.json"
DATASET_PATH = Path(__file__).resolve().parent / "draft_v1.jsonl"

ID_PATTERN = re.compile(r"^gold-draft-v1-[0-9]{3}$")
DATASET_TAGS = {"draft_v1", "final_v1"}
LANGUAGES = {"en", "hi", "mr"}
CATEGORIES = {"factoid", "table", "multi_passage", "cross_document", "unanswerable"}
ANSWERABILITY = {"answerable", "partially_answerable", "unanswerable"}
REVIEW_STATUS = {"first_pass", "second_pass_approved"}
DATASET_TAG = "draft_v1"


def _check_item_shape(
    item: object,
    where: str,
    errors: list[str],
    *,
    dataset_tag: str = DATASET_TAG,
    id_re: re.Pattern[str] = ID_PATTERN,
) -> None:
    """Field/type/enum checks mirroring schema.json; appends to errors.

    ``dataset_tag``/``id_re`` parameterize the version-specific constants so the
    same checks validate ``final_v1`` (P5-T01) without duplicating the logic.
    """
    if not isinstance(item, dict):
        errors.append(f"{where}: not a JSON object")
        return
    required = {"id", "dataset", "question", "language", "category", "collection",
                "document_scope", "expected_answer", "expected_sources",
                "answerability", "review"}
    for key in sorted(required - set(item)):
        errors.append(f"{where}: missing required field '{key}'")
    for key in sorted(set(item) - required):
        errors.append(f"{where}: unknown field '{key}'")
    if errors:
        return  # shape broken enough that field checks would pile on noise

    item_id = item["id"]
    if not isinstance(item_id, str) or not id_re.match(item_id):
        errors.append(f"{where}: id {item_id!r} does not match gold-<version>-NNN")
    if item["dataset"] != dataset_tag:
        errors.append(f"{where}: dataset {item['dataset']!r} != {dataset_tag!r}")
    if not isinstance(item["question"], str) or len(item["question"]) < 5:
        errors.append(f"{where}: question must be a string of >= 5 chars")
    if item["language"] not in LANGUAGES:
        errors.append(f"{where}: language {item['language']!r} not in {sorted(LANGUAGES)}")
    category = item["category"]
    if category not in CATEGORIES:
        errors.append(f"{where}: category {category!r} not in {sorted(CATEGORIES)}")
    if not isinstance(item["collection"], str) or not item["collection"]:
        errors.append(f"{where}: collection must be a non-empty string")
    scope = item["document_scope"]
    if not isinstance(scope, list) or any(not isinstance(d, int) or d < 1 for d in scope):
        errors.append(f"{where}: document_scope must be a list of int >= 1")
    if category == "cross_document" and isinstance(scope, list) and len(scope) < 2:
        errors.append(f"{where}: cross_document item needs >= 2 scoped documents")

    answer = item["expected_answer"]
    sources = item["expected_sources"]
    if category == "unanswerable":
        if answer is not None:
            errors.append(f"{where}: unanswerable item must have null expected_answer")
        if not isinstance(sources, list) or len(sources) != 0:
            errors.append(f"{where}: unanswerable item must have empty expected_sources")
    else:
        if not isinstance(answer, str) or not answer:
            errors.append(f"{where}: answerable item needs a non-empty expected_answer string")
        if not isinstance(sources, list) or len(sources) < 1:
            errors.append(f"{where}: answerable item needs >= 1 expected source")
    if not isinstance(sources, list):
        errors.append(f"{where}: expected_sources must be a list")
        return
    for i, src in enumerate(sources):
        sw = f"{where} expected_sources[{i}]"
        if not isinstance(src, dict):
            errors.append(f"{sw}: not an object")
            continue
        for key in ("document_id", "page_no", "block_ids", "chunk_ids", "quote"):
            if key not in src:
                errors.append(f"{sw}: missing '{key}'")
        if not isinstance(src.get("document_id"), int) or src.get("document_id", 0) < 1:
            errors.append(f"{sw}: document_id must be int >= 1")
        if not isinstance(src.get("page_no"), int) or src.get("page_no", 0) < 1:
            errors.append(f"{sw}: page_no must be int >= 1")
        block_ids = src.get("block_ids")
        if (not isinstance(block_ids, list) or not block_ids
                or any(not isinstance(b, int) or b < 1 for b in block_ids)):
            errors.append(f"{sw}: block_ids must be a non-empty list of int >= 1")
        chunk_ids = src.get("chunk_ids")
        if chunk_ids is not None and (not isinstance(chunk_ids, list)
                                      or any(not isinstance(c, str) for c in chunk_ids)):
            errors.append(f"{sw}: chunk_ids must be null or a list of strings")
        quote = src.get("quote")
        if not isinstance(quote, str) or len(quote) < 5:
            errors.append(f"{sw}: quote must be a string of >= 5 chars")

    ann = item["answerability"]
    if not isinstance(ann, dict) or set(ann) != {"page", "chunk"}:
        errors.append(f"{where}: answerability must have exactly page and chunk")
    elif ann["page"] not in ANSWERABILITY or ann["chunk"] not in ANSWERABILITY:
        errors.append(f"{where}: answerability labels must be in {sorted(ANSWERABILITY)}")

    review = item["review"]
    if not isinstance(review, dict) or set(review) != {"status", "notes"}:
        errors.append(f"{where}: review must have exactly status and notes")
    elif review["status"] not in REVIEW_STATUS:
        errors.append(f"{where}: review status must be in {sorted(REVIEW_STATUS)}")
    elif not isinstance(review["notes"], str):
        errors.append(f"{where}: review notes must be a string")


def _check_provenance(items: list[dict], collection_name: str, dsn: str,
                      errors: list[str]) -> dict[str, int]:
    """Resolve every labeled source against stored rows; verify quotes verbatim."""
    import psycopg

    stats = {"documents": 0, "pages": 0, "blocks": 0, "chunks": 0}
    with psycopg.connect(dsn) as conn:
        cur = conn.cursor()
        cur.execute("select id from collections where name = %s", (collection_name,))
        row = cur.fetchone()
        if row is None:
            errors.append(f"provenance: collection {collection_name!r} not found")
            return stats
        collection_id = row[0]

        cur.execute("select id, filename from documents where collection_id = %s", (collection_id,))
        docs = {doc_id: filename for doc_id, filename in cur.fetchall()}
        stats["documents"] = len(docs)

        for item in items:
            where = item.get("id", "<bad id>")
            for doc_id in item.get("document_scope", []):
                if doc_id not in docs:
                    errors.append(f"{where}: document_scope id {doc_id} not in collection")
            for src in item.get("expected_sources", []):
                if not isinstance(src, dict):
                    continue
                doc_id = src.get("document_id")
                page_no = src.get("page_no")
                if doc_id not in docs:
                    errors.append(f"{where}: source document_id {doc_id} not in collection")
                    continue
                cur.execute(
                    "select id from pages where document_id = %s and page_no = %s",
                    (doc_id, page_no),
                )
                page_row = cur.fetchone()
                if page_row is None:
                    errors.append(f"{where}: page {page_no} does not exist in document {doc_id}")
                    continue
                page_id = page_row[0]
                block_ids = src.get("block_ids") or []
                texts = []
                for block_id in block_ids:
                    cur.execute(
                        "select text from blocks where id = %s and page_id = %s",
                        (block_id, page_id),
                    )
                    block_row = cur.fetchone()
                    if block_row is None:
                        errors.append(
                            f"{where}: block {block_id} does not exist on page {page_no} "
                            f"of document {doc_id}"
                        )
                    else:
                        texts.append(block_row[0])
                quote = src.get("quote")
                if texts and isinstance(quote, str) and quote not in "\n\n".join(texts):
                    errors.append(f"{where}: quote not found verbatim in stored block text")
                chunk_ids = src.get("chunk_ids")
                if chunk_ids:
                    cur.execute(
                        "select chunk_id from chunks where document_id = %s", (doc_id,)
                    )
                    chunk_rows = {r[0] for r in cur.fetchall()}
                    stats["chunks"] = len(chunk_rows)
                    for chunk_id in chunk_ids:
                        if chunk_id not in chunk_rows:
                            errors.append(
                                f"{where}: chunk_id {chunk_id!r} not stored for document {doc_id}"
                            )
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=DEFAULT_DSN)
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument(
        "--dataset-tag",
        choices=sorted(DATASET_TAGS),
        default=DATASET_TAG,
        help="version tag the items must carry (default: draft_v1)",
    )
    args = parser.parse_args(argv)
    id_re = re.compile(rf"^gold-{args.dataset_tag.replace('_', '-')}-[0-9]{{3}}$")

    errors: list[str] = []
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    if not schema.get("properties"):
        errors.append("schema.json is not the expected contract file")

    items: list[dict] = []
    lines = args.dataset.read_text(encoding="utf-8").splitlines()
    for n, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {n}: invalid JSON: {exc}")
            continue
        _check_item_shape(
            item,
            f"line {n} ({item.get('id', '?') if isinstance(item, dict) else '?'})",
            errors,
            dataset_tag=args.dataset_tag,
            id_re=id_re,
        )
        items.append(item)

    seen_ids: set[str] = set()
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            if item["id"] in seen_ids:
                errors.append(f"duplicate item id {item['id']}")
            seen_ids.add(item["id"])

    collections = {item.get("collection") for item in items if isinstance(item, dict)}
    stats: dict[str, int] = {}
    if not errors or any(isinstance(i, dict) and i.get("collection") for i in items):
        for name in sorted(c for c in collections if isinstance(c, str) and c):
            stats.update(_check_provenance(
                [i for i in items if isinstance(i, dict) and i.get("collection") == name],
                name, args.dsn, errors,
            ))

    if errors:
        print(f"FAIL: {len(errors)} error(s) across {len(items)} item(s):")
        for err in errors:
            print(" -", err)
        return 1
    print(f"OK: {len(items)} item(s) valid; provenance resolved "
          f"({stats.get('documents', 0)} documents in scope)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())