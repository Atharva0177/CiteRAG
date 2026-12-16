"""Regenerate overlay PNGs from persisted parse JSON without re-running the parser.

P1-T07: Draws stored bbox boxes and class labels on rendered pages from
persisted block JSON. Used to verify overlay reproducibility and support
manual review of parsed regions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from apps.parse_service.render import draw_overlay, render_pdf_page


def load_parse_document(path: Path) -> dict[str, Any]:
    """Load and validate a parse JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") != "passed":
        raise ValueError(f"Parse status is {data.get('status')!r}, expected 'passed'")
    return data


def resolve_source_pdf(parse_data: dict[str, Any], override: Path | None) -> Path:
    """Resolve the source PDF path from parse JSON or override."""
    if override:
        return override
    source = parse_data["source"]
    return Path(source["path"])


def verify_source_hash(pdf_path: Path, expected_hash: str | None) -> None:
    """Verify source PDF SHA-256 matches expected."""
    if not expected_hash:
        return
    actual = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    if actual != expected_hash:
        raise ValueError(f"Source hash mismatch: expected {expected_hash}, got {actual}")


def verify_render_match(rendered_size: tuple[int, int], expected_size: list[int]) -> None:
    """Verify re-rendered image size matches stored render metadata."""
    if list(rendered_size) != expected_size:
        raise ValueError(f"Render size mismatch: got {rendered_size}, expected {tuple(expected_size)}")


def regenerate_overlay(
    parse_path: Path,
    output_path: Path,
    *,
    source_pdf: Path | None = None,
    verify_hash: bool = True,
) -> dict[str, Any]:
    """Regenerate an overlay PNG from a persisted parse JSON.

    Returns a summary dict with block counts and observed classes.
    """
    parse_data = load_parse_document(parse_path)
    pdf_path = resolve_source_pdf(parse_data, source_pdf)

    if not pdf_path.exists():
        raise FileNotFoundError(f"Source PDF not found: {pdf_path}")

    if verify_hash:
        verify_source_hash(pdf_path, parse_data["source"].get("sha256"))

    page_number = parse_data["source"]["page_number"]
    rendered = render_pdf_page(pdf_path, page_number=page_number)

    # Verify render dimensions match stored metadata
    render_meta = parse_data["render"]
    verify_render_match(rendered.image.size, render_meta["actual_size"])

    blocks = parse_data["postprocessed"]["blocks"]
    overlay = draw_overlay(rendered.image, blocks)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    overlay.save(output_path, format="PNG")

    # Extract observed classes for inventory
    classes = sorted(set(b.get("class", "Unknown") for b in blocks))

    return {
        "parse_json": str(parse_path),
        "output_png": str(output_path),
        "source_pdf": str(pdf_path),
        "page_number": page_number,
        "block_count": len(blocks),
        "classes_observed": classes,
        "render_size": list(rendered.image.size),
        "render_sha256": hashlib.sha256(rendered.png_bytes).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parse_json", type=Path, help="Path to parse JSON file")
    parser.add_argument("output_png", type=Path, help="Output overlay PNG path")
    parser.add_argument("--source-pdf", type=Path, default=None, help="Override source PDF path")
    parser.add_argument("--no-verify-hash", action="store_true", help="Skip source hash verification")
    args = parser.parse_args(argv)

    result = regenerate_overlay(
        args.parse_json,
        args.output_png,
        source_pdf=args.source_pdf,
        verify_hash=not args.no_verify_hash,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())