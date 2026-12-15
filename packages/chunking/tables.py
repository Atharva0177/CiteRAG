"""P2-T02: table chunking (D-F05: a table is one chunk; above 1,200 tokens it
splits only by rows with the header repeated in every part).

Accepts the formats observed from Nemotron-3.5-Parse (P1-T07): LaTeX tabular
(``\\begin{tabular}`` with ``\\thead`` header cells), markdown pipe tables, and
HTML tables from the block ``html`` field (preferred when present). Emits, per
part: sanitized rebuild-ready HTML, flattened row-wise text for embedding and
lexical search, ordered rows, and provenance (source block, page, bbox) plus a
continuation chain (``continues_from``).

HTML is always reconstructed from parsed cells with escaping, so input
scripts, event handlers, and malformed markup cannot survive. Row integrity is
absolute: a single row is never split, even when it alone exceeds the cap.

Token counting uses the P2-T01 whitespace proxy; P2-T04 swaps in the real
tokenizer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser

from packages.chunking.models import ParsedBlock

TABLE_MAX_TOKENS = 1200

_LATEX_BEGIN = re.compile(r"\\begin\{tabular\}(\{[^}]*\})?")
_LATEX_END = re.compile(r"\\end\{tabular\}")
_LATEX_HEAD = re.compile(r"^\\thead\{(.*)\}$")
_MD_ROW = re.compile(r"^\s*\|.*\|\s*$", re.M)
_MD_SEPARATOR = re.compile(r"^:?-{3,}:?$")


def _token_count(text: str) -> int:
    """Whitespace token proxy (P2-T04 replaces with the real tokenizer)."""
    return len(text.split())


@dataclass(frozen=True)
class ParsedTable:
    header: list[str] | None
    rows: list[list[str]]
    source_format: str  # "latex" | "markdown" | "html"


@dataclass(frozen=True)
class TablePart:
    part_id: str
    part_index: int
    total_parts: int
    token_count: int
    flat_text: str
    html: str
    rows: list[list[str]]
    header: list[str] | None
    continues_from: str | None
    block: ParsedBlock


@dataclass(frozen=True)
class TableChunk:
    block: ParsedBlock
    parts: list[TablePart]
    token_count: int
    split: bool


def _unescape_latex(cell: str) -> str:
    for esc, plain in (("\\%", "%"), ("\\&", "&"), ("\\$", "$"), ("\\#", "#")):
        cell = cell.replace(esc, plain)
    return cell


def _parse_latex(text: str) -> ParsedTable:
    body = _LATEX_END.sub("", _LATEX_BEGIN.sub("", text))
    lines = [ln.strip() for ln in body.split("\\\\")]
    lines = [ln for ln in lines if ln]
    parsed_rows: list[tuple[list[str], bool]] = []
    for line in lines:
        cells = [_unescape_latex(c.strip()) for c in line.split("&")]
        heads = [_LATEX_HEAD.match(c) for c in cells]
        if heads and all(heads):
            parsed_rows.append(([m.group(1) for m in heads if m], True))
        else:
            stripped = []
            for cell, head in zip(cells, heads, strict=False):
                stripped.append(head.group(1) if head else cell)
            parsed_rows.append((stripped, False))
    header: list[str] | None = None
    rows: list[list[str]] = []
    if parsed_rows and parsed_rows[0][1]:
        header = parsed_rows[0][0]
        parsed_rows = parsed_rows[1:]
    for cells, _ in parsed_rows:
        rows.append(cells)
    return ParsedTable(header=header, rows=rows, source_format="latex")


def _parse_markdown(text: str) -> ParsedTable:
    lines = [ln.strip() for ln in text.splitlines() if _MD_ROW.match(ln)]
    parsed: list[list[str]] = []
    for line in lines:
        inner = line.strip("|")
        cells = [c.strip() for c in inner.split("|")]
        if all(_MD_SEPARATOR.match(c) for c in cells):
            continue  # alignment separator
        parsed.append(cells)
    header = parsed[0] if parsed else None
    rows = parsed[1:] if parsed else []
    return ParsedTable(header=header, rows=rows, source_format="markdown")


class _TableHTMLParser(HTMLParser):
    """Lenient table reader: collects header/body rows, drops script/style."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[list[str]]] = []  # list of [is_header, cells]
        self._row: list[list[str]] | None = None
        self._cell: list[str] | None = None
        self._cell_is_header = False
        self._skip = 0

    def _flush_cell(self) -> None:
        if self._cell is not None and self._row is not None:
            text = "".join(self._cell).strip()
            self._row.append([self._cell_is_header, text])
        self._cell = None

    def _flush_row(self) -> None:
        self._flush_cell()
        if self._row is not None:
            self.rows.append(self._row)
        self._row = None

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in ("script", "style"):
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "tr":
            self._flush_row()
            self._row = []
        elif tag in ("td", "th"):
            if self._row is None:
                self._row = []  # implicit row (malformed markup)
            self._flush_cell()
            self._cell = []
            self._cell_is_header = tag == "th"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in ("td", "th"):
            self._flush_cell()
        elif tag in ("tr", "table"):
            self._flush_row()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._cell is not None:
            self._cell.append(data)

    def close(self) -> None:
        super().close()
        self._flush_row()


