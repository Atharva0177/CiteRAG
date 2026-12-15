"""Generate proof/P2/table_examples/ for P2-T02 (D-F05 evidence).

Runs the table/chart chunkers over representative examples — including the
verbatim P1-T07 mixed_dense LaTeX table and chart formats — and writes one
JSON file per example with input block and chunked output. Deterministic,
offline; whitespace token proxy per P2-T01.
"""

from __future__ import annotations

import json
from pathlib import Path

from packages.chunking.charts import chunk_chart
from packages.chunking.models import ParsedBlock
from packages.chunking.tables import chunk_table, parse_table

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "proof" / "P2" / "table_examples"

# Verbatim Table block text from proof/P1/parse_mixed_dense.json (postprocessed).
MIXED_DENSE_TABLE = (
    "\\begin{tabular}{ccc}\n"
    "\\thead{Metric} & \\thead{Value} & \\thead{Status}\\\\\n"
    "Throughput & 150 pages/min & OK\\\\\n"
    "Accuracy & 98.5\\% & OK\\\\\n"
    "\\end{tabular}"
)
# Verbatim Chart block text from proof/P1/parse_chart_bar.json (postprocessed).
CHART_BAR = (
    '<chart type="bar">\nbind: value ;  ; y\n\n| category | value |\n'
    "| --- | --- |\n| digital | 70 |\n| scanned | 45 |\n"
    "| table | 25 |\n| mixed | 95 |\n</chart>"
)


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


def md_table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def table_example(name: str, block: ParsedBlock) -> dict:
    table = parse_table(block)
    chunk = chunk_table(block)
    return {
        "kind": "table",
        "name": name,
        "input": {"class": block.class_, "text": block.text, "html": block.html},
        "parsed": {"format": table.source_format, "header": table.header, "row_count": len(table.rows)},
        "output": {
            "token_count": chunk.token_count,
            "split": chunk.split,
            "parts": [
                {
                    "part_id": p.part_id,
                    "part_index": p.part_index,
                    "total_parts": p.total_parts,
                    "token_count": p.token_count,
                    "continues_from": p.continues_from,
                    "header_repeated": p.header == table.header and p.header is not None,
                    "flat_text_preview": p.flat_text[:160],
                    "html_preview": p.html[:240],
                }
                for p in chunk.parts
            ],
        },
    }


def chart_example(name: str, block: ParsedBlock) -> dict:
    chunk = chunk_chart(block)
    return {
        "kind": "chart",
        "name": name,
        "input": {"class": block.class_, "text": block.text},
        "output": {
            "chart_type": chunk.chart_type,
            "caption": chunk.caption,
            "bind": chunk.bind,
            "labels": chunk.labels,
            "values": chunk.values,
            "empty": chunk.empty,
            "token_count": chunk.token_count,
            "text_preview": chunk.text[:200],
        },
    }


def main() -> None:
    wide_header = [f"c{i}" for i in range(10)]
    wide_rows = [[f"r{r}c{c}" for c in range(10)] for r in range(5)]
    long_rows = [[f"r{i}a", f"r{i}b"] for i in range(400)]
    split_rows = [
        [f"row{i}", " ".join(f"x{j}" for j in range(4)), " ".join(f"y{j}" for j in range(4))] for i in range(200)
    ]
    html_input = (
        "<table><thead><tr><th>Quarter</th><th>Revenue</th></tr></thead>"
        "<tbody><tr><td>Q1</td><td>10</td></tr><tr><td>Q2</td><td>20</td></tr></tbody></table>"
    )
    messy_html = (
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr>"
        "<script>alert('xss')</script><tr><td>3<td>4</table>"
    )

    examples = [
        table_example("01_mixed_dense_latex_p1_evidence", make_block(1, MIXED_DENSE_TABLE)),
        table_example("02_wide_10col", make_block(2, md_table(wide_header, wide_rows))),
        table_example(
            "03_boundary_exact_1200",
            make_block(3, md_table(["A", "B"], [[f"r{i}a", f"r{i}b"] for i in range(399)])),
        ),
        table_example("04_split_header_repeated", make_block(4, md_table(["A", "B"], long_rows))),
        table_example("05_split_multicol", make_block(5, md_table(["idx", "left", "right"], split_rows))),
        table_example(
            "06_multilingual",
            make_block(6, md_table(["मापदंड", "value"], [["गति", "70"], ["वेग", "45"], ["गती", "30"]])),
        ),
        table_example("07_html_input", make_block(7, "", html=html_input)),
        table_example("08_malformed_html_sanitized", make_block(8, "", html=messy_html)),
        chart_example("09_chart_bar_p1_evidence", make_block(9, CHART_BAR, class_="Chart")),
        chart_example(
            "10_chart_empty",
            make_block(10, '<chart type="line">\nvisual only, no data table\n</chart>', class_="Chart"),
        ),
    ]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for example in examples:
        path = OUT_DIR / f"{example['name']}.json"
        path.write_text(json.dumps(example, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(examples)} examples to {OUT_DIR}")


if __name__ == "__main__":
    main()