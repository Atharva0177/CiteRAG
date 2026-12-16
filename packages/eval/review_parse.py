"""Review parse output against fixture expectations and record manual review results.

P1-T07: Compares extracted text and bboxes to source manifest, records
per-page pass/fail, and supports the observed class inventory.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load_manifest(path: Path) -> dict[str, Any]:
    """Load fixture manifest with expected text and regions."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_parse_json(path: Path) -> dict[str, Any]:
    """Load a parse JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def extract_text_from_blocks(blocks: list[dict[str, Any]]) -> list[str]:
    """Extract text content from blocks, in order."""
    return [b.get("text", "").strip() for b in blocks if b.get("text", "").strip()]


def check_text_match(expected: list[str], extracted: list[str]) -> dict[str, Any]:
    """Compare expected text to extracted text.

    Returns match status, missing items, and extra items.
    """
    # Normalize for comparison: strip markdown formatting, collapse whitespace
    def normalize(text: str) -> str:
        # Remove markdown bold/italic markers
        text = text.replace("**", "").replace("*", "").replace("_", "")
        # Collapse whitespace
        return " ".join(text.split()).lower()

    expected_norm = [normalize(t) for t in expected]
    extracted_norm = [normalize(t) for t in extracted]

    missing = []
    for exp in expected_norm:
        if not any(exp in ext or ext in exp for ext in extracted_norm):
            missing.append(exp)

    extra = []
    for ext in extracted_norm:
        if not any(exp in ext or ext in exp for exp in expected_norm):
            extra.append(ext)

    return {
        "match": not missing and not extra,
        "missing": missing,
        "extra": extra,
        "expected_count": len(expected),
        "extracted_count": len(extracted),
    }


def check_bbox_validity(blocks: list[dict[str, Any]], render_size: list[int]) -> dict[str, Any]:
    """Check that all bboxes are within render bounds and non-degenerate."""
    width, height = render_size
    issues = []
    for i, block in enumerate(blocks):
        bbox = block.get("bbox_pixels")
        if not bbox or len(bbox) != 4:
            issues.append(f"Block {i}: missing or invalid bbox_pixels")
            continue
        left, top, right, bottom = bbox
        if right <= left or bottom <= top:
            issues.append(f"Block {i}: degenerate bbox {bbox}")
        if left < 0 or top < 0 or right > width or bottom > height:
            issues.append(f"Block {i}: bbox {bbox} outside render bounds {render_size}")
    return {
        "valid": not issues,
        "issues": issues,
        "block_count": len(blocks),
    }


def extract_classes(blocks: list[dict[str, Any]]) -> dict[str, int]:
    """Count blocks per observed class."""
    counts: dict[str, int] = {}
    for block in blocks:
        cls = block.get("class", "Unknown")
        counts[cls] = counts.get(cls, 0) + 1
    return counts


def review_sample(
    parse_path: Path,
    manifest_sample: dict[str, Any],
) -> dict[str, Any]:
    """Review a single parse JSON against its manifest entry."""
    parse_data = load_parse_json(parse_path)
    blocks = parse_data.get("postprocessed", {}).get("blocks", [])
    render_size = parse_data.get("render", {}).get("actual_size", [0, 0])

    # Extract text from blocks
    extracted_texts = extract_text_from_blocks(blocks)

    # Get expected text from manifest sample or parse JSON's sample section
    expected_texts = manifest_sample.get("expected_text", [])
    if not expected_texts:
        # Fall back to parse JSON's embedded sample
        expected_texts = parse_data.get("sample", {}).get("expected_text", [])

    text_result = check_text_match(expected_texts, extracted_texts)
    bbox_result = check_bbox_validity(blocks, render_size)
    classes = extract_classes(blocks)

    return {
        "sample_id": manifest_sample.get("id", parse_path.stem),
        "parse_status": parse_data.get("status"),
        "text_match": text_result,
        "bbox_valid": bbox_result,
        "classes_observed": classes,
        "block_count": len(blocks),
        "pass": text_result["match"] and bbox_result["valid"],
    }


def review_directory(
    parse_dir: Path,
    manifest_path: Path,
) -> list[dict[str, Any]]:
    """Review all parse JSONs in a directory against a manifest."""
    manifest = load_manifest(manifest_path)
    samples = {s["id"]: s for s in manifest["samples"]}

    results = []
    for parse_path in sorted(parse_dir.glob("parse_*.json")):
        sample_id = parse_path.stem.replace("parse_", "")
        if sample_id not in samples:
            continue
        result = review_sample(parse_path, samples[sample_id])
        results.append(result)

    return results


def aggregate_class_inventory(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate observed classes across all reviewed samples.

    Returns a dict mapping class name to observation details.
    """
    inventory: dict[str, dict[str, Any]] = {}
    for result in results:
        for cls, count in result.get("classes_observed", {}).items():
            if cls not in inventory:
                inventory[cls] = {
                    "observed": True,
                    "total_blocks": 0,
                    "samples": [],
                }
            inventory[cls]["total_blocks"] += count
            inventory[cls]["samples"].append(result["sample_id"])
    return inventory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--parse-dir",
        type=Path,
        default=Path("proof/P0"),
        help="Directory containing parse_*.json files",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("tests/fixtures/parse/manifest.json"),
        help="Path to manifest.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output review report JSON path",
    )
    args = parser.parse_args(argv)

    results = review_directory(args.parse_dir, args.manifest)
    class_inventory = aggregate_class_inventory(results)

    report = {
        "total": len(results),
        "passed": sum(1 for r in results if r["pass"]),
        "failed": sum(1 for r in results if not r["pass"]),
        "class_inventory": class_inventory,
        "results": results,
    }

    output = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
        print(f"Review report written to {args.output}")
    else:
        print(output)

    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())