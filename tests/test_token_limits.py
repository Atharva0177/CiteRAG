"""P2-T04: tokenizer counting and measured embed-limit enforcement.

D-F05: count tokens with the embedding model's tokenizer when available,
otherwise a documented proxy; keep every chunk maximum below the input limit
measured in D-P0-04. D-P0-04 (resolved, P0-T08): binding observed limit is
65,536 characters per input; frozen safe maximum 60,000; batch ladder passed
through 32; pinned tokenizer available local-only; hosted delta 0.

No unknown maximum is assumed: the exact token ceiling (>=10241 observed)
and truncate=END behavior stay recorded unknowns, never enforcement values.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.chunking.block_chunker import chunk_blocks
from packages.chunking.limits import (
    ChunkLimits,
    check_batch,
    check_embed_input,
    load_limits,
    split_oversized_block,
)
from packages.chunking.models import ChunkingConfig, ParsedBlock
from packages.chunking.tokenizer import (
    PROXY_MARKER_OVERHEAD,
    WhitespaceProxyCounter,
    count_embed_input,
    get_counter,
    load_real_counter,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO_ROOT / "config" / "chunking.yaml"
TOKENIZER_ASSETS = REPO_ROOT / "storage" / "p0-t05-tokenizer"
HAS_REAL_TOKENIZER = TOKENIZER_ASSETS.is_dir()

requires_real_tokenizer = pytest.mark.skipif(
    not HAS_REAL_TOKENIZER,
    reason="pinned tokenizer assets not present (storage/ is gitignored; CI uses the proxy)",
)


def make_block(
    block_id: int,
    text: str,
    class_: str = "Text",
    page_no: int = 1,
    html: str | None = None,
) -> ParsedBlock:
    return ParsedBlock(
        block_id=block_id,
        page_id=1,
        page_no=page_no,
        order_idx=block_id,
        class_=class_,
        text=text,
        html=html,
        bbox_norm=[0.1, 0.1, 0.9, 0.9],
        bbox_px=[10.0, 10.0, 90.0, 90.0],
        bbox_pdf=[7.0, 7.0, 63.0, 63.0],
    )


class FakeCounter:
    """Deterministic test counter: fixed tokens per whitespace word."""

    kind = "fake"
    method_version = "fake-v1"

    def __init__(self, per_word: int = 1, overhead: int = 0) -> None:
        self.per_word = per_word
        self.overhead = overhead
        self.calls: list[tuple[str, str | None]] = []

    def raw_count(self, text: str) -> int:
        return len(text.split()) * self.per_word

    def templated_count(self, text: str, *, input_type: str) -> int:
        self.calls.append((text, input_type))
        return self.raw_count(text) + self.overhead


# ---------------------------------------------------------------------------
# Versioned config (no unknown maxima assumed)
# ---------------------------------------------------------------------------


def test_chunking_config_loads_versioned_limits():
    limits = load_limits(CONFIG_PATH)
    assert limits.schema_version >= 1
    assert limits.safe_max_chars_per_input == 60000
    assert limits.hard_char_cap_per_input == 65536
    assert limits.safe_max_chars_per_input < limits.hard_char_cap_per_input
    assert limits.batch_max_inputs == 32
    # D-F05 rev 2027-01-02: 800 -> 250 (chunk dilution evidence; spec
    # 2027-01-02-chunk-granularity-reingest-design.md)
    assert limits.chunk_max_tokens == 250
    assert limits.table_max_tokens == 1200
    assert limits.tokenizer_repository.startswith("nvidia/")
    assert len(limits.tokenizer_revision) == 40


def test_missing_config_raises_instead_of_guessing_defaults(tmp_path):
    with pytest.raises((FileNotFoundError, ValueError)):
        load_limits(tmp_path / "absent.yaml")


# ---------------------------------------------------------------------------
# Counting methods
# ---------------------------------------------------------------------------


def test_proxy_counter_is_versioned_whitespace_proxy():
    counter = WhitespaceProxyCounter()
    assert counter.kind == "proxy"
    assert counter.method_version == "whitespace-proxy-v1"
    assert counter.raw_count("a b  c\nd") == 4
    assert counter.templated_count("a b", input_type="passage") == 2 + PROXY_MARKER_OVERHEAD["passage"]


def test_proxy_marker_overhead_matches_p0_preflight_evidence():
    # proof/P0/tokenizer_preflight.json template_counts: query empty=3, passage empty=4.
    assert PROXY_MARKER_OVERHEAD == {"query": 3, "passage": 4}


def test_get_counter_falls_back_to_versioned_proxy_without_assets(tmp_path):
    counter = get_counter(assets_dir=tmp_path / "absent")
    assert counter.kind == "proxy"
    assert counter.method_version == "whitespace-proxy-v1"


@requires_real_tokenizer
def test_real_tokenizer_loads_with_pinned_identity():
    counter = load_real_counter(TOKENIZER_ASSETS)
    assert counter is not None
    assert counter.kind == "real"
    metadata = counter.metadata()
    assert metadata["repo_id"] == "nvidia/Nemotron-3.5-Embed-8B-BF16"
    assert metadata["revision"] == "bb53a521a740a113625b1d24794af5aefd2dfea7"
    assert metadata["local_files_only"] is True
    assert counter.raw_count("hello world") >= 1


@requires_real_tokenizer
def test_real_tokenizer_templated_count_includes_query_passage_markers():
    counter = load_real_counter(TOKENIZER_ASSETS)
    passage = counter.templated_count("the report", input_type="passage")
    query = counter.templated_count("the report", input_type="query")
    raw = counter.raw_count("the report")
    assert passage > raw
    assert query > raw


@requires_real_tokenizer
def test_get_counter_prefers_real_when_assets_present():
    counter = get_counter(assets_dir=TOKENIZER_ASSETS)
    assert counter.kind == "real"


# ---------------------------------------------------------------------------
# Embed-input counting (section path + markers, not display text alone)
# ---------------------------------------------------------------------------


def test_count_embed_input_uses_templated_count_with_input_type():
    counter = FakeCounter(overhead=4)
    total = count_embed_input("Report\n\nBody text here.", input_type="passage", counter=counter)
    assert total == 4 + 4  # raw words + marker overhead
    assert counter.calls == [("Report\n\nBody text here.", "passage")]


def test_count_embed_input_counts_section_path_not_just_display_text():
    counter = FakeCounter()
    display = "Risk bodies live under section 3."
    embed = f"Report > 3 Risks\n\n{display}"
    assert count_embed_input(embed, input_type="passage", counter=counter) > count_embed_input(
        display, input_type="passage", counter=counter
    )


# ---------------------------------------------------------------------------
# Enforcement against the measured limits
# ---------------------------------------------------------------------------


def test_enforce_embed_input_exact_safe_char_boundary():
    limits = load_limits(CONFIG_PATH)
    ok_text = "a" * limits.safe_max_chars_per_input
    over_text = "a" * (limits.safe_max_chars_per_input + 1)
    assert check_embed_input(ok_text, limits, WhitespaceProxyCounter()).ok
    violation = check_embed_input(over_text, limits, WhitespaceProxyCounter())
    assert not violation.ok
    assert any("char" in v for v in violation.violations)


def test_multibyte_hindi_marathi_counted_by_characters_not_bytes():
    limits = load_limits(CONFIG_PATH)
    devanagari = "गति और वेग का विवरण। " * 100
    check = check_embed_input(devanagari, limits, WhitespaceProxyCounter())
    assert check.ok
    assert check.chars == len(devanagari)  # characters, not UTF-8 bytes
    assert check.chars < len(devanagari.encode("utf-8"))


@requires_real_tokenizer
def test_real_tokenizer_counts_multibyte_text_within_safe_limit():
    limits = load_limits(CONFIG_PATH)
    counter = load_real_counter(TOKENIZER_ASSETS)
    devanagari = "গতিবেগ" * 50 + " गति वेग " * 50
    check = check_embed_input(devanagari, limits, counter)
    assert check.ok
    assert check.tokens >= 1


def test_enforce_batch_constraint_separately():
    limits = load_limits(CONFIG_PATH)
    assert check_batch(limits.batch_max_inputs, limits).ok
    violation = check_batch(limits.batch_max_inputs + 1, limits)
    assert not violation.ok
    assert any("batch" in v for v in violation.violations)


def test_limit_checks_are_deterministic():
    limits = load_limits(CONFIG_PATH)
    counter = WhitespaceProxyCounter()
    text = "Deterministic body text. " * 10
    first = check_embed_input(text, limits, counter)
    second = check_embed_input(text, limits, counter)
    assert first == second


# ---------------------------------------------------------------------------
# Oversized-block splitting at safe boundaries with provenance
# ---------------------------------------------------------------------------


def _sentence(n: int, words: int = 25) -> str:
    # 25 words chosen so sentence boundaries align with piece boundaries for
    # both the old (800) and revised (250) chunk_max_tokens: split_oversized_block
    # packs at word level, so a 20-word sentence only ended pieces exactly when
    # 20 divided max_tokens (800/20=40; 250/20=12.5 broke the alignment).
    return " ".join(f"w{i}" for i in range(words)) + "."


def test_split_oversized_block_at_safe_boundaries():
    limits = load_limits(CONFIG_PATH)
    text = " ".join(_sentence(i) for i in range(100))  # ~2100 whitespace words
    block = make_block(7, text)
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=WhitespaceProxyCounter(),
    )
    assert result.failures == []
    assert len(result.pieces) >= 3
    for piece in result.pieces:
        assert piece.block_id == 7
        assert piece.bbox_pdf == block.bbox_pdf
        assert piece.bbox_px == block.bbox_px
        assert piece.bbox_norm == block.bbox_norm
        assert piece.page_no == block.page_no
    orders = [piece.order_idx for piece in result.pieces]
    assert orders == sorted(orders)
    for piece in result.pieces:
        assert len(piece.text.split()) <= limits.chunk_max_tokens
        assert len(piece.text) <= limits.safe_max_chars_per_input


def test_split_pieces_preserve_all_content_words():
    limits = load_limits(CONFIG_PATH)
    text = " ".join(_sentence(i) for i in range(50))
    block = make_block(3, text)
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=WhitespaceProxyCounter(),
    )
    original_words = sorted(text.split())
    piece_words = sorted(word for piece in result.pieces for word in piece.text.split())
    assert original_words == piece_words


def test_split_prefers_sentence_boundaries():
    limits = load_limits(CONFIG_PATH)
    text = " ".join(_sentence(i) for i in range(60))
    block = make_block(1, text)
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=WhitespaceProxyCounter(),
    )
    for piece in result.pieces[:-1]:
        assert piece.text.endswith("."), "pieces should end at sentence boundaries"


def test_split_reports_unavoidable_single_unit_failure():
    limits = load_limits(CONFIG_PATH)
    # One whitespace-delimited unit worth 900 fake tokens cannot be split safely.
    block = make_block(9, "unbreakable " * 1 + "x" * 10)
    counter = FakeCounter(per_word=900)
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=counter,
    )
    assert result.pieces == []
    assert len(result.failures) == 1
    assert result.failures[0].block_id == 9
    assert "max_tokens" in result.failures[0].reason


def test_split_reports_unavoidable_char_cap_failure():
    limits = load_limits(CONFIG_PATH)
    block = make_block(11, "x" * (limits.safe_max_chars_per_input + 5000))
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=WhitespaceProxyCounter(),
    )
    assert result.pieces == []
    assert len(result.failures) == 1
    assert "char" in result.failures[0].reason


@requires_real_tokenizer
def test_split_with_real_tokenizer_respects_real_counts():
    limits = load_limits(CONFIG_PATH)
    counter = load_real_counter(TOKENIZER_ASSETS)
    text = " ".join(_sentence(i, words=30) for i in range(80))
    block = make_block(5, text)
    result = split_oversized_block(
        block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=counter,
    )
    assert result.failures == []
    for piece in result.pieces:
        assert counter.raw_count(piece.text) <= limits.chunk_max_tokens


# ---------------------------------------------------------------------------
# Chunker integration: injected counter, default behavior unchanged
# ---------------------------------------------------------------------------


def test_chunk_blocks_uses_injected_counter():
    blocks = [make_block(i, " ".join(f"w{j}" for j in range(100))) for i in range(1, 11)]
    result = chunk_blocks(
        blocks,
        ChunkingConfig(min_tokens=1, max_tokens=400, counter=FakeCounter(per_word=2)),
    )
    for chunk in result.chunks:
        assert chunk.token_count <= 400
        assert chunk.token_count % 2 == 0  # fake counter doubles whitespace counts


def test_chunk_blocks_default_counting_stays_whitespace_proxy():
    blocks = [make_block(1, "a b c d e")]
    result = chunk_blocks(blocks, ChunkingConfig(min_tokens=1, max_tokens=800))
    assert result.chunks[0].token_count == 5


# ---------------------------------------------------------------------------
# Structured (table) enforcement uses the same measured cap
# ---------------------------------------------------------------------------


def test_table_flat_text_over_safe_cap_is_flagged():
    limits = load_limits(CONFIG_PATH)
    huge_cell = "x" * limits.safe_max_chars_per_input
    flat_text = f"Metric | Value\n{huge_cell} | 1"
    check = check_embed_input(flat_text, limits, WhitespaceProxyCounter())
    assert not check.ok
    ok_text = f"Metric | Value\n{'y' * 100} | 1"
    assert check_embed_input(ok_text, limits, WhitespaceProxyCounter()).ok


def test_limits_dataclass_is_immutable_and_explicit():
    limits = load_limits(CONFIG_PATH)
    assert isinstance(limits, ChunkLimits)
    with pytest.raises(Exception):
        limits.safe_max_chars_per_input = 1  # type: ignore[misc]