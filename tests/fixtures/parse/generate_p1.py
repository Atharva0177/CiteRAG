"""Generate additional P1-T07 parser fixture PDFs for ten-page review.

Extends the P0 fixture set with charts, columns, headers/footers, and
multilingual content. All fixtures are synthetic, non-confidential, and
deterministic.
"""

from __future__ import annotations

import argparse
import hashlib
import re
from copy import deepcopy
from pathlib import Path

import pymupdf

PAGE_WIDTH = 612
PAGE_HEIGHT = 792
PDF_ID_PATTERN = re.compile(rb"/ID\[<[0-9A-Fa-f]{32}><[0-9A-Fa-f]{32}>\]")
PDF_ID_PLACEHOLDER = b"/ID[<" + b"0" * 32 + b"><" + b"0" * 32 + b">]"

# P1-T07 additional samples: 7 new pages to reach 10 total.
P1_SAMPLES = [
    {
        "id": "chart_bar",
        "kind": "chart",
        "file": "chart_bar.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Chart Fixture (Bar)",
        "description": "Page with a bar chart showing sample counts by modality.",
        "paragraphs": [
            "This page contains a bar chart as visual content.",
            "The parser should detect the chart region and classify it appropriately.",
        ],
        "chart_type": "bar",
        "source_facts": {"text_layer": True, "image_only": False, "has_chart": True},
    },
    {
        "id": "chart_line",
        "kind": "chart",
        "file": "chart_line.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Chart Fixture (Line)",
        "description": "Page with a line chart showing trend over time.",
        "paragraphs": [
            "This page contains a line chart as visual content.",
            "Line charts present different parsing challenges than bar charts.",
        ],
        "chart_type": "line",
        "source_facts": {"text_layer": True, "image_only": False, "has_chart": True},
    },
    {
        "id": "columns_2",
        "kind": "columns",
        "file": "columns_2.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Columns Fixture (2-Column)",
        "description": "Two-column text layout, common in academic papers.",
        "paragraphs_left": [
            "This is the left column of a two-column layout.",
            "Two-column layouts challenge parsers to detect column boundaries.",
            "Each column contains related but separate content.",
        ],
        "paragraphs_right": [
            "This is the right column of a two-column layout.",
            "Column detection is important for proper text extraction.",
            "The parser must preserve reading order across columns.",
        ],
        "source_facts": {"text_layer": True, "image_only": False, "column_count": 2},
    },
    {
        "id": "columns_3",
        "kind": "columns",
        "file": "columns_3.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Columns Fixture (3-Column)",
        "description": "Three-column text layout, common in newsletters.",
        "paragraphs": [
            "Column 1: Newsletters often use three-column layouts.",
            "Column 2: This presents unique parsing challenges.",
            "Column 3: Each column is a distinct text flow.",
        ],
        "column_count": 3,
        "source_facts": {"text_layer": True, "image_only": False, "column_count": 3},
    },
    {
        "id": "headers_footers",
        "kind": "headers_footers",
        "file": "headers_footers.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Headers/Footers Fixture",
        "description": "Page with distinct header and footer regions.",
        "header_text": "CiteRAG Technical Report - Q4 2026",
        "footer_text": "Page 1 of 1 - Confidential - Internal Use Only",
        "paragraphs": [
            "This page has a distinct header and footer region.",
            "Headers and footers should be retained in blocks but excluded from index.",
            "The parser should identify these as structural elements.",
        ],
        "source_facts": {"text_layer": True, "image_only": False, "has_header": True, "has_footer": True},
    },
    {
        "id": "multilingual_en_hi",
        "kind": "multilingual",
        "file": "multilingual_en_hi.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Multilingual Fixture (EN/HI)",
        "description": "Page with English and Hindi (Devanagari) text.",
        "paragraphs_en": [
            "This page contains English text as the primary language.",
            "Multilingual content requires proper font and encoding handling.",
        ],
        "paragraphs_hi": [
            "यह पृष्ठ हिंदी पाठ भी शामिल करता है।",
            "बहुभाषी सामग्री के लिए उचित फ़ॉन्ट और एन्कोडिंग हैंडलिंग आवश्यक है।",
        ],
        "source_facts": {"text_layer": True, "image_only": False, "languages": ["en", "hi"]},
    },
    {
        "id": "mixed_dense",
        "kind": "mixed",
        "file": "mixed_dense.pdf",
        "page_number": 1,
        "title": "CiteRAG Parser Mixed Dense Fixture",
        "description": "Dense text page with embedded table and mixed content.",
        "paragraphs": [
            "This page combines dense text with an embedded table.",
            "Mixed content pages test the parser's ability to segment regions.",
            "The parser must handle text, tables, and potentially other elements.",
            "Dense layouts challenge the model's ability to preserve structure.",
            "Each paragraph adds complexity to the parsing task.",
            "The combination of text and table requires careful segmentation.",
        ],
        "table_rows": [
            ["Metric", "Value", "Status"],
            ["Throughput", "150 pages/min", "OK"],
            ["Accuracy", "98.5%", "OK"],
        ],
        "source_facts": {"text_layer": True, "image_only": False, "has_table": True, "dense": True},
    },
]


