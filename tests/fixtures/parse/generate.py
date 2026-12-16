"""Generate or verify deterministic, non-confidential P0 parser PDF fixtures."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from copy import deepcopy
from pathlib import Path

import pymupdf

PAGE_WIDTH = 612
PAGE_HEIGHT = 792
HEADING_BBOX = [72, 54, 540, 96]
BODY_BBOX = [72, 120, 540, 330]
TABLE_BBOX = [72, 150, 540, 390]
PDF_ID_PATTERN = re.compile(rb"/ID\[<[0-9A-Fa-f]{32}><[0-9A-Fa-f]{32}>\]")
PDF_ID_PLACEHOLDER = b"/ID[<" + b"0" * 32 + b"><" + b"0" * 32 + b">]"
TABLE_ROWS = [
    ["Sample", "Modality", "Pages", "Status"],
    ["alpha", "digital", "12", "parsed"],
    ["beta", "scanned", "8", "parsed"],
    ["gamma", "table", "5", "reviewed"],
    ["delta", "mixed", "17", "queued"],
]
SAMPLES = [
    {
        "id": "digital",
        "kind": "digital",
        "file": "digital.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Digital Fixture",
        "paragraphs": [
            "CiteRAG local parsing uses synthetic documents only.",
            "This digital page has an extractable born-digital text layer.",
            "Rendering targets RGB at 150 dpi with preserved page coordinates.",
            "No confidential text or hosted model calls are used.",
        ],
        "source_facts": {"text_layer": True, "image_only": False},
        "source_regions": [
            {"kind": "heading", "bbox_pdf": HEADING_BBOX},
            {"kind": "body", "bbox_pdf": BODY_BBOX},
        ],
    },
    {
        "id": "scanned",
        "kind": "scanned-like",
        "file": "scanned.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Scanned Fixture",
        "paragraphs": [
            "Scanned-like page: raster image only, with no text layer.",
            "Local parser must recover this heading and body text from pixels.",
            "Synthetic evidence only; real scanner diversity is not measured.",
        ],
        "source_facts": {"text_layer": False, "image_only": True, "raster_dpi": 150},
        "source_regions": [
            {"kind": "heading", "bbox_pdf": HEADING_BBOX},
            {"kind": "body", "bbox_pdf": BODY_BBOX},
        ],
    },
    {
        "id": "table",
        "kind": "table-heavy",
        "file": "table.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Table Fixture",
        "paragraphs": [],
        "source_facts": {"text_layer": True, "image_only": False, "table_rows": TABLE_ROWS},
        "source_regions": [
            {"kind": "heading", "bbox_pdf": HEADING_BBOX},
            {"kind": "table", "bbox_pdf": TABLE_BBOX},
        ],
    },
]


def new_page(title: str) -> tuple[pymupdf.Document, pymupdf.Page]:
    document = pymupdf.open()
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    document.set_metadata(
        {
            "title": title,
            "author": "CiteRAG synthetic fixture generator",
            "subject": "Non-confidential P0-T03 parser fixture",
            "keywords": "synthetic, parser, P0-T03",
            "creator": "tests/fixtures/parse/generate.py",
            "producer": "PyMuPDF 2.1",
            "creationDate": "D:20261129000000+00'00'",
            "modDate": "D:20261129000000+00'00'",
        }
    )
    return document, page


def insert_text(page: pymupdf.Page, bbox: list[int], text: str, **kwargs) -> None:
    remaining = page.insert_textbox(pymupdf.Rect(bbox), text, **kwargs)
    if remaining < 0:
        raise RuntimeError(f"Text does not fit fixture region {bbox}: {text}")


def add_heading_and_body(page: pymupdf.Page, sample: dict) -> None:
    insert_text(page, HEADING_BBOX, sample["title"], fontsize=22, fontname="hebo")
    if sample["paragraphs"]:
        insert_text(
            page,
            BODY_BBOX,
            "\n\n".join(sample["paragraphs"]),
            fontsize=12,
            fontname="helv",
            lineheight=1.25,
        )


def save_document(document: pymupdf.Document, path: Path) -> None:
    document.save(path, garbage=4, clean=True, deflate=True, pretty=False)
    document.close()
    pdf_bytes = path.read_bytes()
    normalized, replacements = PDF_ID_PATTERN.subn(PDF_ID_PLACEHOLDER, pdf_bytes)
    if replacements != 1:
        raise RuntimeError(f"Expected one generated PDF trailer ID in {path}")
    digest = hashlib.sha256(normalized).hexdigest().upper().encode("ascii")
    stable_id = b"/ID[<" + digest[:32] + b"><" + digest[32:] + b">]"
    path.write_bytes(normalized.replace(PDF_ID_PLACEHOLDER, stable_id, 1))


def generate_digital(path: Path, sample: dict) -> None:
    document, page = new_page(sample["title"])
    add_heading_and_body(page, sample)
    save_document(document, path)


def generate_scanned(path: Path, sample: dict) -> None:
    source, source_page = new_page(sample["title"])
    add_heading_and_body(source_page, sample)
    pixmap = source_page.get_pixmap(dpi=150, colorspace=pymupdf.csRGB, alpha=False)
    png_bytes = pixmap.tobytes("png")
    source.close()

    document, page = new_page(sample["title"])
    page.insert_image(page.rect, stream=png_bytes)
    save_document(document, path)


def generate_table(path: Path, sample: dict) -> None:
    document, page = new_page(sample["title"])
    add_heading_and_body(page, sample)
    left, top, right, bottom = TABLE_BBOX
    column_widths = [120, 150, 80, 118]
    row_height = (bottom - top) / len(TABLE_ROWS)
    for row_index, row in enumerate(TABLE_ROWS):
        x = left
        for column_index, cell in enumerate(row):
            cell_left = x
            x += column_widths[column_index]
            cell_rect = pymupdf.Rect(cell_left, top + row_index * row_height, x, top + (row_index + 1) * row_height)
            page.draw_rect(
                cell_rect,
                color=(0.15, 0.2, 0.25),
                fill=(0.88, 0.92, 0.96) if row_index == 0 else None,
                width=0.8,
            )
            insert_text(
                page,
                [cell_rect.x0 + 6, cell_rect.y0 + 14, cell_rect.x1 - 6, cell_rect.y1 - 4],
                cell,
                fontsize=11,
                fontname="hebo" if row_index == 0 else "helv",
            )
    save_document(document, path)


def generate_fixtures(output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    generators = {"digital": generate_digital, "scanned": generate_scanned, "table": generate_table}
    samples = deepcopy(SAMPLES)
    paths = {}
    for sample in samples:
        path = output_dir / sample["file"]
        generators[sample["id"]](path, sample)
        sample["expected_text"] = [sample["title"], *sample["paragraphs"]]
        if sample["id"] == "table":
            sample["expected_text"] = [sample["title"], *(cell for row in TABLE_ROWS for cell in row)]
        sample["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        paths[sample["file"]] = path
    manifest = {
        "schema_version": 1,
        "generator": "tests/fixtures/parse/generate.py",
        "provenance": "Deterministic synthetic non-confidential documents; no external source material.",
        "limitations": "The scanned sample is rasterized synthetic content, not real-scanner diversity evidence.",
        "samples": samples,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    paths["manifest.json"] = manifest_path
    return paths


def verify_reproducible(committed_dir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="citerag-parse-fixtures-") as temporary:
        generated = generate_fixtures(Path(temporary))
        for name, generated_path in generated.items():
            committed_path = committed_dir / name
            if generated_path.read_bytes() != committed_path.read_bytes():
                raise RuntimeError(f"Fixture is not reproducible: {name}")
    print("All parse fixtures reproduce byte-for-byte.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--check", action="store_true", help="verify without modifying committed fixtures")
    args = parser.parse_args()
    if args.check:
        verify_reproducible(args.output_dir)
    else:
        paths = generate_fixtures(args.output_dir)
        for name, path in paths.items():
            print(f"{name}: {hashlib.sha256(path.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
