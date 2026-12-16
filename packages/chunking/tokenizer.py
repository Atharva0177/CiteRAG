"""P2-T04: embedding-input token counting (D-F05).

Counting method selection (no unknown maximum is assumed):

- **real** — the pinned embedding tokenizer ``nvidia/Nemotron-3.5-Embed-8B-BF16``
  at revision ``bb53a521…``, loaded local-only from versioned assets through
  the gateway's existing ``load_pinned_embed_tokenizer`` (single source of
  truth for pin validation and template application). Hosted delta was
  calibrated at 0 in P0-T05, so local templated counts match hosted
  ``usage.total_tokens``.
- **proxy** — the documented whitespace proxy ``whitespace-proxy-v1``
  (``len(text.split())`` plus the measured query/passage template overhead
  from ``proof/P0/tokenizer_preflight.json``) used whenever the real assets
  are unavailable (``storage/`` is gitignored, so CI runs the proxy).

``count_embed_input`` counts the *actual* embedding input — the string sent
to the endpoint, including the section path (P2-T03) and the required
``query:``/``passage:`` markers — never display text alone (D-F05).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Evidence: proof/P0/tokenizer_preflight.json template_counts
# (query empty = 3, passage empty = 4 templated tokens).
PROXY_MARKER_OVERHEAD: dict[str, int] = {"query": 3, "passage": 4}

PROXY_METHOD_VERSION = "whitespace-proxy-v1"


class WhitespaceProxyCounter:
    """Documented versioned proxy: whitespace words + template overhead."""

    kind = "proxy"
    method_version = PROXY_METHOD_VERSION

    def raw_count(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError("Tokenizer input must be a string")
        return len(text.split())

    def templated_count(self, text: str, *, input_type: str) -> int:
        if input_type not in PROXY_MARKER_OVERHEAD:
            raise ValueError(f"input_type must be query or passage, got {input_type!r}")
        return self.raw_count(text) + PROXY_MARKER_OVERHEAD[input_type]


@dataclass(frozen=True)
class RealCounterAdapter:
    """Adapter exposing the gateway tokenizer under the chunking counter shape."""

    inner: Any
    kind: str = "real"

    @property
    def method_version(self) -> str:
        metadata = self.inner.metadata()
        return f"{metadata['repo_id']}@{metadata['revision'][:7]}"

    def raw_count(self, text: str) -> int:
        return self.inner.raw_count(text)

    def templated_count(self, text: str, *, input_type: str) -> int:
        return self.inner.templated_count(text, input_type=input_type)

    def metadata(self) -> dict[str, Any]:
        return self.inner.metadata()


def load_real_counter(assets_dir: Path | str | None) -> RealCounterAdapter | None:
    """Load the pinned real tokenizer, or None when assets/libs are unavailable."""
    if assets_dir is None:
        return None
    path = Path(assets_dir)
    if not path.is_dir():
        return None
    try:
        from apps.api.nim_gateway.capabilities import load_pinned_embed_tokenizer

        return RealCounterAdapter(load_pinned_embed_tokenizer(path))
    except Exception:
        # Missing assets, wrong hashes, or missing transformers: fall back to
        # the documented proxy rather than failing chunking (D-F05 fallback).
        return None


def get_counter(assets_dir: Path | str | None = None) -> WhitespaceProxyCounter | RealCounterAdapter:
    """Return the real counter when its assets are present, else the versioned proxy."""
    real = load_real_counter(assets_dir)
    if real is not None:
        return real
    return WhitespaceProxyCounter()


def count_embed_input(text: str, *, input_type: str, counter: Any) -> int:
    """Count the actual embedding input (markers + section path included)."""
    return counter.templated_count(text, input_type=input_type)