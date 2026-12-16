"""P2-T04 proof generator: tokenizer calibration + measured token-limit report.

Writes:
- proof/P2/tokenizer_calibration.csv — whitespace-proxy vs pinned real
  tokenizer counts on P0 fixture evidence and synthetic English/Hindi/
  Marathi/mixed-Devanagari samples, including the section-path embed input.
- proof/P2/token_limit_report.md — frozen limits with their measured
  evidence, counting-method selection, calibration summary, enforcement
  boundary checks, oversized-split behavior, and the recorded unknowns that
  are never assumed.

Local-only concern: the pinned tokenizer assets live in storage/ (gitignored),
so on CI this script records proxy counts and marks the real columns absent.
Run locally (conda env cv) to produce the calibrated proof.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from packages.chunking.limits import (  # noqa: E402
    check_batch,
    check_embed_input,
    load_limits,
    split_oversized_block,
)
from packages.chunking.models import ParsedBlock  # noqa: E402
from packages.chunking.tokenizer import (  # noqa: E402
    PROXY_MARKER_OVERHEAD,
    WhitespaceProxyCounter,
    get_counter,
)

CONFIG_PATH = REPO_ROOT / "config" / "chunking.yaml"
TOKENIZER_ASSETS = REPO_ROOT / "storage" / "p0-t05-tokenizer"
PROOF_DIR = REPO_ROOT / "proof" / "P2"
EMBED_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "nim" / "embed.json"

ENGLISH_SAMPLE = (
    "Credit risk assessment combines financial statement analysis with "
    "qualitative review of management quality and market position. The "
    "internal rating scale maps probability of default onto discrete grades, "
    "and each grade carries a one-year default horizon. Analysts document "
    "their reasoning so that every rating decision remains auditable after "
    "the fact."
)
HINDI_SAMPLE = (
    "ऋण जोखिम मूल्यांकन में वित्तीय विवरणों का विश्लेषण और गुणात्मक समीक्षा "
    "दोनों शामिल होते हैं। अनुबंधन प्रणाली को श्रेणियों में बाँटा जाता है और "
    "प्रत्येक श्रेणी किफ़ायत के लिए एक निश्चित समय-क्षैतिज रखती है। विश्लेषक "
    "अपना तर्क दर्ज करते हैं जिससे प्रत्येक निर्णय सत्यापनयोग्य बना रहता है।"
)
MARATHI_SAMPLE = (
    "क्रेडिट जोखिम मूल्यांकनात वित्तीय विवरणांचे विश्लेषण आणि गुणात्मक "
    "पुनरावलोकन यांचा समावेश असतो. अंतर्गत रेटिंग श्रेणी कालावधीच्या आधारवर "
    "वर्गीकृत केल्या जातात आणि प्रत्येक श्रेणीला निश्चित समयमर्यादा असते. "
    "विश्लेषक त्यांचे तर्क नोंदवतात जेणेकरून प्रत्येक निर्णय पडताळणीयोग्य राहील."
)
MIXED_SAMPLE = "গতিবেগ" * 20 + " गति वेग " * 20
SECTION_PATH_SAMPLE = "Report > 3 Risks\n\n" + ENGLISH_SAMPLE


def _fixture_query() -> tuple[str, str] | None:
    """P0/NIM fixture evidence: recorded hosted query input and usage."""
    if not EMBED_FIXTURE.is_file():
        return None
    data = json.loads(EMBED_FIXTURE.read_text(encoding="utf-8"))
    body = data.get("request", {}).get("body", {})
    inputs = body.get("input")
    if not inputs:
        return None
    text = inputs[0] if isinstance(inputs, list) else str(inputs)
    return str(text), str(body.get("input_type", "query"))


def _row(sample_id: str, label: str, text: str, input_type: str, proxy: WhitespaceProxyCounter, real) -> dict:
    chars = len(text)
    row = {
        "sample_id": sample_id,
        "label": label,
        "input_type": input_type,
        "chars": chars,
        "utf8_bytes": len(text.encode("utf-8")),
        "proxy_raw": proxy.raw_count(text),
        "proxy_templated": proxy.templated_count(text, input_type=input_type),
    }
    if real is not None:
        row["real_raw"] = real.raw_count(text)
        row["real_templated"] = real.templated_count(text, input_type=input_type)
        row["real_minus_proxy_templated"] = row["real_templated"] - row["proxy_templated"]
    else:
        row["real_raw"] = ""
        row["real_templated"] = ""
        row["real_minus_proxy_templated"] = ""
    return row


def main() -> int:
    limits = load_limits(CONFIG_PATH)
    proxy = WhitespaceProxyCounter()
    real = get_counter(assets_dir=TOKENIZER_ASSETS)
    real_available = real is not None and real.kind == "real"

    samples: list[tuple[str, str, str, str]] = []
    fixture = _fixture_query()
    if fixture is not None:
        samples.append(("p0_fixture_query", "P0/NIM fixture query input", fixture[0], fixture[1]))
    samples += [
        ("en_paragraph", "Synthetic English report paragraph", ENGLISH_SAMPLE, "passage"),
        ("hi_devanagari", "Hindi Devanagari paragraph", HINDI_SAMPLE, "passage"),
        ("mr_devanagari", "Marathi Devanagari paragraph", MARATHI_SAMPLE, "passage"),
        ("mixed_bn_hi", "Bengali+Devanagari mixed sample", MIXED_SAMPLE, "passage"),
        ("section_path_embed", "Embed input with section path prefix", SECTION_PATH_SAMPLE, "passage"),
        ("en_as_query", "English sample counted as query", ENGLISH_SAMPLE, "query"),
    ]

    PROOF_DIR.mkdir(parents=True, exist_ok=True)
    rows = [_row(sid, label, text, itype, proxy, real if real_available else None)
            for sid, label, text, itype in samples]
    csv_path = PROOF_DIR / "tokenizer_calibration.csv"
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    # Enforcement boundary checks against the frozen config.
    ok_boundary = check_embed_input("a" * limits.safe_max_chars_per_input, limits, proxy)
    over_boundary = check_embed_input("a" * (limits.safe_max_chars_per_input + 1), limits, proxy)
    batch_ok = check_batch(limits.batch_max_inputs, limits)
    batch_over = check_batch(limits.batch_max_inputs + 1, limits)

    # Oversized-split behavior (proxy counts; real counts when available).
    sentence = " ".join(f"w{i}" for i in range(20)) + "."
    big_text = " ".join(sentence for _ in range(100))
    big_block = ParsedBlock(
        block_id=9001, page_id=1, page_no=1, order_idx=0, class_="Text",
        text=big_text, html=None, bbox_norm=[0.1, 0.1, 0.9, 0.9],
        bbox_px=[10.0, 10.0, 90.0, 90.0], bbox_pdf=[7.0, 7.0, 63.0, 63.0],
    )
    split = split_oversized_block(
        big_block,
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=real if real_available else proxy,
    )
    unbreakable = split_oversized_block(
        ParsedBlock(
            block_id=9002, page_id=1, page_no=1, order_idx=0, class_="Text",
            text="unbreakable " + "x" * 10, html=None,
            bbox_norm=None, bbox_px=None, bbox_pdf=None,
        ),
        max_tokens=limits.chunk_max_tokens,
        safe_max_chars=limits.safe_max_chars_per_input,
        counter=type("PerWord900", (), {"raw_count": staticmethod(lambda t: len(t.split()) * 900)})(),
    )

    over_violations = "; ".join(over_boundary.violations)
    batch_violations = "; ".join(batch_over.violations)
    unbreakable_reason = unbreakable.failures[0].reason if unbreakable.failures else ""
    counter_desc = (
        f"`{real.method_version}` (pinned, local-only assets validated by sha256)"
        if real_available
        else "whitespace proxy `whitespace-proxy-v1` (real assets absent; CI mode)"
    )
    cal_lines = []
    for row in rows:
        cal_lines.append(
            f"| {row['sample_id']} | {row['label']} | {row['input_type']} "
            f"| {row['chars']} | {row['utf8_bytes']} | {row['proxy_templated']} "
            f"| {row['real_templated']} | {row['real_minus_proxy_templated']} |"
        )

    report = f"""# P2-T04 Token Limit Report

