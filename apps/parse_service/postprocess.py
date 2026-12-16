"""P1-T04 postprocessing helpers: lossless raw retention + dual coordinate forms.

`postprocess_document` from nemotron-parse is invoked lazily by the parser
client; this module owns the pure coordinate math and block-row shaping so it
is testable offline. D-F04: bbox_pdf = bbox_px * scale_to_pdf, where
scale_to_pdf = (72 / render_dpi) / downscale, per axis.
"""

from __future__ import annotations

from typing import Any

BBox = list[float]


def pixels_to_pdf(bbox_px: BBox, scale_to_pdf: tuple[float, float]) -> BBox:
    sx, sy = scale_to_pdf
    left, top, right, bottom = bbox_px
    return [left * sx, top * sy, right * sx, bottom * sy]


def pdf_to_pixels(bbox_pdf: BBox, scale_to_pdf: tuple[float, float]) -> BBox:
    sx, sy = scale_to_pdf
    if sx <= 0 or sy <= 0:
        raise ValueError("scale_to_pdf must be positive")
    left, top, right, bottom = bbox_pdf
    return [left / sx, top / sy, right / sx, bottom / sy]


def clip_bbox(bbox: BBox, width: int, height: int) -> BBox:
    """Clamp a pixel box to the page; degenerate (empty) boxes raise."""

    left, top, right, bottom = bbox
    left = min(max(left, 0.0), float(width))
    right = min(max(right, 0.0), float(width))
    top = min(max(top, 0.0), float(height))
    bottom = min(max(bottom, 0.0), float(height))
    if right <= left or bottom <= top:
        raise ValueError(f"degenerate bbox after clipping: {bbox} on {width}x{height} page")
    return [left, top, right, bottom]


def normalize_bbox(bbox_px: BBox, width: int, height: int) -> BBox:
    if width <= 0 or height <= 0:
        raise ValueError("page size must be positive")
    left, top, right, bottom = bbox_px
    return [left / width, top / height, right / width, bottom / height]


def block_to_row(block: dict[str, Any], *, order_idx: int, render_w: int, render_h: int,
                 scale_to_pdf: tuple[float, float]) -> dict[str, Any]:
    """Shape one postprocessed block into a blocks-table row (both coord forms)."""

    pixels = block.get("bbox_pixels")
    if not isinstance(pixels, list | tuple) or len(pixels) != 4:
        raise ValueError(f"block {order_idx} has no four-value bbox_pixels")
    clipped = clip_bbox([float(v) for v in pixels], render_w, render_h)
    return {
        "order_idx": order_idx,
        "class": str(block.get("class", "Unknown")),
        "bbox_norm": normalize_bbox(clipped, render_w, render_h),
        "bbox_px": clipped,
        "bbox_pdf": pixels_to_pdf(clipped, scale_to_pdf),
        "text": str(block.get("text", "")),
        "html": block.get("html"),
    }


def blocks_to_rows(blocks: list[dict[str, Any]], *, render_w: int, render_h: int,
                   scale_to_pdf: tuple[float, float]) -> list[dict[str, Any]]:
    return [
        block_to_row(block, order_idx=i, render_w=render_w, render_h=render_h, scale_to_pdf=scale_to_pdf)
        for i, block in enumerate(blocks)
    ]


def raw_stages_payload(document: dict[str, Any]) -> str:
    """Lossless JSON of every raw stage (control tokens preserved verbatim)."""

    import json

    stages = document.get("stages", {})
    return json.dumps(stages, ensure_ascii=False, sort_keys=True)