def _parse_html(html: str) -> ParsedTable:
    parser = _TableHTMLParser()
    parser.feed(html)
    parser.close()
    header: list[str] | None = None
    rows: list[list[str]] = []
    for row in parser.rows:
        texts = [c for _, c in row]
        if not any(texts):
            continue
        is_header = any(h for h, _ in row)
        if is_header and header is None:
            header = texts
        else:
            rows.append(texts)
    return ParsedTable(header=header, rows=rows, source_format="html")


def parse_table(block: ParsedBlock) -> ParsedTable:
    """Parse a Table block's HTML (preferred) or text into header + rows."""
    if block.html and re.search(r"<table", block.html, re.I):
        return _parse_html(block.html)
    text = block.text or ""
    if "\\begin{tabular}" in text:
        return _parse_latex(text)
    if _MD_ROW.search(text):
        return _parse_markdown(text)
    raise ValueError(f"table block {block.block_id}: unrecognized table format")


def flat_text(header: list[str] | None, rows: list[list[str]]) -> str:
    lines = ([header] if header else []) + rows
    return "\n".join(" | ".join(cells) for cells in lines)


def render_html(header: list[str] | None, rows: list[list[str]]) -> str:
    """Reconstruct sanitized table HTML from parsed cells (escaping applied)."""
    out = ["<table>"]
    if header:
        out.append("<thead><tr>" + "".join(f"<th>{escape(c)}</th>" for c in header) + "</tr></thead>")
    out.append("<tbody>")
    for row in rows:
        out.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in row) + "</tr>")
    out.append("</tbody>")
    out.append("</table>")
    return "\n".join(out)


def chunk_table(block: ParsedBlock, max_tokens: int = TABLE_MAX_TOKENS) -> TableChunk:
    """One chunk per table; above ``max_tokens`` split by rows, header repeated."""
    table = parse_table(block)
    whole = flat_text(table.header, table.rows)
    total = _token_count(whole)

    if total <= max_tokens:
        parts = [
            TablePart(
                part_id=f"table-part-{block.block_id}-0",
                part_index=0,
                total_parts=1,
                token_count=total,
                flat_text=whole,
                html=render_html(table.header, table.rows),
                rows=list(table.rows),
                header=table.header,
                continues_from=None,
                block=block,
            )
        ]
        return TableChunk(block=block, parts=parts, token_count=total, split=False)

    header_tokens = _token_count(" | ".join(table.header)) if table.header else 0
    chunks_rows: list[list[list[str]]] = []
    current: list[list[str]] = []
    current_tokens = header_tokens
    for row in table.rows:
        row_tokens = _token_count(" | ".join(row))
        if current and current_tokens + row_tokens > max_tokens:
            chunks_rows.append(current)
            current = []
            current_tokens = header_tokens
        current.append(row)
        current_tokens += row_tokens
    if current:
        chunks_rows.append(current)

    total_parts = len(chunks_rows)
    parts: list[TablePart] = []
    for index, rows in enumerate(chunks_rows):
        part_flat = flat_text(table.header, rows)
        part_id = f"table-part-{block.block_id}-{index}"
        parts.append(
            TablePart(
                part_id=part_id,
                part_index=index,
                total_parts=total_parts,
                token_count=_token_count(part_flat),
                flat_text=part_flat,
                html=render_html(table.header, rows),
                rows=rows,
                header=table.header,
                continues_from=None if index == 0 else f"table-part-{block.block_id}-{index - 1}",
                block=block,
            )
        )
    return TableChunk(block=block, parts=parts, token_count=total, split=len(parts) > 1)