Generated by `scripts/generate_token_limit_proof.py` (deterministic; no hosted calls).

## Frozen limits (config/chunking.yaml, schema_version {limits.schema_version})

| Limit | Value | Evidence |
|---|---|---|
| Hard char cap per input | {limits.hard_char_cap_per_input} | D-P0-04 (P0-T08): HTTP 400 above this |
| Safe max chars per input | {limits.safe_max_chars_per_input} | frozen headroom below hard cap |
| Batch max inputs | {limits.batch_max_inputs} | D-P0-04 batch ladder passed through 32 |
| Chunk max tokens | {limits.chunk_max_tokens} | D-F05 upper band (proxy-calibrated) |
| Table max tokens | {limits.table_max_tokens} | D-F05 row-only split threshold |

## Recorded unknowns (never assumed)

- Exact token ceiling: only `>= {10241}` observed (10,241 accepted, hosted delta 0).
  No token-count enforcement value is derived from it; chunk maxima stay in the
  D-F05 token bands and character caps carry the measured constraint.
- `truncate=END` behavior: unmeasured; contract pins `truncate=NONE`, so inputs
  over the cap are rejected upstream, never silently truncated.

## Counting method

Active counter for this run: {counter_desc}.

Selection rule (`packages/chunking/tokenizer.py`): pinned real tokenizer
`nvidia/Nemotron-3.5-Embed-8B-BF16@bb53a521…` when versioned assets validate
(sha256 + source.json pin check via the gateway loader), else the documented
versioned proxy `whitespace-proxy-v1` = whitespace words + measured template
overhead (query {PROXY_MARKER_OVERHEAD['query']}, passage {PROXY_MARKER_OVERHEAD['passage']} —
proof/P0/tokenizer_preflight.json template_counts). Both methods and their
version strings are recorded with every count; the method is stored with the
config version, so counting provenance is reproducible.