def new_page(title: str) -> tuple[pymupdf.Document, pymupdf.Page]:
    """Create a new PDF document and page."""
    document = pymupdf.open()
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    document.set_metadata(
        {
            "title": title,
            "author": "CiteRAG synthetic fixture generator (P1-T07)",
            "subject": "Non-confidential P1-T07 parser fixture",
            "keywords": "synthetic, parser, P1-T07",
            "creator": "tests/fixtures/parse/generate_p1.py",
            "producer": "PyMuPDF 2.1",
            "creationDate": "D:20261215000000+00'00'",
            "modDate": "D:20261215000000+00'00'",
        }
    )
    return document, page


def insert_text(page: pymupdf.Page, bbox: list[int], text: str, **kwargs) -> None:
    """Insert text into a page region, raising if it doesn't fit."""
    remaining = page.insert_textbox(pymupdf.Rect(bbox), text, **kwargs)
    if remaining < 0:
        raise RuntimeError(f"Text does not fit fixture region {bbox}: {text}")


def save_document(document: pymupdf.Document, path: Path) -> None:
    """Save document with deterministic PDF trailer ID."""
    document.save(path, garbage=4, clean=True, deflate=True, pretty=False)
    document.close()
    pdf_bytes = path.read_bytes()
    normalized, replacements = PDF_ID_PATTERN.subn(PDF_ID_PLACEHOLDER, pdf_bytes)
    if replacements != 1:
        raise RuntimeError(f"Expected one generated PDF trailer ID in {path}")
    digest = hashlib.sha256(normalized).hexdigest().upper().encode("ascii")
    stable_id = b"/ID[<" + digest[:32] + b"><" + digest[32:] + b">]"
    path.write_bytes(normalized.replace(PDF_ID_PLACEHOLDER, stable_id, 1))


def generate_chart_bar(path: Path, sample: dict) -> None:
    """Generate a bar chart fixture."""
    document, page = new_page(sample["title"])

    # Title
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=18, fontname="hebo")

    # Intro text
    insert_text(page, [72, 110, 540, 160], "\n\n".join(sample["paragraphs"]), fontsize=11, fontname="helv")

    # Draw bar chart
    chart_top = 200
    chart_height = 300
    chart_left = 100
    chart_right = 500
    baseline = chart_top + chart_height

    # Axes
    page.draw_line(pymupdf.Point(chart_left, baseline), pymupdf.Point(chart_right, baseline), width=2)
    page.draw_line(pymupdf.Point(chart_left, chart_top), pymupdf.Point(chart_left, baseline), width=2)

    # Bars (simulating modality counts)
    bars = [("digital", 120), ("scanned", 80), ("table", 50), ("mixed", 170)]
    bar_width = (chart_right - chart_left) / len(bars) * 0.7
    bar_spacing = (chart_right - chart_left) / len(bars)

    for i, (label, value) in enumerate(bars):
        x = chart_left + i * bar_spacing + bar_spacing * 0.15
        bar_height = value * 1.5  # Scale
        y = baseline - bar_height
        page.draw_rect(pymupdf.Rect(x, y, x + bar_width, baseline), color=(0.2, 0.4, 0.8), fill=(0.6, 0.8, 1.0))
        # Label below bar (larger region to fit text)
        insert_text(page, [x - 10, baseline + 5, x + bar_width + 10, baseline + 30], label, fontsize=8, fontname="helv")

    save_document(document, path)


