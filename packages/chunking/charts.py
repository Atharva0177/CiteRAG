"""P2-T02: chart chunking (D-F05: a chart block becomes one chunk from its
extracted data and caption, retaining meaningful labels/values).

Observed P1-T07 format: ``<chart type="...">`` wrapper containing an optional
``bind:`` line and a markdown data table. The chunk keeps the chart type, bind
expression, any caption text outside the wrapper, flattened row-wise data text,
and the extracted label/value columns. Charts without a data table still yield
one chunk, flagged ``empty`` — never dropped, never invented.

Token counting uses the P2-T01 whitespace proxy; P2-T04 swaps in the real
tokenizer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from packages.chunking.models import ParsedBlock

_CHART_TAG = re.compile(r"<chart(?P<attrs>[^>]*)>(?P<body>.*?)(?:</chart>|$)", re.S)
_CHART_TYPE = re.compile(r"type\s*=\s*[\"']([^\"']+)[\"']")
_MD_SEPARATOR = re.compile(r"^:?-{3,}:?$")


def _token_count(text: str) -> int:
    """Whitespace token proxy (P2-T04 replaces with the real tokenizer)."""
    return len(text.split())


@dataclass(frozen=True)
class ChartChunk:
    block: ParsedBlock
    chart_type: str | None
    caption: str | None
    bind: str | None
    data_text: str
    text: str
    labels: list[str]
    values: list[str]
    token_count: int
    empty: bool


def _parse_markdown_table(lines: list[str]) -> tuple[list[str] | None, list[list[str]]]:
    parsed: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(_MD_SEPARATOR.match(c) for c in cells):
            continue
        parsed.append(cells)
    if not parsed:
        return None, []
    return parsed[0], parsed[1:]


def chunk_chart(block: ParsedBlock) -> ChartChunk:
    """One chunk per chart block from its extracted data and caption."""
    text = block.text or ""
    match = _CHART_TAG.search(text)
    caption: str | None = None
    chart_type: str | None = None
    bind: str | None = None
    data_lines: list[str] = []

    if match:
        before = text[: match.start()].strip()
        caption = before or None
        attrs = match.group("attrs")
        type_match = _CHART_TYPE.search(attrs)
        chart_type = type_match.group(1) if type_match else None
        body_lines = match.group("body").splitlines()
        for line in body_lines:
            stripped = line.strip()
            if stripped.startswith("bind:"):
                bind = stripped[len("bind:") :].strip()
            else:
                data_lines.append(stripped)
    else:
        # No wrapper: treat non-empty text as an unstructured caption.
        caption = text.strip() or None

    header, rows = _parse_markdown_table(data_lines)
    table_lines = ([header] if header else []) + rows
    data_text = "\n".join(" | ".join(cells) for cells in table_lines)

    labels = [row[0] for row in rows if row]
    values = [row[1] for row in rows if len(row) > 1]

    composed = [part for part in (caption, bind and f"bind: {bind}", data_text) if part]
    composed_text = "\n\n".join(composed)

    return ChartChunk(
        block=block,
        chart_type=chart_type,
        caption=caption,
        bind=bind,
        data_text=data_text,
        text=composed_text,
        labels=labels,
        values=values,
        token_count=_token_count(composed_text),
        empty=not rows,
    )