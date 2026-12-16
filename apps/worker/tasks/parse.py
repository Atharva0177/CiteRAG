"""P1-T04 worker parse task: exact contract call, lossless raw, block persistence.

The parser is injected (local vLLM DocumentParser in production, a fake in
tests) — pytest never touches the live path. Raw stage output including
control tokens is persisted unmodified in `pages.raw_output`; blocks carry
class, normalized bbox, bbox_px, bbox_pdf, text, html, order. Failures raise
ParseError naming the page; marking failed after retries is P1-T05's job
(page-level isolation per D-F04).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from apps.parse_service.client import validate_document
from apps.parse_service.postprocess import blocks_to_rows, raw_stages_payload
from apps.parse_service.render import add_pdf_bboxes  # noqa: F401  (re-exported for P1-T05+)


class ParseError(RuntimeError):
    """Parse failed; message always identifies the page."""


def parse_page(*, repo, page_id: int, image_path: Path, parser: Any) -> dict[str, Any]:
    """Parse one rendered page and persist raw output + block rows."""

    from PIL import Image

    page = repo.get_page(page_id=page_id)
    if page is None:
        raise ParseError(f"page {page_id}: not found")
    if page.artifact_path is None:
        raise ParseError(f"page {page_id}: no rendered artifact")
    render_w, render_h = page.render_w, page.render_h
    scale = page.scale_to_pdf
    if isinstance(scale, str):  # tolerate raw DB text form "{x,y}"
        scale = float(scale.strip("{}").split(",")[0])
    scale_to_pdf = (float(scale), float(scale))

    try:
        with Image.open(image_path) as img:
            image = img.convert("RGB")
        if image.size != (render_w, render_h):
            raise ParseError(
                f"page {page_id}: artifact size {image.size} != persisted {(render_w, render_h)}"
            )
        started = time.perf_counter()
        document = parser.parse_double(image)
        parse_ms = int((time.perf_counter() - started) * 1000)
        validate_document(document, image_size=image.size)
    except ParseError:
        raise
    except Exception as exc:
        # failure marking is the retry layer's job (P1-T05): outages must not
        # mark the page failed, so parse_page only raises
        raise ParseError(f"page {page_id}: {exc}") from exc

    raw = raw_stages_payload(document)
    rows = blocks_to_rows(
        document.get("blocks", []),
        render_w=render_w,
        render_h=render_h,
        scale_to_pdf=scale_to_pdf,
    )
    repo.set_page_parse_result(page_id=page_id, status="done", raw_output=raw, parse_ms=parse_ms)
    for row in rows:
        repo.add_block(page_id=page_id, class_=row["class"], **{k: v for k, v in row.items() if k != "class"})
    return {"page_id": page_id, "blocks": len(rows), "parse_ms": parse_ms, "status": "done"}
