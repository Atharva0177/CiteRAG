from io import BytesIO

import pymupdf
import pytest
from PIL import Image

from apps.parse_service import render


def make_pdf(path, *, width=612, height=792):
    document = pymupdf.open()
    page = document.new_page(width=width, height=height)
    page.insert_text((72, 72), "CiteRAG synthetic parser fixture")
    document.save(path)
    document.close()


def test_render_pdf_page_uses_rgb_150_dpi_and_actual_dimensions(tmp_path):
    source = tmp_path / "letter.pdf"
    make_pdf(source)

    rendered = render.render_pdf_page(source, page_number=1)

    assert rendered.image.mode == "RGB"
    assert rendered.metadata["dpi"] == 150
    assert rendered.metadata["initial_size"] == [1275, 1650]
    assert rendered.metadata["actual_size"] == [1275, 1650]
    assert rendered.metadata["nominal_downscale"] == 1.0
    assert rendered.metadata["scale_to_pdf"] == [0.48, 0.48]
    assert rendered.image.size == (1275, 1650)
    with Image.open(BytesIO(rendered.png_bytes)) as decoded:
        assert decoded.mode == "RGB"
        assert decoded.size == rendered.image.size


def test_oversized_render_downscales_to_both_bounds(tmp_path):
    source = tmp_path / "large.pdf"
    make_pdf(source, width=1000, height=1500)

    rendered = render.render_pdf_page(source, page_number=1)

    initial_width, initial_height = rendered.metadata["initial_size"]
    actual_width, actual_height = rendered.metadata["actual_size"]
    assert (initial_width, initial_height) != (actual_width, actual_height)
    assert actual_width <= render.MAX_RENDER_WIDTH
    assert actual_height <= render.MAX_RENDER_HEIGHT
    assert actual_width / actual_height == pytest.approx(initial_width / initial_height, abs=0.001)
    assert rendered.metadata["scale_to_pdf"] == [1000 / actual_width, 1500 / actual_height]
    assert rendered.image.size == (actual_width, actual_height)


def test_fit_dimensions_never_upscales_and_floors_bounded_target():
    assert render.fit_dimensions(1275, 1650) == ((1275, 1650), 1.0)

    dimensions, scale = render.fit_dimensions(2000, 3000)

    assert dimensions == (1365, 2048)
    assert scale == pytest.approx(2048 / 3000)


def test_pdf_bboxes_use_actual_axis_scales_without_mutating_document():
    document = {
        "blocks": [
            {
                "class": "Table",
                "bbox": [0.1, 0.2, 0.3, 0.4],
                "bbox_pixels": [10, 20, 110, 220],
                "text": "literal source text",
            }
        ]
    }

    converted = render.add_pdf_bboxes(document, {"scale_to_pdf": [0.5, 0.25]})

    assert converted["blocks"][0]["bbox_pdf"] == [5.0, 5.0, 55.0, 55.0]
    assert converted["blocks"][0]["bbox"] == document["blocks"][0]["bbox"]
    assert converted["blocks"][0]["text"] == "literal source text"
    assert "bbox_pdf" not in document["blocks"][0]


def test_overlay_uses_source_dimensions_and_does_not_mutate_source():
    image = Image.new("RGB", (200, 100), "white")
    blocks = [{"class": "Table", "bbox_pixels": [10, 10, 50, 40]}]

    overlay = render.draw_overlay(image, blocks)

    assert overlay.size == image.size
    assert overlay.mode == "RGB"
    assert image.getpixel((10, 10)) == (255, 255, 255)
    assert overlay.getpixel((10, 10)) == (255, 0, 0)


def test_invalid_page_number_is_explicit(tmp_path):
    source = tmp_path / "letter.pdf"
    make_pdf(source)

    with pytest.raises(ValueError, match="page_number"):
        render.render_pdf_page(source, page_number=2)
