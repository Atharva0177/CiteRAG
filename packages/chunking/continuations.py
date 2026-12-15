"""P2-T03: conservative cross-page continuation links (D-F05).

The parser does not infer continuation; this module applies layout/text
evidence only, and only links when supported:

- Paragraph continuation: adjacent content blocks ``A`` (page ``N``) and
  ``B`` (page ``N + 1``) link ``B.continues_from = A`` when ``A`` ends
  mid-sentence (no terminal punctuation). Same-page pairs (multi-column
  layouts) never link; a page-number reset (``page_no`` not exactly +1)
  never links, so documents are never crossed.
- Headings (``Section-header``/``Title``) break every chain: content after a
  heading never continues from content before it.
- Page furniture (``Page-header``/``Page-footer``/``PageNumber``) between the
  pair is ignored — it does not block an evidenced link.
- Table continuation: only ``Table`` → ``Table`` across the page break, and
  only when the parsed column count matches (same repeated header shape).
  ``Table`` → ``Text`` never links.
- Each block receives at most one ``continues_from``; targets are strictly
  earlier in document order, so the graph is directed, local, and acyclic.

Every link carries an ``evidence`` string naming the pages and the rule that
fired, giving actionable diagnostics for bad links (P2-T03 acceptance).
"""

from __future__ import annotations

from dataclasses import dataclass

from packages.chunking.models import ParsedBlock
from packages.chunking.tables import parse_table

HEADING_CLASSES = frozenset({"Section-header", "Title"})
FURNITURE_CLASSES = frozenset({"Page-header", "Page-footer", "PageNumber"})
CONTENT_CLASSES = frozenset({"Text", "Table"})
# Terminal punctuation including the Devanagari danda and ellipsis.
TERMINAL_PUNCTUATION = frozenset(".!?।…")


@dataclass(frozen=True)
class ContinuationLink:
    """One evidenced continuation: ``block_id`` continues from ``continues_from``."""

    block_id: int
    continues_from: int
    evidence: str


def _ends_mid_sentence(text: str) -> bool:
    stripped = text.rstrip()
    if not stripped:
        return False
    return stripped[-1] not in TERMINAL_PUNCTUATION


def _table_columns(block: ParsedBlock) -> int | None:
    """Parsed column count for a table block, or None when unparseable."""
    try:
        parsed = parse_table(block)
    except ValueError:
        return None
    if parsed.header:
        return len(parsed.header)
    if parsed.rows:
        return len(parsed.rows[0])
    return None


def _try_link(prev: ParsedBlock, block: ParsedBlock) -> ContinuationLink | None:
    if prev.class_ == "Table":
        if block.class_ != "Table":
            return None
        prev_cols = _table_columns(prev)
        block_cols = _table_columns(block)
        if prev_cols is None or prev_cols != block_cols:
            return None
        return ContinuationLink(
            block_id=block.block_id,
            continues_from=prev.block_id,
            evidence=(
                f"table shape match ({prev_cols} cols) across pages "
                f"{prev.page_no}->{block.page_no}"
            ),
        )
    if prev.class_ == "Text" and block.class_ == "Text" and _ends_mid_sentence(prev.text):
        tail = prev.text.rstrip()[-24:]
        return ContinuationLink(
            block_id=block.block_id,
            continues_from=prev.block_id,
            evidence=(
                f"pages {prev.page_no}->{block.page_no}: block {prev.block_id} "
                f"ends mid-sentence ('...{tail}')"
            ),
        )
    return None


def find_continuations(blocks: list[ParsedBlock]) -> list[ContinuationLink]:
    """Find evidenced cross-page continuation links over one document's blocks.

    ``blocks`` must be in document order and belong to a single document.
    Deterministic: same input produces an identical, ordered list.
    """
    links: list[ContinuationLink] = []
    linked: set[int] = set()
    prev_content: ParsedBlock | None = None

    for block in blocks:
        if block.class_ in HEADING_CLASSES:
            # A new heading breaks every chain.
            prev_content = None
            continue
        if block.class_ in FURNITURE_CLASSES:
            # Page furniture between pages neither creates nor blocks links.
            continue
        if block.class_ not in CONTENT_CLASSES:
            # Unknown classes: conservative — never link them.
            continue
        if prev_content is not None and block.block_id not in linked:
            if block.page_no == prev_content.page_no + 1:
                link = _try_link(prev_content, block)
                if link is not None:
                    links.append(link)
                    linked.add(block.block_id)
        prev_content = block

    return links