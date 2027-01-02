"""--collections flag on reembed_local: default unchanged, override honored."""
from __future__ import annotations

from scripts import reembed_local as mod


def test_default_collections_unchanged():
    assert mod.COLLECTIONS == ("citterag_chunks", "citerag_gold_chunks")


def test_parse_collections_flag_overrides():
    argv = ["--apply", "--collections", "citerag_gold_chunks"]
    parsed = mod._parse_args(argv)
    assert parsed.collections == ["citerag_gold_chunks"]


def test_parse_collections_flag_defaults_to_none():
    parsed = mod._parse_args(["--apply"])
    assert parsed.collections is None