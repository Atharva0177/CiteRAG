"""P1-T04 bbox math tests — hand-calculated, independent of implementation.

D-F04: bbox_pdf = bbox_px * scale_to_pdf, scale_to_pdf = (72 / render_dpi) /
downscale per axis. 150 dpi no-downscale -> scale 0.48.
"""

from __future__ import annotations

import pytest

from apps.parse_service.postprocess import (
    block_to_row,
    blocks_to_rows,
    clip_bbox,
    normalize_bbox,
    pdf_to_pixels,
    pixels_to_pdf,
)


def test_pixels_to_pdf_150dpi_hand_calc():
    scale = (72 / 150, 72 / 150)  # 0.48
    assert pixels_to_pdf([100, 200, 300, 400], scale) == pytest.approx([48.0, 96.0, 144.0, 192.0])


def test_downscaled_large_format_hand_calc():
    # 2000x3000 pt page rendered ~4167x6250 px, downscaled to 1365x2048
    sx, sy = 2000 / 1365, 3000 / 2048
    bbox_px = [0, 0, 1365, 2048]
    assert pixels_to_pdf(bbox_px, (sx, sy)) == pytest.approx([0, 0, 2000, 3000])


def test_round_trip_px_pdf_px():
    scale = (2000 / 1365, 3000 / 2048)
    bbox_px = [123.5, 456.25, 1000.0, 1999.5]
    assert pdf_to_pixels(pixels_to_pdf(bbox_px, scale), scale) == pytest.approx(bbox_px)


def test_pdf_to_pixels_rejects_nonpositive_scale():
    with pytest.raises(ValueError):
        pdf_to_pixels([0, 0, 1, 1], (0.0, 0.48))


def test_clip_to_page_boundaries():
    assert clip_bbox([-10, -5, 5000, 9999], 1240, 1754) == [0.0, 0.0, 1240.0, 1754.0]
    assert clip_bbox([0, 0, 1240, 1754], 1240, 1754) == [0.0, 0.0, 1240.0, 1754.0]


def test_degenerate_boxes_raise():
    with pytest.raises(ValueError, match="degenerate"):
        clip_bbox([100, 100, 100, 200], 1240, 1754)  # zero width
    with pytest.raises(ValueError, match="degenerate"):
        clip_bbox([100, 100, 200, 100], 1240, 1754)  # zero height
    with pytest.raises(ValueError, match="degenerate"):
        clip_bbox([1300, 1800, 1400, 1900], 1240, 1754)  # fully outside -> empty after clip


def test_normalize_bbox():
    assert normalize_bbox([620, 877, 1240, 1754], 1240, 1754) == pytest.approx([0.5, 0.5, 1.0, 1.0])
    with pytest.raises(ValueError):
        normalize_bbox([0, 0, 1, 1], 0, 100)


def test_block_to_row_both_coordinate_forms():
    scale = (0.48, 0.48)
    row = block_to_row(
        {"class": "Text", "bbox_pixels": [100, 200, 300, 400], "text": "hello", "html": "<p>hello</p>"},
        order_idx=2,
        render_w=1240,
        render_h=1754,
        scale_to_pdf=scale,
    )
    assert row["order_idx"] == 2
    assert row["class"] == "Text"
    assert row["bbox_px"] == [100.0, 200.0, 300.0, 400.0]
    assert row["bbox_pdf"] == pytest.approx([48.0, 96.0, 144.0, 192.0])
    assert row["bbox_norm"] == pytest.approx([100 / 1240, 200 / 1754, 300 / 1240, 400 / 1754])
    assert row["text"] == "hello" and row["html"] == "<p>hello</p>"


def test_block_to_row_rejects_bad_pixels():
    with pytest.raises(ValueError):
        block_to_row({"class": "X", "bbox_pixels": [1, 2, 3]}, order_idx=0, render_w=10, render_h=10,
                     scale_to_pdf=(1.0, 1.0))


def test_blocks_to_rows_ordering():
    blocks = [
        {"class": "Title", "bbox_pixels": [0, 0, 100, 50], "text": "t"},
        {"class": "Text", "bbox_pixels": [0, 60, 100, 100], "text": "b"},
    ]
    rows = blocks_to_rows(blocks, render_w=1240, render_h=1754, scale_to_pdf=(0.48, 0.48))
    assert [r["order_idx"] for r in rows] == [0, 1]
    assert [r["class"] for r in rows] == ["Title", "Text"]
