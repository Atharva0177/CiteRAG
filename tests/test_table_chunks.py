"""P2-T02: table chunking tests (D-F05: one chunk; >1,200 tokens split by rows
with the header repeated in every part; sanitized HTML + flattened row-wise
text must agree; row integrity never violated).

Offline and deterministic; whitespace token proxy consistent with P2-T01.
"""

from __future__ import annotations

import re

from packages.chunking.models import ParsedBlock
from packages.chunking.tables import chunk_table, parse_table

MAX_TABLE_TOKENS = 1200


def make_block(block_id: int, text: str, *, html: str | None = None, class_: str = "Table") -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=1,
        page_no=1,
        order_idx=0,
        class_=class_,
        text=text,
        html=html,
        bbox_norm=[0.0, 0.0, 1.0, 1.0],
        bbox_px=[0, 0, 100, 100],
        bbox_pdf=[0, 0, 100, 100],
    )


def latex_table(header: list[str], rows: list[list[str]]) -> str:
    cols = "c" * len(header)
    lines = [f"\\begin{{tabular}}{{{cols}}}"]
    if header:
        lines.append(" & ".join(f"\\thead{{{c}}}" for c in header) + "\\\\")
    for row in rows:
        lines.append(" & ".join(row) + "\\\\")
    lines.append("\\end{tabular}")
    return "\n".join(lines)


