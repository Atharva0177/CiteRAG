"""P1-T03 worker render task: bounded RGB pages + persisted exact geometry.

PDF pages render at 150 dpi (D-F04); PNG/JPG inputs normalize into the same
page model at native resolution (72 dpi points == pixels). Renders exceeding
1664 x 2048 downscale to fit, aspect preserved. Every page row persists
render_dpi/render_w/render_h/scale_to_pdf and the artifact path of the stored
PNG. Failures name the page.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apps.parse_service.render import (
    MAX_RENDER_HEIGHT,
    MAX_RENDER_WIDTH,
    RENDER_DPI,
    build_render_metadata,
    fit_dimensions,
    render_pdf_page,
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
PDF_EXTENSION = ".pdf"
IMAGE_DPI = 72  # images: 1 px == 1 pt at 72 dpi; scale_to_pdf is 1 unless downscaled


class RenderError(RuntimeError):
    """Rendering failed; message always identifies document and page."""


@dataclass(frozen=True)
class PageRecord:
    page_no: int
    render_dpi: int
    render_w: int
    render_h: int
    scale_to_pdf: tuple[float, float]
    artifact_path: str
    metadata: dict[str, Any]


def _write_artifact(out_dir: Path, page_no: int, png_bytes: bytes) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    rel = f"page_{page_no:04d}.png"
    (out_dir / rel).write_bytes(png_bytes)
    return rel


def render_image(source: Path, *, out_dir: Path) -> PageRecord:
    """Normalize a PNG/JPG into the page model: RGB, native size, 72 dpi points."""

    from PIL import Image

    try:
        with Image.open(source) as img:
            image = img.convert("RGB")
            initial_size = image.size
    except Exception as exc:
        raise RenderError(f"image {source}: cannot decode: {exc}") from exc
    actual_size, nominal_downscale = fit_dimensions(*initial_size)
    if actual_size != initial_size:
        image = image.resize(actual_size, Image.Resampling.LANCZOS)
    metadata = build_render_metadata(
        initial_size=initial_size,
        actual_size=actual_size,
        pdf_size=(float(initial_size[0]), float(initial_size[1])),
        nominal_downscale=nominal_downscale,
        dpi=IMAGE_DPI,
    )
    from io import BytesIO

    stream = BytesIO()
    image.save(stream, format="PNG")
    rel = _write_artifact(out_dir, 1, stream.getvalue())
    return PageRecord(
        page_no=1,
        render_dpi=IMAGE_DPI,
        render_w=actual_size[0],
        render_h=actual_size[1],
        scale_to_pdf=(metadata["scale_to_pdf"][0], metadata["scale_to_pdf"][1]),
        artifact_path=rel,
        metadata=metadata,
    )


def render_pdf(source: Path, *, out_dir: Path) -> list[PageRecord]:
    import pymupdf

    try:
        page_count = len(pymupdf.open(source))
    except Exception as exc:
        raise RenderError(f"document {source}: cannot open PDF: {exc}") from exc
    records: list[PageRecord] = []
    for page_no in range(1, page_count + 1):
        try:
            rendered = render_pdf_page(source, page_number=page_no)
        except Exception as exc:
            raise RenderError(f"document {source} page {page_no}: {exc}") from exc
        md = rendered.metadata
        actual_w, actual_h = md["actual_size"]
        rel = _write_artifact(out_dir, page_no, rendered.png_bytes)
        records.append(
            PageRecord(
                page_no=page_no,
                render_dpi=md["dpi"],
                render_w=actual_w,
                render_h=actual_h,
                scale_to_pdf=(md["scale_to_pdf"][0], md["scale_to_pdf"][1]),
                artifact_path=rel,
                metadata=md,
            )
        )
    return records


def render_document(source: Path, *, document_id: int, renders_root: Path) -> list[PageRecord]:
    """Dispatch by extension; render into storage/renders/<document_id>/."""

    ext = source.suffix.lower()
    out_dir = renders_root / str(document_id)
    if ext == PDF_EXTENSION:
        return render_pdf(source, out_dir=out_dir)
    if ext in IMAGE_EXTENSIONS:
        return [render_image(source, out_dir=out_dir)]
    raise RenderError(f"document {source}: unsupported extension {ext!r}")


def persist_pages(repo, *, document_id: int, records: list[PageRecord]) -> list:
    """Insert one pages row per record (parse_status stays 'queued')."""

    pages = []
    for rec in records:
        pages.append(
            repo.add_page(
                document_id=document_id,
                page_no=rec.page_no,
                render_dpi=rec.render_dpi,
                render_w=rec.render_w,
                render_h=rec.render_h,
                scale_to_pdf=rec.scale_to_pdf[0],
                artifact_path=rec.artifact_path,
            )
        )
    repo.set_page_count(document_id=document_id, page_count=len(records))
    return pages


__all__ = [
    "IMAGE_EXTENSIONS",
    "PDF_EXTENSION",
    "RENDER_DPI",
    "MAX_RENDER_WIDTH",
    "MAX_RENDER_HEIGHT",
    "PageRecord",
    "RenderError",
    "render_document",
    "render_image",
    "render_pdf",
    "persist_pages",
]
