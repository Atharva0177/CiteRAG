"""P4-T03: normalized fuzzy quote matching (PRD §7.6 FR-VER-2, D-F07/D-F08).

A claim's quote is verified against the text of the chunk it cites — never a
different chunk, never generated answer prose. Both sides are normalized with
Unicode NFKC, whitespace collapse, and casefold (FR-VER-2 / D-P5-02), then
compared with ``difflib.SequenceMatcher.partial_ratio`` at the configured
threshold (92, CALIBRATED under D-P5-02 / P5-T04 2026-12-23, version pin
``p5-t04-v1``; the config loader requires threshold + version together).

Deterministic and auditable: every failure carries a reason string; failed
quotes mark the claim unsupported downstream (P4-T05 policy) and can never be
displayed as supported (D-F08).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "QuoteMatchError",
    "QuoteMatch",
    "normalize_text",
    "partial_ratio",
    "load_verification_config",
    "match_quote",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VERIFICATION_PATH = REPO_ROOT / "config" / "verification.yaml"


class QuoteMatchError(ValueError):
    """Verification config is missing, malformed, or outside the allowed range."""


@dataclass(frozen=True)
class QuoteMatch:
    """Outcome of one quote-vs-chunk comparison; deterministic and auditable."""

    matched: bool
    ratio: float
    reason: str | None


def normalize_text(text: str) -> str:
    """FR-VER-2 normalization: NFKC, then casefold, then whitespace collapse."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(folded.split())


def partial_ratio(a: str, b: str) -> float:
    """Partial-ratio semantics (FR-VER-2's "partial ratio", fuzzywuzzy-style):

    the highest ``SequenceMatcher.ratio`` of the shorter string against any
    equal-length window of the longer string. Stdlib difflib has no
    ``partial_ratio``, so it is implemented here with an autojunk=False
    matcher and a ``real_quick_ratio`` upper-bound prune (ratio <= quick_ratio
    <= real_quick_ratio), keeping the window scan cheap on long chunk texts.
    Returns 0.0..1.0.
    """
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    len_a = len(a)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    best = 0.0
    for i in range(len(b) - len_a + 1):
        sm.set_seq2(b[i:i + len_a])
        if sm.real_quick_ratio() <= best:
            continue  # upper bound cannot beat the current best
        r = sm.ratio()
        if r > best:
            best = r
    return best


def load_verification_config(path: Path | str = DEFAULT_VERIFICATION_PATH) -> dict[str, Any]:
    """Strict loader for config/verification.yaml (threshold + calibration state)."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise QuoteMatchError(f"cannot load verification config {path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise QuoteMatchError(f"{path} requires schema_version: 1")
    qm = raw.get("quote_matching")
    if not isinstance(qm, dict):
        raise QuoteMatchError(f"{path} requires a quote_matching mapping")
    threshold = qm.get("partial_ratio_threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise QuoteMatchError("quote_matching.partial_ratio_threshold must be a number")
    if not 1 <= float(threshold) <= 100:
        raise QuoteMatchError("quote_matching.partial_ratio_threshold must sit in [1, 100]")
    calibration = qm.get("calibration")
    if not isinstance(calibration, str) or not calibration.strip():
        raise QuoteMatchError("quote_matching.calibration must state the D-P5-02 status")
    version = qm.get("version")
    if not isinstance(version, str) or not version.strip():
        raise QuoteMatchError(
            "quote_matching.version must pin the calibrated threshold version (P5-T04 / D-P5-02)"
        )
    return {
        "partial_ratio_threshold": float(threshold),
        "max_quote_words": int(qm.get("max_quote_words", 25)),
        "calibration": calibration.strip(),
        "version": version.strip(),
    }


def match_quote(
    quote: str,
    *,
    chunk_text: str,
    threshold: float | None = None,
) -> QuoteMatch:
    """Compare ``quote`` against ``chunk_text`` under FR-VER-2.

    ``threshold=None`` reads the calibrated pin (92, p5-t04-v1). The quote is
    only ever compared against the cited chunk text — callers pass exactly
    that. Empty sides fail deterministically with a reason.
    """
    if threshold is None:
        threshold = load_verification_config()["partial_ratio_threshold"]
    if not quote or not quote.strip():
        return QuoteMatch(matched=False, ratio=0.0, reason="empty quote")
    if not chunk_text or not chunk_text.strip():
        return QuoteMatch(matched=False, ratio=0.0, reason="empty cited chunk text")
    norm_quote = normalize_text(quote)
    norm_chunk = normalize_text(chunk_text)
    ratio = partial_ratio(norm_quote, norm_chunk) * 100.0
    if ratio >= threshold:
        return QuoteMatch(matched=True, ratio=ratio, reason=None)
    return QuoteMatch(
        matched=False,
        ratio=ratio,
        reason=f"quote match {ratio:.1f} below threshold {threshold:g}",
    )