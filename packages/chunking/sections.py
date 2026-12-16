"""P2-T03: section paths for embedding-only prefixing (D-F05).

Derives a section path per block from the observed heading structure
(``Section-header`` / ``Title`` classes; D-P1-01 inventory) and exposes it via
:func:`apply_section_paths`, which prepends the path to ``Chunk.embed_text``
only. Displayed ``text``, raw blocks, and quotes are never modified.

Path rules (conservative, evidence-based):

- Markdown bold decoration (``**…**``) is stripped from headings.
- A heading with a numbered prefix (``3``, ``3.2``, …) sits at level
  ``dots + 1`` and replaces shallower-or-equal siblings on the stack, so
  ``Report > 3 Risks > 3.2 Credit`` nests correctly and ``4 Methods``
  replaces ``3.2 Credit``.
- An unnumbered heading sits at level 0 (the document root slot); a second
  unnumbered heading replaces the first. Observed P1 evidence contains a
  single unnumbered heading per document, so nesting multiple unnumbered
  headings is not invented here.
- Documents without any heading fall back to an empty path; ``embed_text``
  then equals ``text`` unchanged.
"""

from __future__ import annotations

import re
from dataclasses import replace

from packages.chunking.models import Chunk, ParsedBlock

HEADING_CLASSES = frozenset({"Section-header", "Title"})
_NUMBERED_PREFIX = re.compile(r"^(\d+(?:\.\d+)*)\s")


def clean_heading(text: str) -> str:
    """Strip surrounding markdown bold decoration and whitespace."""
    t = text.strip()
    while len(t) > 4 and t.startswith("**") and t.endswith("**"):
        t = t[2:-2].strip()
    return t


def _heading_level(title: str, stack: list[tuple[int, str]]) -> int:
    match = _NUMBERED_PREFIX.match(title)
    if match:
        return match.group(1).count(".") + 1
    # Unnumbered: document-root slot; only meaningful at the top.
    return 0


def section_paths(blocks: list[ParsedBlock]) -> dict[int, str]:
    """Map every block id to its ``" > "``-joined section path ("" when none).

    ``blocks`` must be in document order (increasing ``order_idx``). A heading
    block's own path includes the heading itself.
    """
    stack: list[tuple[int, str]] = []
    paths: dict[int, str] = {}
    for block in blocks:
        if block.class_ in HEADING_CLASSES:
            title = clean_heading(block.text)
            level = _heading_level(title, stack)
            stack = stack[:level] + [(level, title)]
        path = " > ".join(title for _, title in stack)
        paths[block.block_id] = path
    return paths


def apply_section_paths(chunks: list[Chunk], blocks: list[ParsedBlock]) -> list[Chunk]:
    """Return chunks with ``embed_text`` = section path + display text.

    The section path of a chunk is taken from its first source block. When no
    path applies, ``embed_text`` equals ``text``. Displayed ``text`` is never
    modified (D-F05: embedding-only prefix).
    """
    paths = section_paths(blocks)
    out: list[Chunk] = []
    for chunk in chunks:
        path = paths.get(chunk.block_ids[0], "") if chunk.block_ids else ""
        # Title is indexable, so a chunk can already begin with its own
        # section path; never prefix a duplicate.
        if path and not chunk.text.startswith(path):
            embed_text = f"{path}\n\n{chunk.text}"
        else:
            embed_text = chunk.text
        out.append(replace(chunk, embed_text=embed_text))
    return out