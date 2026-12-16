"""Render PDF pages and preserve parser coordinate provenance."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

RENDER_DPI = 150
MAX_RENDER_WIDTH = 1664
MAX_RENDER_HEIGHT = 2048


@dataclass(frozen=True)
class RenderedPage:
    image: Any
    png_bytes: bytes
    metadata: dict[str, Any]


def fit_dimensions(width: int, height: int) -> tuple[tuple[int, int], float]:
    if width <= 0 or height <= 0:
        raise ValueError("Render dimensions must be positive")
    scale = min(1.0, MAX_RENDER_WIDTH / width, MAX_RENDER_HEIGHT / height)
    target = (
        max(1, math.floor(width * scale)),
        max(1, math.floor(height * scale)),
    )
    return target, scale


def build_render_metadata(
    *,
    initial_size: tuple[int, int],
    actual_size: tuple[int, int],
    pdf_size: tuple[float, float],
    nominal_downscale: float,
    dpi: int = RENDER_DPI,
) -> dict[str, Any]:
    initial_width, initial_height = initial_size
    actual_width, actual_height = actual_size
    pdf_width, pdf_height = pdf_size
    return {
        "dpi": dpi,
        "color_mode": "RGB",
        "bounds": [MAX_RENDER_WIDTH, MAX_RENDER_HEIGHT],
        "initial_size": list(initial_size),
        "actual_size": list(actual_size),
        "pdf_size_points": [pdf_width, pdf_height],
        "nominal_downscale": nominal_downscale,
        "actual_downscale": [actual_width / initial_width, actual_height / initial_height],
        "scale_to_pdf": [pdf_width / actual_width, pdf_height / actual_height],
    }


def render_pdf_page(pdf_path: Path, *, page_number: int = 1) -> RenderedPage:
    import pymupdf
    from PIL import Image

    with pymupdf.open(pdf_path) as document:
        if not 1 <= page_number <= len(document):
            raise ValueError(f"page_number {page_number} is outside 1..{len(document)}")
        page = document[page_number - 1]
        pixmap = page.get_pixmap(dpi=RENDER_DPI, colorspace=pymupdf.csRGB, alpha=False)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        initial_size = image.size
        actual_size, nominal_downscale = fit_dimensions(*initial_size)
        if actual_size != initial_size:
            image = image.resize(actual_size, Image.Resampling.LANCZOS)
        metadata = build_render_metadata(
            initial_size=initial_size,
            actual_size=actual_size,
            pdf_size=(float(page.rect.width), float(page.rect.height)),
            nominal_downscale=nominal_downscale,
        )

    stream = BytesIO()
    image.save(stream, format="PNG")
    return RenderedPage(image=image, png_bytes=stream.getvalue(), metadata=metadata)


def add_pdf_bboxes(document: dict[str, Any], render_metadata: dict[str, Any]) -> dict[str, Any]:
    converted = deepcopy(document)
    scale_x, scale_y = render_metadata["scale_to_pdf"]
    for index, block in enumerate(converted.get("blocks", [])):
        pixels = block.get("bbox_pixels")
        if not isinstance(pixels, list | tuple) or len(pixels) != 4:
            raise ValueError(f"Block {index} has no four-value bbox_pixels")
        left, top, right, bottom = pixels
        block["bbox_pdf"] = [left * scale_x, top * scale_y, right * scale_x, bottom * scale_y]
    return converted


def draw_overlay(image: Any, blocks: list[dict[str, Any]]) -> Any:
    from PIL import ImageDraw

    overlay = image.copy()
    draw = ImageDraw.Draw(overlay)
    for index, block in enumerate(blocks):
        pixels = block.get("bbox_pixels")
        if not isinstance(pixels, list | tuple) or len(pixels) != 4:
            raise ValueError(f"Block {index} has no four-value bbox_pixels")
        left, top, right, bottom = pixels
        draw.rectangle(pixels, outline="red", width=2)
        draw.text(
            (left + 2, top + 2),
            f"{index}:{block.get('class', 'Unknown')}",
            fill="red",
            stroke_width=1,
            stroke_fill="white",
        )
    return overlay