def md_table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def html_table(header: list[str], rows: list[list[str]]) -> str:
    parts = ["<table>"]
    if header:
        parts.append("<thead><tr>" + "".join(f"<th>{c}</th>" for c in header) + "</tr></thead>")
    parts.append("<tbody>")
    for row in rows:
        parts.append("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def cells_from_html(html: str) -> list[list[str]]:
    """Independent reader: extract cell text per row from stored HTML."""
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        rows.append(cells)
    return rows


# --- parsing observed formats ----------------------------------------------


def test_parses_latex_tabular_with_thead_header():
    # Exact format observed in P1-T07 mixed_dense fixture.
    rows = [["Throughput", "150 pages/min", "OK"], ["Accuracy", "98.5\\%", "OK"]]
    text = latex_table(["Metric", "Value", "Status"], rows)
    table = parse_table(make_block(1, text))
    assert table.header == ["Metric", "Value", "Status"]
    assert table.rows == [["Throughput", "150 pages/min", "OK"], ["Accuracy", "98.5%", "OK"]]
    assert table.source_format == "latex"


def test_parses_markdown_pipe_table():
    text = md_table(["category", "value"], [["digital", "70"], ["scanned", "45"]])
    table = parse_table(make_block(1, text))
    assert table.header == ["category", "value"]
    assert table.rows == [["digital", "70"], ["scanned", "45"]]
    assert table.source_format == "markdown"


def test_parses_html_table_from_html_field_preferred_over_text():
    block = make_block(1, "ignored text", html=html_table(["A", "B"], [["1", "2"], ["3", "4"]]))
    table = parse_table(block)
    assert table.source_format == "html"
    assert table.header == ["A", "B"]
    assert table.rows == [["1", "2"], ["3", "4"]]


def test_wide_table_keeps_all_columns_and_rows():
    header = [f"c{i}" for i in range(10)]
    rows = [[f"r{r}c{c}" for c in range(10)] for r in range(5)]
    table = parse_table(make_block(1, latex_table(header, rows)))
    assert table.header == header
    assert table.rows == rows


def test_multilingual_cells_preserved():
    text = md_table(["मापदंड", "value"], [["गति", "70"], ["वेग", "45"], ["गती", "30"]])
    table = parse_table(make_block(1, text))
    assert table.rows[0] == ["गति", "70"]
    result = chunk_table(make_block(1, text))
    assert "गति" in result.parts[0].flat_text
    assert "गती" in result.parts[0].html


# --- one chunk below threshold ----------------------------------------------


def test_small_table_is_single_part():
    text = latex_table(["Metric", "Value"], [["Throughput", "150"], ["Accuracy", "98.5"]])
    result = chunk_table(make_block(1, text))
    assert result.split is False
    assert len(result.parts) == 1
    part = result.parts[0]
    assert part.part_index == 0
    assert part.total_parts == 1
    assert part.continues_from is None
    assert part.flat_text.startswith("Metric | Value")
    assert "Throughput | 150" in part.flat_text


def test_threshold_boundary_exactly_max_tokens_stays_single_part():
    # Two-column single-word cells: flat tokens = header(3) + 3 per row.
    # 399 rows -> 3 + 1197 = 1200 exactly -> no split.
    rows = [[f"r{i}a", f"r{i}b"] for i in range(399)]
    text = md_table(["A", "B"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert result.token_count == MAX_TABLE_TOKENS
    assert len(result.parts) == 1
    assert result.split is False


def test_threshold_boundary_one_token_over_splits():
    rows = [[f"r{i}a", f"r{i}b"] for i in range(400)]  # 3 + 1200 = 1203 > 1200
    text = md_table(["A", "B"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert len(result.parts) >= 2
    assert result.split is True


# --- row splitting above threshold -------------------------------------------


def test_split_repeats_header_in_every_part():
    rows = [[f"r{i}a", f"r{i}b"] for i in range(400)]
    text = md_table(["A", "B"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert len(result.parts) >= 2
    for part in result.parts:
        assert part.flat_text.startswith("A | B")
        assert part.header == ["A", "B"]
        assert "<th>A</th>" in part.html and "<th>B</th>" in part.html
        assert part.token_count <= MAX_TABLE_TOKENS


def test_split_preserves_row_order_and_integrity():
    rows = [
        [f"row{i}", " ".join(f"x{j}" for j in range(4)), " ".join(f"y{j}" for j in range(4))]
        for i in range(200)
    ]
    text = md_table(["idx", "left", "right"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert len(result.parts) >= 2
    concatenated = [row for part in result.parts for row in part.rows]
    assert concatenated == rows  # every row present, in order, unaltered


def test_split_continuation_chain():
    rows = [[f"r{i}a", f"r{i}b"] for i in range(800)]
    text = md_table(["A", "B"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert len(result.parts) >= 2
    block = make_block(7, text)
    result = chunk_table(block)
    assert len(result.parts) >= 2
    assert result.parts[0].continues_from is None
    for prev, nxt in zip(result.parts, result.parts[1:], strict=False):
        assert nxt.continues_from == f"table-part-7-{prev.part_index}"
        assert nxt.part_index == prev.part_index + 1


def test_oversized_single_row_never_split_inside():
    huge_row = ["w" * 3] * 1 + [" ".join(f"t{i}" for i in range(1300))]
    text = md_table(["A", "B"], [huge_row])
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    assert len(result.parts) == 1  # row integrity wins over the cap
    assert " ".join(f"t{i}" for i in range(1300)) in result.parts[0].flat_text
    assert result.parts[0].token_count > MAX_TABLE_TOKENS


# --- sanitization / malformed html -------------------------------------------


def test_malformed_html_sanitized_and_rows_still_extracted():
    messy = (
        "<table><tr><th>A</th><th>B</th></tr>"
        "<tr><td>1</td><td>2</td></tr>"
        "<script>alert('xss')</script>"
        "<tr><td>3<td>4"  # unclosed tags
        "</table>"
    )
    block = make_block(1, "", html=messy)
    table = parse_table(block)
    assert table.rows == [["1", "2"], ["3", "4"]]
    result = chunk_table(block)
    html = result.parts[0].html
    assert "<script" not in html.lower()
    assert "alert" not in html


def test_event_handler_attributes_never_survive():
    messy = '<table onclick="steal()" tr><td onmouseover="x">1</td></table>'
    block = make_block(1, "", html=messy)
    result = chunk_table(block)
    assert "onclick" not in result.parts[0].html
    assert "onmouseover" not in result.parts[0].html


# --- stored html agrees with flat text ---------------------------------------


def test_stored_html_and_flat_text_agree():
    rows = [[f"r{i}a", f"r{i}b"] for i in range(400)]
    text = md_table(["A", "B"], rows)
    result = chunk_table(make_block(1, text), max_tokens=MAX_TABLE_TOKENS)
    for part in result.parts:
        html_rows = cells_from_html(part.html)
        flat_rows = [line.split(" | ") for line in part.flat_text.split("\n")]
        assert html_rows == flat_rows


# --- provenance ----------------------------------------------------------------


def test_parts_carry_block_provenance():
    text = md_table(["A", "B"], [[f"r{i}a", f"r{i}b"] for i in range(400)])
    block = make_block(7, text)
    result = chunk_table(block)
    for part in result.parts:
        assert part.block.block_id == 7
        assert part.block.page_no == 1
        assert part.block.bbox_pdf == [0, 0, 100, 100]


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-v"]))