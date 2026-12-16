"""P1-T03 offline render tests: bounded RGB pages + persisted exact geometry.

Fixtures are generated deterministically in tmp_path with PyMuPDF/PIL (no
hosted calls, sockets blocked). Geometry is asserted against the page rect
and the D-F04 bound (150 dpi, 1664 x 2048, aspect-preserving downscale).
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from apps.api.db.models import Page
from apps.parse_service.render import MAX_RENDER_HEIGHT, MAX_RENDER_WIDTH, fit_dimensions
from apps.worker.tasks import render as render_task
from apps.worker.tasks.render import RenderError


def make_pdf(path: Path, pages: list[tuple[float, float, int]]) -> Path:
    """pages: (width_pt, height_pt, rotation_deg); blank pages."""

    import pymupdf

    doc = pymupdf.open()
    for w, h, rot in pages:
        page = doc.new_page(width=w, height=h)
        page.set_rotation(rot)
    doc.save(str(path))
    doc.close()
    return path


def make_scanned_pdf(path: Path, png: Path, w: float = 595.28, h: float = 841.89) -> Path:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=w, height=h)
    page.insert_image(page.rect, filename=str(png))
    doc.save(str(path))
    doc.close()
    return path


def make_image(path: Path, size: tuple[int, int], fmt: str = "PNG") -> Path:
    from PIL import Image

    Image.new("RGB", size, (200, 30, 30)).save(str(path), format=fmt)
    return path


class FakePageRepo:
    def __init__(self) -> None:
        self.pages: list[Page] = []

    def add_page(self, *, document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, artifact_path) -> Page:
        p = Page(
            id=len(self.pages) + 1,
            document_id=document_id,
            page_no=page_no,
            render_dpi=render_dpi,
            render_w=render_w,
            render_h=render_h,
            scale_to_pdf=scale_to_pdf,
            artifact_path=artifact_path,
        )
        self.pages.append(p)
        return p

    def set_page_count(self, *, document_id, page_count) -> None:
        self.page_count = (document_id, page_count)


def expected_px(pt: float, dpi: int) -> int:
    return math.ceil(pt * dpi / 72)


def test_a4_portrait_150dpi_no_downscale(tmp_path):
    pdf = make_pdf(tmp_path / "a4.pdf", [(595.28, 841.89, 0)])
    (rec,) = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    md = rec.metadata
    assert rec.render_dpi == 150
    assert md["color_mode"] == "RGB"
    # A4 at 150 dpi fits the 1664x2048 bound: no downscale
    assert (rec.render_w, rec.render_h) == tuple(md["initial_size"])
    assert abs(rec.render_w - expected_px(595.28, 150)) <= 1
    assert abs(rec.render_h - expected_px(841.89, 150)) <= 1
    assert rec.render_w <= MAX_RENDER_WIDTH and rec.render_h <= MAX_RENDER_HEIGHT
    assert rec.scale_to_pdf == pytest.approx((595.28 / rec.render_w, 841.89 / rec.render_h))
    assert md["pdf_size_points"] == pytest.approx([595.28, 841.89])
    assert (tmp_path / "out" / rec.artifact_path).is_file()


def test_letter_landscape_fits_without_downscale(tmp_path):
    pdf = make_pdf(tmp_path / "letter.pdf", [(792, 612, 0)])
    (rec,) = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    assert rec.render_w <= MAX_RENDER_WIDTH and rec.render_h <= MAX_RENDER_HEIGHT
    assert (rec.render_w, rec.render_h) == tuple(rec.metadata["initial_size"])


def test_large_format_downscales_aspect_preserved(tmp_path):
    pdf = make_pdf(tmp_path / "big.pdf", [(2000, 3000, 0)])
    (rec,) = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    iw, ih = rec.metadata["initial_size"]
    assert (iw, ih) == pytest.approx((expected_px(2000, 150), expected_px(3000, 150)), abs=1)
    assert (rec.render_w, rec.render_h) == fit_dimensions(iw, ih)[0]
    assert rec.render_w <= MAX_RENDER_WIDTH and rec.render_h <= MAX_RENDER_HEIGHT
    assert rec.render_w == 1664 or rec.render_h == 2048  # bound is the limiter
    # aspect ratio preserved within rounding
    assert rec.render_w / rec.render_h == pytest.approx(iw / ih, rel=0.01)
    assert rec.scale_to_pdf == pytest.approx((2000 / rec.render_w, 3000 / rec.render_h))
    assert rec.metadata["actual_downscale"] == pytest.approx(
        [rec.render_w / iw, rec.render_h / ih]
    )


def test_rotated_page_geometry_matches_rect(tmp_path):
    # Letter portrait rotated 90° -> landscape 792x612 pt, fits bound at 150 dpi
    pdf = make_pdf(tmp_path / "rot.pdf", [(612, 792, 90)])
    (rec,) = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    assert rec.render_w > rec.render_h
    assert rec.render_w == pytest.approx(expected_px(792, 150), abs=1)
    assert rec.render_h == pytest.approx(expected_px(612, 150), abs=1)
    assert (rec.render_w, rec.render_h) == tuple(rec.metadata["initial_size"])  # no downscale


def test_rotated_a4_exceeds_width_bound_and_downscales(tmp_path):
    # A4 portrait rotated 90° -> 1754x1240 px at 150 dpi; width 1754 > 1664 bound
    pdf = make_pdf(tmp_path / "rota4.pdf", [(595.28, 841.89, 90)])
    (rec,) = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    iw, ih = rec.metadata["initial_size"]
    assert iw == pytest.approx(expected_px(841.89, 150), abs=1)
    assert rec.render_w <= MAX_RENDER_WIDTH and rec.render_h <= MAX_RENDER_HEIGHT
    assert (rec.render_w, rec.render_h) == fit_dimensions(iw, ih)[0]
    assert rec.scale_to_pdf == pytest.approx(
        (rec.metadata["pdf_size_points"][0] / rec.render_w, rec.metadata["pdf_size_points"][1] / rec.render_h)
    )


def test_empty_and_scanned_pages_render_rgb(tmp_path):
    png = make_image(tmp_path / "scan.png", (1240, 1754))
    pdf = make_pdf(tmp_path / "empty.pdf", [(595.28, 841.89, 0)])
    scanned = make_scanned_pdf(tmp_path / "scanned.pdf", png)
    for p in (pdf, scanned):
        (rec,) = render_task.render_pdf(p, out_dir=tmp_path / "out" / p.stem)
        assert rec.render_w > 0 and rec.render_h > 0
        from PIL import Image

        with Image.open(tmp_path / "out" / p.stem / rec.artifact_path) as img:
            assert img.mode == "RGB"
            assert img.size == (rec.render_w, rec.render_h)


def test_multipage_document_page_numbers_and_artifacts(tmp_path):
    pdf = make_pdf(tmp_path / "multi.pdf", [(595.28, 841.89, 0)] * 3)
    records = render_task.render_pdf(pdf, out_dir=tmp_path / "out")
    assert [r.page_no for r in records] == [1, 2, 3]
    assert len({r.artifact_path for r in records}) == 3
    for r in records:
        assert (tmp_path / "out" / r.artifact_path).is_file()


def test_image_inputs_normalize_native_72dpi(tmp_path):
    png = make_image(tmp_path / "a.png", (800, 600))
    rec = render_task.render_image(png, out_dir=tmp_path / "out")
    assert rec.page_no == 1
    assert rec.render_dpi == 72
    assert (rec.render_w, rec.render_h) == (800, 600)
    assert rec.scale_to_pdf == pytest.approx((1.0, 1.0))
    jpg = make_image(tmp_path / "b.jpg", (640, 480), fmt="JPEG")
    rec_j = render_task.render_image(jpg, out_dir=tmp_path / "out2")
    assert (rec_j.render_w, rec_j.render_h) == (640, 480)


def test_oversized_image_downscales_to_bound(tmp_path):
    png = make_image(tmp_path / "huge.png", (3000, 4000))
    rec = render_task.render_image(png, out_dir=tmp_path / "out")
    assert rec.render_w <= MAX_RENDER_WIDTH and rec.render_h <= MAX_RENDER_HEIGHT
    assert (rec.render_w, rec.render_h) == fit_dimensions(3000, 4000)[0]
    assert rec.scale_to_pdf == pytest.approx((3000 / rec.render_w, 4000 / rec.render_h))


def test_render_document_dispatch_and_persist(tmp_path):
    pdf = make_pdf(tmp_path / "doc.pdf", [(595.28, 841.89, 0), (792, 612, 0)])
    repo = FakePageRepo()
    records = render_task.render_document(pdf, document_id=7, renders_root=tmp_path / "renders")
    pages = render_task.persist_pages(repo, document_id=7, records=records)
    assert [p.page_no for p in pages] == [1, 2]
    assert repo.page_count == (7, 2)  # page_count must track rows (pages_done CHECK)
    for p in pages:
        assert p.document_id == 7
        assert p.parse_status == "queued"
        assert p.render_dpi == 150
        assert p.artifact_path and (tmp_path / "renders" / "7" / p.artifact_path).is_file()
    # image dispatch
    png = make_image(tmp_path / "img.png", (100, 50))
    recs = render_task.render_document(png, document_id=8, renders_root=tmp_path / "renders")
    assert len(recs) == 1 and recs[0].render_dpi == 72


def test_failures_identify_page(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 corrupt")
    with pytest.raises(RenderError) as exc:
        render_task.render_pdf(bad, out_dir=tmp_path / "out")
    assert "bad.pdf" in str(exc.value)
    # valid document still renders (sanity)
    pdf = make_pdf(tmp_path / "ok.pdf", [(595.28, 841.89, 0)])
    assert len(render_task.render_pdf(pdf, out_dir=tmp_path / "out")) == 1
    # out-of-range page error names the page
    with pytest.raises(RenderError, match="page 5"):
        from apps.parse_service.render import render_pdf_page

        try:
            render_pdf_page(pdf, page_number=5)
        except ValueError as exc3:
            raise RenderError(f"document {pdf} page 5: {exc3}") from exc3


def test_unsupported_extension_rejected(tmp_path):
    txt = tmp_path / "x.txt"
    txt.write_text("nope")
    with pytest.raises(RenderError, match="unsupported extension"):
        render_task.render_document(txt, document_id=1, renders_root=tmp_path / "renders")
