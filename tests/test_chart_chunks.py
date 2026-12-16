"""P2-T02: chart chunking tests (D-F05: one chunk per chart block from its
extracted data and caption, retaining meaningful labels/values).

Formats follow P1-T07 observations: `<chart type="...">` wrapper, optional
`bind:` line, markdown data table. Offline and deterministic.
"""

from __future__ import annotations

from packages.chunking.charts import chunk_chart
from packages.chunking.models import ParsedBlock

# Verbatim shape from proof/P1/parse_chart_bar.json (postprocessed block text).
CHART_BAR = (
    '<chart type="bar">\nbind: value ;  ; y\n\n| category | value |\n'
    "| --- | --- |\n| digital | 70 |\n| scanned | 45 |\n"
    "| table | 25 |\n| mixed | 95 |\n</chart>"
)
CHART_LINE = (
    '<chart type="line">\nbind: year ; revenue\n\n| year | revenue |\n'
    "| --- | --- |\n| 2024 | 10 |\n| 2025 | 20 |\n</chart>"
)


def make_block(block_id: int, text: str, *, class_: str = "Chart") -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=1,
        page_no=1,
        order_idx=0,
        class_=class_,
        text=text,
        html=None,
        bbox_norm=[0.0, 0.0, 1.0, 1.0],
        bbox_px=[0, 0, 100, 100],
        bbox_pdf=[0, 0, 100, 100],
    )


# --- extraction ---------------------------------------------------------------


def test_bar_chart_one_chunk_with_type_labels_values():
    chunk = chunk_chart(make_block(1, CHART_BAR))
    assert chunk.chart_type == "bar"
    assert chunk.labels == ["digital", "scanned", "table", "mixed"]
    assert chunk.values == ["70", "45", "25", "95"]
    assert chunk.empty is False
    assert chunk.token_count == len(chunk.text.split())


def test_bind_line_retained():
    chunk = chunk_chart(make_block(1, CHART_BAR))
    assert chunk.bind == "value ;  ; y"
    assert "bind: value" in chunk.text


def test_line_chart_with_bind():
    chunk = chunk_chart(make_block(2, CHART_LINE))
    assert chunk.chart_type == "line"
    assert chunk.bind == "year ; revenue"
    assert chunk.labels == ["2024", "2025"]
    assert chunk.values == ["10", "20"]


def test_flat_data_text_is_row_wise():
    chunk = chunk_chart(make_block(1, CHART_BAR))
    lines = chunk.data_text.split("\n")
    assert lines[0] == "category | value"
    assert "digital | 70" in lines
    assert "mixed | 95" in lines


def test_caption_outside_chart_tag_retained():
    text = "Figure 1: Quarterly throughput by source.\n\n" + CHART_BAR
    chunk = chunk_chart(make_block(1, text))
    assert chunk.caption == "Figure 1: Quarterly throughput by source."
    assert chunk.text.startswith("Figure 1:")
    assert "digital | 70" in chunk.text


def test_chart_without_type_attribute_still_chunks():
    text = '<chart>\n| a | b |\n| --- | --- |\n| 1 | 2 |\n</chart>'
    chunk = chunk_chart(make_block(1, text))
    assert chunk.chart_type is None
    assert chunk.empty is False
    assert chunk.labels == ["1"]


def test_multilingual_labels_and_values_preserved():
    text = '<chart type="bar">\n| श्रेणी | मूल्य |\n| --- | --- |\n| गति | 70 |\n| वेग | 45 |\n</chart>'
    chunk = chunk_chart(make_block(1, text))
    assert chunk.labels == ["गति", "वेग"]
    assert chunk.values == ["70", "45"]


# --- empty / malformed charts ---------------------------------------------------


def test_empty_chart_yields_flagged_chunk_not_crash():
    chunk = chunk_chart(make_block(1, "<chart type=\"bar\">\n</chart>"))
    assert chunk.empty is True
    assert chunk.labels == []
    assert chunk.values == []
    assert chunk.data_text == ""
    assert chunk.token_count == 0


def test_chart_without_data_table_flagged_empty():
    chunk = chunk_chart(make_block(1, '<chart type="line">visual only</chart>'))
    assert chunk.empty is True


def test_caption_only_chart_keeps_caption():
    chunk = chunk_chart(make_block(1, "Chart of nothing.\n<chart type=\"bar\"></chart>"))
    assert chunk.caption == "Chart of nothing."
    assert chunk.empty is True  # no data rows
    assert "Chart of nothing." in chunk.text


# --- determinism ------------------------------------------------------------------


def test_chart_chunking_is_deterministic():
    block = make_block(1, CHART_BAR)
    a = chunk_chart(block)
    b = chunk_chart(block)
    assert a == b


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-v"]))