def generate_chart_line(path: Path, sample: dict) -> None:
    """Generate a line chart fixture."""
    document, page = new_page(sample["title"])

    # Title
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=18, fontname="hebo")

    # Intro text
    insert_text(page, [72, 110, 540, 160], "\n\n".join(sample["paragraphs"]), fontsize=11, fontname="helv")

    # Draw line chart
    chart_top = 200
    chart_height = 300
    chart_left = 100
    chart_right = 500
    baseline = chart_top + chart_height

    # Axes
    page.draw_line(pymupdf.Point(chart_left, baseline), pymupdf.Point(chart_right, baseline), width=2)
    page.draw_line(pymupdf.Point(chart_left, chart_top), pymupdf.Point(chart_left, baseline), width=2)

    # Line chart data points (simulating trend)
    points = [(0, 50), (1, 80), (2, 120), (3, 100), (4, 150)]
    x_step = (chart_right - chart_left) / (len(points) - 1)

    for i, (x_idx, y_val) in enumerate(points):
        x = chart_left + i * x_step
        y = baseline - y_val * 1.8
        page.draw_circle(pymupdf.Point(x, y), 4, color=(0.8, 0.2, 0.2), fill=(1.0, 0.4, 0.4))
        if i > 0:
            prev_x = chart_left + (i - 1) * x_step
            prev_y = baseline - points[i - 1][1] * 1.8
            page.draw_line(pymupdf.Point(prev_x, prev_y), pymupdf.Point(x, y), color=(0.8, 0.2, 0.2), width=2)

    save_document(document, path)


def generate_columns_2(path: Path, sample: dict) -> None:
    """Generate a two-column layout fixture."""
    document, page = new_page(sample["title"])

    # Title (spans full width)
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=18, fontname="hebo")

    # Left column
    left_bbox = [72, 120, 290, 700]
    insert_text(page, left_bbox, "\n\n".join(sample["paragraphs_left"]), fontsize=11, fontname="helv")

    # Right column
    right_bbox = [320, 120, 540, 700]
    insert_text(page, right_bbox, "\n\n".join(sample["paragraphs_right"]), fontsize=11, fontname="helv")

    save_document(document, path)


def generate_columns_3(path: Path, sample: dict) -> None:
    """Generate a three-column layout fixture."""
    document, page = new_page(sample["title"])

    # Title (spans full width)
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=18, fontname="hebo")

    # Three columns
    col_width = 140
    col_spacing = 20
    start_x = 72

    for i, para in enumerate(sample["paragraphs"]):
        x = start_x + i * (col_width + col_spacing)
        bbox = [x, 120, x + col_width, 700]
        insert_text(page, bbox, para, fontsize=10, fontname="helv")

    save_document(document, path)


def generate_headers_footers(path: Path, sample: dict) -> None:
    """Generate a page with distinct header and footer."""
    document, page = new_page(sample["title"])

    # Header (top region)
    insert_text(page, [72, 30, 540, 60], sample["header_text"], fontsize=12, fontname="hebo")

    # Footer (bottom region)
    insert_text(page, [72, 730, 540, 760], sample["footer_text"], fontsize=10, fontname="helv")

    # Body text (middle region)
    insert_text(page, [72, 120, 540, 600], "\n\n".join(sample["paragraphs"]), fontsize=12, fontname="helv")

    save_document(document, path)


def generate_multilingual_en_hi(path: Path, sample: dict) -> None:
    """Generate a page with English and Hindi text."""
    document, page = new_page(sample["title"])

    # Title
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=16, fontname="hebo")

    # English text
    insert_text(page, [72, 120, 540, 280], "\n\n".join(sample["paragraphs_en"]), fontsize=12, fontname="helv")

    # Hindi text (Devanagari)
    # Note: PyMuPDF's built-in fonts may not support Devanagari.
    # We use a placeholder approach: insert the text and let the parser handle it.
    # In a real scenario, a Devanagari font would be embedded.
    hindi_text = "\n\n".join(sample["paragraphs_hi"])
    try:
        insert_text(page, [72, 320, 540, 480], hindi_text, fontsize=12, fontname="helv")
    except Exception:
        # Fallback: insert a note that Hindi text is present but may not render
        insert_text(
            page,
            [72, 320, 540, 480],
            "[Hindi text region - Devanagari script]\n" + hindi_text[:100] + "...",
            fontsize=10,
            fontname="helv",
        )

    save_document(document, path)


