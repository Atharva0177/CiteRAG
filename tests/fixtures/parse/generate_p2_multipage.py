"""Generate the P2 hardening multi-page EN/HI fixture with real tables.

Closes assessment gaps 3 and 5: earlier parse fixtures were single-page with
synthetic table geometry, and the multilingual fixture's Devanagari text fell
back to a placeholder because PyMuPDF built-in fonts lack Devanagari coverage.
This generator embeds a real Devanagari TTF (default: Windows Mangal), draws
real table grids across four pages, and keeps the deterministic trailer-ID
normalization from ``generate_p1.py`` so the PDF bytes are reproducible.

Outputs:
    - ``multipage_real.pdf`` (4 pages, EN + HI, real tables)
    - ``manifest_p2_hardening.json`` (one parse sample per page)

Devanagari caveat: PyMuPDF does not perform complex-text shaping, so matras
and conjuncts render in logical code-point order. The strings below avoid
leading matras (ि ु ृ) so the rendered glyphs stay readable; the manifest
records this limitation explicitly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pymupdf

PAGE_WIDTH = 612
PAGE_HEIGHT = 792
PDF_ID_PATTERN = re.compile(rb"/ID\[<[0-9A-Fa-f]{32}><[0-9A-Fa-f]{32}>\]")
PDF_ID_PLACEHOLDER = b"/ID[<" + b"0" * 32 + b"><" + b"0" * 32 + b">]"

FIXTURE_TITLE = "CiteRAG P2 Hardening Fixture (EN/HI Multi-Page)"

PAGE1_PARAGRAPHS = [
    "Section 1 introduces the hardening fixture and explains why real "
    "multi-page geometry matters for indexing proofs.",
    "Every table on the following pages is drawn as an explicit cell grid, "
    "so the vision parser observes genuine row and column structure instead "
    "of placeholder rectangles.",
]

PAGE2_PARAGRAPHS = [
    "Section 2 reports synthetic throughput and accuracy measurements. The "
    "values are fixture data only and carry no operational meaning.",
    "Dense prose on this page exercises paragraph segmentation alongside the "
    "results table below it.",
]

PAGE2_TABLE_ROWS = [
    ["Metric", "Value", "Tolerance", "Status"],
    ["Throughput", "150 pages/min", "+/- 5%", "OK"],
    ["Accuracy", "98.5%", "+/- 0.5%", "OK"],
    ["Latency p50", "1.8 s", "+/- 0.3 s", "OK"],
    ["Latency p95", "4.2 s", "+/- 1.0 s", "OK"],
    ["Cache hit rate", "100%", "exact", "OK"],
]

PAGE3_HEADING_HI = "3. परिणाम"
PAGE3_PARAGRAPHS_HI = [
    "यह पृष्ठ हिंदी पाठ भी शामिल करता है।",
    "बहुभाषी सामग्री के लिए उचित फ़ॉन्ट और एन्कोडिंग हैंडलिंग आवश्यक है।",
    "सूचकांक परीक्षण के लिए वास्तविक देवनागरी पाठ एम्बेड किया गया है।",
]
PAGE3_TABLE_ROWS_HI = [
    ["मापदंड", "मान", "स्थिति"],
    ["थ्रूपुट", "150 पृष्ठ/मिनट", "ठीक"],
    ["सटीकता", "98.5%", "ठीक"],
    ["कैश हिट", "100%", "ठीक"],
]

PAGE4_PARAGRAPHS_EN = [
    "Section 4 mixes both languages on one page to verify that block "
    "segmentation keeps English and Devanagari runs separate.",
]
PAGE4_PARAGRAPHS_HI = [
    "एक ही पृष्ठ पर अंग्रेज़ी और हिंदी मिश्रित पाठ।",
]
PAGE4_TABLE_ROWS = [
    ["Language", "भाषा", "Rows"],
    ["English", "अंग्रेज़ी", "2"],
    ["Hindi", "हिंदी", "2"],
]


def new_document() -> pymupdf.Document:
    """Create the fixture document with deterministic metadata."""
    document = pymupdf.open()
    document.set_metadata(
        {
            "title": FIXTURE_TITLE,
            "author": "CiteRAG synthetic fixture generator (P2-T08 hardening)",
            "subject": "Non-confidential multi-page parser fixture with real tables",
            "keywords": "synthetic, parser, multi-page, devanagari, tables",
            "creator": "tests/fixtures/parse/generate_p2_multipage.py",
            "producer": "PyMuPDF",
            "creationDate": "D:20261216000000+00'00'",
            "modDate": "D:20261216000000+00'00'",
        }
    )
    return document


def insert_text(page: pymupdf.Page, bbox: list[int], text: str, **kwargs) -> None:
    """Insert text into a page region, raising if it does not fit."""
    remaining = page.insert_textbox(pymupdf.Rect(bbox), text, **kwargs)
    if remaining < 0:
        raise RuntimeError(f"Text does not fit fixture region {bbox}: {text!r}")


def has_devanagari(text: str) -> bool:
    """True when the text contains any Devanagari-range code point."""
    return any(chr(0x0900) <= ch <= chr(0x097F) for ch in text)


def draw_table(
    page: pymupdf.Page,
    rows: list[list[str]],
    *,
    top: float,
    left: float = 72.0,
    col_widths: list[float],
    row_height: float = 28.0,
    font_name: str = "helv",
    header_font: str = "hebo",
    deva_font: str | None = None,
) -> None:
    """Draw a real cell grid: bordered rectangles, header fill, per-cell text.

    When ``deva_font`` is given, cells containing Devanagari code points are
    rendered with it even inside otherwise-Latin tables.
    """
    for row_idx, row in enumerate(rows):
        y = top + row_idx * row_height
        x = left
        for col_idx, cell in enumerate(row):
            cell_rect = pymupdf.Rect(x, y, x + col_widths[col_idx], y + row_height)
            page.draw_rect(
                cell_rect,
                color=(0.15, 0.2, 0.25),
                fill=(0.88, 0.92, 0.96) if row_idx == 0 else None,
                width=0.8,
            )
            cell_font = header_font if row_idx == 0 else font_name
            if deva_font and has_devanagari(cell):
                cell_font = deva_font
            insert_text(
                page,
                [cell_rect.x0 + 6, cell_rect.y0 + 8, cell_rect.x1 - 6, cell_rect.y1 - 4],
                cell,
                fontsize=9,
                fontname=cell_font,
            )
            x += col_widths[col_idx]


DEVANAGARI_FONT_NAME = "MangalFixture"


def embed_devanagari(page: pymupdf.Page, font_path: Path) -> str:
    """Embed a Devanagari TTF and return the name to use for text insertion.

    Unlike the P1 generator, there is no placeholder fallback: a missing or
    unloadable font is a hard error, because the whole point of this fixture
    is real Devanagari coverage. PyMuPDF 2.x returns the font xref (an int)
    from ``insert_font``, so the requested font name is used directly.
    """
    if not font_path.is_file():
        raise FileNotFoundError(f"Devanagari font not found: {font_path}")
    xref = page.insert_font(fontname=DEVANAGARI_FONT_NAME, fontfile=str(font_path))
    if not xref:
        raise RuntimeError(f"Failed to embed Devanagari font {font_path}")
    return DEVANAGARI_FONT_NAME


def save_document(document: pymupdf.Document, path: Path) -> None:
    """Save with the deterministic trailer-ID normalization from generate_p1.py."""
    document.save(path, garbage=4, clean=True, deflate=True, pretty=False)
    document.close()
    pdf_bytes = path.read_bytes()
    normalized, replacements = PDF_ID_PATTERN.subn(PDF_ID_PLACEHOLDER, pdf_bytes)
    if replacements != 1:
        raise RuntimeError(f"Expected one generated PDF trailer ID in {path}")
    digest = hashlib.sha256(normalized).hexdigest().upper().encode("ascii")
    stable_id = b"/ID[<" + digest[:32] + b"><" + digest[32:] + b">]"
    path.write_bytes(normalized.replace(PDF_ID_PLACEHOLDER, stable_id, 1))


def build_fixture(pdf_path: Path, font_path: Path) -> list[dict]:
    """Render the four-page fixture and return per-page manifest samples."""
    document = new_document()
    deva_font: str | None = None
    samples: list[dict] = []

    # Page 1: title, overview section, first real table.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    insert_text(page, [72, 54, 540, 96], FIXTURE_TITLE, fontsize=16, fontname="hebo")
    insert_text(page, [72, 110, 540, 140], "1. Overview", fontsize=14, fontname="hebo")
    insert_text(page, [72, 150, 540, 330], "\n\n".join(PAGE1_PARAGRAPHS), fontsize=11, fontname="helv")
    page1_rows = [
        ["Element", "Count", "Purpose"],
        ["Pages", "4", "Multi-page coverage"],
        ["Tables", "3", "Real cell grids"],
        ["Languages", "2", "English and Hindi"],
    ]
    draw_table(page, page1_rows, top=380, col_widths=[160, 100, 200])
    samples.append(
        {
            "id": "multipage_real_p1",
            "kind": "multipage_real",
            "file": pdf_path.name,
            "page_number": 1,
            "title": FIXTURE_TITLE,
            "description": "Title, overview section, and a 3-column inventory table.",
            "paragraphs": PAGE1_PARAGRAPHS,
            "table_rows": page1_rows,
            "source_facts": {
                "text_layer": True,
                "image_only": False,
                "has_table": True,
                "languages": ["en"],
                "page_of": 4,
            },
            "expected_text": [FIXTURE_TITLE, "1. Overview", *PAGE1_PARAGRAPHS, *(c for r in page1_rows for c in r)],
        }
    )

    # Page 2: results section with the widest real table.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    insert_text(page, [72, 54, 540, 84], "2. Results", fontsize=14, fontname="hebo")
    insert_text(page, [72, 100, 540, 300], "\n\n".join(PAGE2_PARAGRAPHS), fontsize=11, fontname="helv")
    draw_table(page, PAGE2_TABLE_ROWS, top=340, col_widths=[120, 130, 110, 100])
    samples.append(
        {
            "id": "multipage_real_p2",
            "kind": "multipage_real",
            "file": pdf_path.name,
            "page_number": 2,
            "title": "2. Results",
            "description": "Dense prose above a 4-column, 6-row results table.",
            "paragraphs": PAGE2_PARAGRAPHS,
            "table_rows": PAGE2_TABLE_ROWS,
            "source_facts": {
                "text_layer": True,
                "image_only": False,
                "has_table": True,
                "languages": ["en"],
                "page_of": 4,
            },
            "expected_text": ["2. Results", *PAGE2_PARAGRAPHS, *(c for r in PAGE2_TABLE_ROWS for c in r)],
        }
    )

    # Page 3: full Devanagari page with an embedded font and a Hindi table.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    # Font resources are page-scoped in PyMuPDF: embed on every Devanagari page.
    deva_font = embed_devanagari(page, font_path)
    insert_text(page, [72, 54, 540, 90], PAGE3_HEADING_HI, fontsize=14, fontname=deva_font)
    insert_text(page, [72, 110, 540, 300], "\n\n".join(PAGE3_PARAGRAPHS_HI), fontsize=12, fontname=deva_font)
    draw_table(
        page,
        PAGE3_TABLE_ROWS_HI,
        top=340,
        col_widths=[150, 170, 120],
        row_height=36.0,
        font_name=deva_font,
        header_font=deva_font,
    )
    samples.append(
        {
            "id": "multipage_real_p3",
            "kind": "multipage_real",
            "file": pdf_path.name,
            "page_number": 3,
            "title": PAGE3_HEADING_HI,
            "description": "Full Devanagari page: heading, paragraphs, and table in an embedded TTF.",
            "paragraphs_hi": PAGE3_PARAGRAPHS_HI,
            "table_rows": PAGE3_TABLE_ROWS_HI,
            "source_facts": {
                "text_layer": True,
                "image_only": False,
                "has_table": True,
                "languages": ["hi"],
                "devanagari_font_embedded": True,
                "page_of": 4,
            },
            "expected_text": [PAGE3_HEADING_HI, *PAGE3_PARAGRAPHS_HI, *(c for r in PAGE3_TABLE_ROWS_HI for c in r)],
        }
    )

    # Page 4: mixed EN/HI page with a bilingual table and page footer.
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    insert_text(page, [72, 54, 540, 84], "4. Mixed Content", fontsize=14, fontname="hebo")
    insert_text(page, [72, 100, 540, 200], "\n".join(PAGE4_PARAGRAPHS_EN), fontsize=11, fontname="helv")
    deva_font = embed_devanagari(page, font_path)
    insert_text(page, [72, 210, 540, 300], "\n".join(PAGE4_PARAGRAPHS_HI), fontsize=12, fontname=deva_font)
    draw_table(page, PAGE4_TABLE_ROWS, top=340, col_widths=[150, 150, 100], row_height=36.0, deva_font=deva_font)
    insert_text(
        page, [72, 730, 540, 760], "Page 4 of 4 - Synthetic fixture - No confidential data",
        fontsize=9, fontname="helv",
    )
    samples.append(
        {
            "id": "multipage_real_p4",
            "kind": "multipage_real",
            "file": pdf_path.name,
            "page_number": 4,
            "title": "4. Mixed Content",
            "description": "English and Devanagari paragraphs plus a bilingual table and footer.",
            "paragraphs_en": PAGE4_PARAGRAPHS_EN,
            "paragraphs_hi": PAGE4_PARAGRAPHS_HI,
            "table_rows": PAGE4_TABLE_ROWS,
            "source_facts": {
                "text_layer": True,
                "image_only": False,
                "has_table": True,
                "has_footer": True,
                "languages": ["en", "hi"],
                "page_of": 4,
            },
            "expected_text": ["4. Mixed Content", *PAGE4_PARAGRAPHS_EN, *PAGE4_PARAGRAPHS_HI,
                              "Page 4 of 4 - Synthetic fixture - No confidential data",
                              *(c for r in PAGE4_TABLE_ROWS for c in r)],
        }
    )

    save_document(document, pdf_path)
    sha256 = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    for sample in samples:
        sample["sha256"] = sha256
    return samples


def write_manifest(samples: list[dict], manifest_path: Path) -> None:
    """Write the hardening manifest consumed by apps.parse_service.client_p1."""
    manifest = {
        "schema_version": 1,
        "generator": "tests/fixtures/parse/generate_p2_multipage.py",
        "provenance": (
            "Deterministic synthetic non-confidential documents for P2 proof "
            "hardening; no external source material."
        ),
        "limitations": (
            "Four pages share one PDF; each sample records a single page via page_number. "
            "Devanagari is rendered from an embedded TTF without complex-text shaping, so "
            "glyph order follows logical code points; fixture strings avoid leading matras."
        ),
        "samples": samples,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("tests/fixtures/parse"))
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/mangal.ttf"))
    parser.add_argument("--check", action="store_true", help="Verify fixture and manifest hashes without regenerating")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = args.output_dir / "multipage_real.pdf"
    manifest_path = args.output_dir / "manifest_p2_hardening.json"

    if args.check:
        if not pdf_path.exists() or not manifest_path.exists():
            print("Missing hardening fixture or manifest.")
            return 1
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        actual = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        mismatched = [s["id"] for s in manifest["samples"] if s["sha256"] != actual]
        if mismatched:
            print(f"SHA-256 mismatch for: {mismatched}")
            return 1
        print(f"Hardening fixture present: {pdf_path} sha256={actual}")
        return 0

    samples = build_fixture(pdf_path, args.font)
    write_manifest(samples, manifest_path)
    print(f"fixture: {pdf_path} sha256={samples[0]['sha256']}")
    print(f"manifest: {manifest_path} ({len(samples)} samples)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())