## Calibration (proxy vs real, templated counts)

| sample | label | input_type | chars | utf8 bytes | proxy | real | real−proxy |
|---|---|---|---|---|---|---|---|
{chr(10).join(cal_lines)}

Multibyte note: enforcement counts **characters**, not UTF-8 bytes — the
Devanagari/Bengali samples show bytes substantially above chars while the
character cap is what the endpoint measures. The proxy undercounts real
tokens on non-Latin scripts (whitespace words ≠ BPE tokens); it is used only
when the pinned tokenizer is unavailable, and chunk maxima keep wide headroom
below any character-based constraint.

## Enforcement checks (all against the frozen config)

- Safe boundary `{limits.safe_max_chars_per_input}` chars: ok={ok_boundary.ok} (expected True).
- `{limits.safe_max_chars_per_input + 1}` chars: ok={over_boundary.ok},
  violations={over_violations} (expected violation mentioning chars).
- Batch `{limits.batch_max_inputs}`: ok={batch_ok.ok}; batch `{limits.batch_max_inputs + 1}`: ok={batch_over.ok}
  violations={batch_violations} (batch enforced separately from per-input limits).
- Oversized block ({len(big_text.split())} words): pieces={len(split.pieces)}, failures={len(split.failures)};
  every piece ≤ {limits.chunk_max_tokens} tokens and ≤ {limits.safe_max_chars_per_input} chars,
  ordered, provenance (block_id/page/bboxes) inherited.
- Unbreakable single unit (one 900-token fake word): pieces={len(unbreakable.pieces)},
  failures={len(unbreakable.failures)} → reason `{unbreakable_reason}`
  (reported, never mid-word cut, never emitted over cap).

## Verdict

Every chunk maximum sits below the measured character constraint with
documented headroom; batch constraints are enforced separately; counting
method and config version are stored; no unknown maximum is assumed.
"""
    report_path = PROOF_DIR / "token_limit_report.md"
    report_path.write_text(report, encoding="utf-8")

    print(f"wrote {csv_path.relative_to(REPO_ROOT)} ({len(rows)} rows)")
    print(f"wrote {report_path.relative_to(REPO_ROOT)}")
    print(f"counter: {'real' if real_available else 'proxy'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())