def generate_mixed_dense(path: Path, sample: dict) -> None:
    """Generate a dense mixed-content page with text and table."""
    document, page = new_page(sample["title"])

    # Title
    insert_text(page, [72, 54, 540, 96], sample["title"], fontsize=16, fontname="hebo")

    # Dense text (top region)
    insert_text(
        page, [72, 110, 540, 380], "\n\n".join(sample["paragraphs"]),
        fontsize=10, fontname="helv", lineheight=1.2,
    )

    # Table (bottom region)
    table_top = 420
    row_height = 30
    column_widths = [150, 150, 150]

    for row_idx, row in enumerate(sample["table_rows"]):
        y = table_top + row_idx * row_height
        x = 72
        for col_idx, cell in enumerate(row):
            cell_rect = pymupdf.Rect(x, y, x + column_widths[col_idx], y + row_height)
            page.draw_rect(
                cell_rect, color=(0.15, 0.2, 0.25),
                fill=(0.88, 0.92, 0.96) if row_idx == 0 else None, width=0.8,
            )
            insert_text(
                page,
                [cell_rect.x0 + 6, cell_rect.y0 + 8, cell_rect.x1 - 6, cell_rect.y1 - 4],
                cell,
                fontsize=9,
                fontname="hebo" if row_idx == 0 else "helv",
            )
            x += column_widths[col_idx]

    save_document(document, path)


def generate_fixtures(output_dir: Path) -> dict[str, Path]:
    """Generate all P1-T07 fixture PDFs."""
    output_dir.mkdir(parents=True, exist_ok=True)

    generators = {
        "chart_bar": generate_chart_bar,
        "chart_line": generate_chart_line,
        "columns_2": generate_columns_2,
        "columns_3": generate_columns_3,
        "headers_footers": generate_headers_footers,
        "multilingual_en_hi": generate_multilingual_en_hi,
        "mixed_dense": generate_mixed_dense,
    }

    samples = deepcopy(P1_SAMPLES)
    paths = {}

    for sample in samples:
        path = output_dir / sample["file"]
        generators[sample["id"]](path, sample)

        # Build expected_text list
        expected = [sample["title"]]
        if "paragraphs" in sample:
            expected.extend(sample["paragraphs"])
        if "paragraphs_left" in sample:
            expected.extend(sample["paragraphs_left"])
        if "paragraphs_right" in sample:
            expected.extend(sample["paragraphs_right"])
        if "header_text" in sample:
            expected.append(sample["header_text"])
        if "footer_text" in sample:
            expected.append(sample["footer_text"])
        if "paragraphs_en" in sample:
            expected.extend(sample["paragraphs_en"])
        if "paragraphs_hi" in sample:
            expected.extend(sample["paragraphs_hi"])
        if "table_rows" in sample:
            expected.extend(cell for row in sample["table_rows"] for cell in row)

        sample["expected_text"] = expected
        sample["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        paths[sample["file"]] = path

    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("tests/fixtures/parse"))
    parser.add_argument("--check", action="store_true", help="Verify fixtures exist without regenerating")
    args = parser.parse_args()

    if args.check:
        # Verify all P1 fixtures exist
        missing = []
        for sample in P1_SAMPLES:
            path = args.output_dir / sample["file"]
            if not path.exists():
                missing.append(sample["file"])
        if missing:
            print(f"Missing P1 fixtures: {missing}")
            return 1
        print("All P1-T07 fixtures present.")
        return 0
    else:
        paths = generate_fixtures(args.output_dir)
        for name, path in paths.items():
            print(f"{name}: {hashlib.sha256(path.read_bytes()).hexdigest()}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())