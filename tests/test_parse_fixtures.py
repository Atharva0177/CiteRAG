import hashlib
import json
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "parse"


def manifest_samples():
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    return {sample["id"]: sample for sample in manifest["samples"]}


def open_sample(sample):
    return pymupdf.open(FIXTURES / sample["file"])


def test_parser_rendering_dependencies_are_pinned_in_both_environments():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    parser_requirements = (ROOT / "apps" / "parse_service" / "requirements.txt").read_text(encoding="utf-8")
    parser_constraints = (ROOT / "apps" / "parse_service" / "constraints.txt").read_text(encoding="utf-8")

    assert "PyMuPDF==2.1" in project
    assert "Pillow==13.0.0" in project
    assert "PyMuPDF==2.1" in parser_requirements
    assert "PyMuPDF==2.1" in parser_constraints
    assert "flatbuffers==25.12.19" in parser_constraints
    assert "onnxruntime==1.32.0" in parser_constraints
    assert "pymupdf-layout==2.1" in parser_constraints
    assert "pymupdf4llm==2.1" in parser_constraints
    assert "Pillow==12.2.0" in parser_requirements
    assert "pillow==12.2.0" in parser_constraints


def test_manifest_covers_exact_samples_and_matches_committed_pdf_hashes():
    samples = manifest_samples()

    assert set(samples) == {"digital", "scanned", "table"}
    for sample in samples.values():
        source = FIXTURES / sample["file"]
        assert sample["page_number"] == 1
        assert hashlib.sha256(source.read_bytes()).hexdigest() == sample["sha256"]
        assert sample["expected_text"]
        assert sample["source_regions"]


@pytest.mark.parametrize("sample_id", ["digital", "table"])
def test_born_digital_samples_have_expected_extractable_text(sample_id):
    sample = manifest_samples()[sample_id]

    with open_sample(sample) as document:
        assert len(document) == 1
        text = document[0].get_text()

    for expected in sample["expected_text"]:
        assert expected in text


def test_scanned_sample_is_image_only_without_text_layer():
    sample = manifest_samples()["scanned"]

    with open_sample(sample) as document:
        page = document[0]
        assert len(document) == 1
        assert page.get_text().strip() == ""
        assert len(page.get_images(full=True)) == 1
        image_info = page.get_image_info(hashes=True)
        assert len(image_info) == 1
        assert image_info[0]["width"] >= 1275
        assert image_info[0]["height"] >= 1650


def test_table_sample_contains_complete_populated_grid():
    sample = manifest_samples()["table"]
    expected_rows = sample["source_facts"]["table_rows"]

    with open_sample(sample) as document:
        tables = document[0].find_tables().tables

    assert len(tables) == 1
    assert tables[0].extract() == expected_rows
    assert len(expected_rows) == 5
    assert {len(row) for row in expected_rows} == {4}
    assert all(cell for row in expected_rows for cell in row)


def test_manifest_regions_are_inside_source_pages():
    for sample in manifest_samples().values():
        with open_sample(sample) as document:
            page_rect = document[0].rect
            for region in sample["source_regions"]:
                left, top, right, bottom = region["bbox_pdf"]
                assert 0 <= left < right <= page_rect.width
                assert 0 <= top < bottom <= page_rect.height
                assert region["kind"] in {"heading", "body", "table"}
