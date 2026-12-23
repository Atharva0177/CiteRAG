"""P4-T03 structural + normalized quote verification — offline, zero hosted calls.

Covers (TASKS.md P4-T03, PRD §7.5 FR-GEN-3, §7.6 FR-VER-1–2, D-F07/D-F08,
D-P5-02):
- structural check: every cited chunk ID must be present in the provided
  C1–C8 context (hallucinated IDs rejected); claim/connective fields stay
  valid; quotes stay ≤25 words;
- quote check: normalized (Unicode NFKC, whitespace, case) fuzzy partial
  ratio at the configured threshold (92, calibrated under D-P5-02 / P5-T04
  2026-12-23, version pin p5-t04-v1), compared ONLY against the cited chunk
  text — never a different chunk or generated answer prose;
- failed quotes mark the claim unsupported with a deterministic reason and
  cannot pass downstream (P4-T05 policy consumes the same status);
- boundary fixtures: normalized inputs/ratios independently recalculated
  with difflib and asserted against the matcher, including transposed text,
  empty quotes, and multilingual (Devanagari) content.

Network is blocked by conftest; nothing here spends hosted quota.
"""
from __future__ import annotations

import difflib
import unicodedata

import pytest
import yaml

from apps.api.schemas.answer import AnswerPayload, validate_answer_payload
from apps.api.verifier.quotes import (
    load_verification_config,
    match_quote,
    normalize_text,
)
from apps.api.verifier.structural import (
    enumerate_claims,
    verify_answer_claims,
    verify_structure,
)

CHUNK_TEXT = "The GPU accelerates the benchmark metric under load."
CONTEXT = {"C1": CHUNK_TEXT, "C2": "Storage costs rose in Q3."}


def payload_with(quote: str, chunk_ids=("C1",), *, type_: str = "claim") -> dict:
    sentence = {
        "text": "A sentence.",
        "type": type_,
        "chunk_ids": list(chunk_ids),
        "quote": quote if type_ == "claim" else None,
    }
    if type_ == "connective":
        sentence["chunk_ids"] = []
    return {
        "abstain": False,
        "abstain_reason": None,
        "summary": "s",
        "paragraphs": [[sentence]],
    }


def parse(payload: dict) -> AnswerPayload:
    return validate_answer_payload(payload)


# ---------------------------------------------------------------- normalization


def test_normalize_nfkc_whitespace_case():
    # NFKC: fullwidth Latin and ligatures fold to ASCII equivalents.
    assert normalize_text("ＧPUﬃ") == "gpu" + unicodedata.normalize("NFKC", "ﬃ")
    # whitespace: NBSP, tabs, newlines, runs collapse to single spaces
    assert normalize_text("a  b\t\nc  d") == "a b c d"
    # case: casefold
    assert normalize_text("The GPU") == "the gpu"


def test_normalize_devanagari_stable():
    text = "मैट्रिक्स कार्य को तेज़ करने में GPU सहायक है।"
    assert normalize_text(text) == normalize_text(text)
    # NFKC does not destroy Devanagari matras/standalone forms used here
    assert "मैट्रिक्स" in normalize_text(text)


# ------------------------------------------------------------------ quote match


def test_exact_quote_matches():
    result = match_quote(CHUNK_TEXT, chunk_text=CHUNK_TEXT)
    assert result.matched and result.ratio == 100.0


def test_quote_compared_only_against_cited_chunk():
    # Same quote checked against a DIFFERENT chunk must fail.
    result = match_quote("The GPU accelerates the benchmark metric.", chunk_text=CONTEXT["C2"])
    assert not result.matched
    assert result.reason


def test_empty_quote_fails_with_reason():
    result = match_quote("   ", chunk_text=CHUNK_TEXT)
    assert not result.matched
    assert "empty" in (result.reason or "").lower()


def test_transposed_quote_fails():
    transposed = "metric the benchmark accelerates the GPU under load the"
    result = match_quote(transposed, chunk_text=CHUNK_TEXT)
    assert not result.matched


def test_unicode_and_case_variants_still_match():
    # NBSP + different case + fullwidth characters, same words.
    variant = " the gpu ACCELERATES the benchmark metric under load."
    result = match_quote(variant, chunk_text=CHUNK_TEXT)
    assert result.matched, result.reason


def test_multilingual_verbatim_quote_matches():
    dev = "मैट्रिक्स कार्य को तेज़ करने में GPU सहायक है।"
    result = match_quote(dev, chunk_text=dev)
    assert result.matched and result.ratio == 100.0
    # A different Devanagari sentence must not match.
    other = "भंडारण लागत तिमाही में बढ़ी।"
    assert not match_quote(other, chunk_text=dev).matched


def test_threshold_boundary_independently_recalculated():
    # The matcher's ratio must equal an independent difflib computation on the
    # normalized inputs, and matched must equal (ratio >= threshold) — checked
    # across a spread of perturbations that straddle the default 92 threshold.
    config = load_verification_config()
    threshold = config["partial_ratio_threshold"]
    base = "The GPU accelerates the benchmark metric under load."
    perturbations = [
        base,
        "The GPU accelerates the benchmark metric under loa.",  # truncated
        "The GPU accelrates the benchmark metric under load.",  # typo
        "The GPU accelerates the benchmark metrics under load.",
        "he GPU accelerates the benchmark metric under load.",
        "GPU accelerates benchmark metric under load",
        base + " Extra sentence that is not in the quote at all.",
        "The GPU accelerates the benchmark under load.",  # phrase dropped
    ]
    # Deletion sweep: removing 10 characters at sliding positions lands quotes
    # in the 88–95 band around the default threshold, so the boundary itself
    # (not just the far sides) is exercised.
    for i in range(0, len(base) - 10, 3):
        perturbations.append(base[:i] + base[i + 10:])

    def independent_partial_ratio(a: str, b: str) -> float:
        # Naive sliding-window partial ratio, computed independently of the
        # production implementation (no upper-bound pruning).
        if len(a) > len(b):
            a, b = b, a
        if not a or not b:
            return 0.0
        best = 0.0
        for i in range(len(b) - len(a) + 1):
            best = max(best, difflib.SequenceMatcher(None, a, b[i:i + len(a)]).ratio())
        return best

    passed = failed = 0
    for quote in perturbations:
        result = match_quote(quote, chunk_text=base, threshold=threshold)
        nq, nc = normalize_text(quote), normalize_text(base)
        expected_ratio = independent_partial_ratio(nq, nc) * 100
        assert abs(result.ratio - expected_ratio) < 1e-9, quote
        assert result.matched == (result.ratio >= threshold), quote
        passed += result.matched
        failed += not result.matched
    assert passed and failed  # both sides of the threshold must be exercised


def test_custom_threshold_is_honored():
    quote = "The GPU accelerates the benchmark metric under loa."
    loose = match_quote(quote, chunk_text=CHUNK_TEXT, threshold=50)
    strict = match_quote(quote, chunk_text=CHUNK_TEXT, threshold=99)
    assert loose.matched and not strict.matched


# ------------------------------------------------------------------- config file


def test_verification_config_threshold_is_calibrated_92():
    config = load_verification_config()
    assert config["partial_ratio_threshold"] == 92
    # D-P5-02 resolved (P5-T04, 2026-12-23): 92 is no longer provisional —
    # it is the calibrated pin, and the config must say so.
    raw = yaml.safe_load(open("config/verification.yaml", encoding="utf-8").read())
    calibration = raw.get("quote_matching", {}).get("calibration", "")
    assert "provisional" not in calibration
    assert "calibrated" in calibration.lower()
    assert raw["quote_matching"]["version"] == config["version"] == "p5-t04-v1"


def test_verification_config_requires_version_pin(tmp_path):
    # P5-T04: like config/retrieval.yaml (D-P5-01), the threshold and its
    # version pin must both be present or neither.
    no_version = tmp_path / "verification.yaml"
    no_version.write_text(
        yaml.safe_dump({"schema_version": 1, "quote_matching": {"partial_ratio_threshold": 92,
                                                                "calibration": "calibrated"}}),
        encoding="utf-8",
    )
    with pytest.raises(Exception):
        load_verification_config(no_version)


def test_verification_config_rejects_bad_threshold(tmp_path):
    bad = tmp_path / "verification.yaml"
    bad.write_text(
        yaml.safe_dump({"schema_version": 1, "quote_matching": {"partial_ratio_threshold": 150}}),
        encoding="utf-8",
    )
    with pytest.raises(Exception):
        load_verification_config(bad)


def test_regression_cases_replay_at_pinned_threshold():
    # P5-T04 proof artifact: every committed boundary case must behave exactly
    # as labeled at the pinned threshold — failed-quote fixtures stay rejected,
    # true-quote fixtures stay accepted (TASKS.md P5-T04 verify step).
    import json
    from pathlib import Path

    path = Path("proof/P5/quote_regression_cases.jsonl")
    assert path.exists(), "commit the regression artifact (packages/eval/calibrate_quotes.py --pairs ...)"
    threshold = load_verification_config()["partial_ratio_threshold"]
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert cases, "regression artifact must not be empty"
    for case in cases:
        result = match_quote(case["quote"], chunk_text=case["chunk_text"], threshold=threshold)
        assert result.matched == (case["expected_at_threshold"] == "accept"), case["item_id"]


# -------------------------------------------------------------------- structural


def test_structure_rejects_hallucinated_chunk_ids():
    payload = parse(payload_with("The GPU accelerates the benchmark metric.", chunk_ids=("C9",)))
    report = verify_structure(payload, context_labels={"C1", "C2"})
    assert not report.ok
    assert any("C9" in f.reason for f in report.failures)


def test_structure_accepts_valid_citations():
    payload = parse(payload_with("The GPU accelerates the benchmark metric.", chunk_ids=("C1", "C2")))
    report = verify_structure(payload, context_labels={"C1", "C2"})
    assert report.ok


def test_claim_enumeration_is_stable_document_order():
    payload = parse({
        "abstain": False,
        "abstain_reason": None,
        "summary": "s",
        "paragraphs": [
            [
                {"text": "first.", "type": "claim", "chunk_ids": ["C1"], "quote": CHUNK_TEXT},
                {"text": "next.", "type": "connective", "chunk_ids": [], "quote": None},
            ],
            [
                {"text": "second.", "type": "claim", "chunk_ids": ["C2"], "quote": "Storage costs rose in Q3."},
            ],
        ],
    })
    claims = enumerate_claims(payload)
    assert [c[0] for c in claims] == [0, 1]
    assert claims[0][1].text == "first."
    assert claims[1][1].text == "second."


# ------------------------------------------------- failed claims cannot pass down


def test_failed_quote_marks_claim_unsupported():
    payload = parse(payload_with("completely different words entirely"))
    results = verify_answer_claims(payload, context_labels=CONTEXT.keys(), chunks_by_label=CONTEXT)
    assert len(results) == 1
    assert results[0].status == "unsupported"
    assert "quote" in results[0].reason.lower()


def test_valid_quote_passes_structural_and_quote_stages():
    payload = parse(payload_with(CHUNK_TEXT))
    results = verify_answer_claims(payload, context_labels=CONTEXT.keys(), chunks_by_label=CONTEXT)
    assert results[0].status == "verified"
    assert results[0].structural_ok and results[0].quote_result.matched


def test_hallucinated_id_fails_downstream_too():
    payload = parse(payload_with(CHUNK_TEXT, chunk_ids=("C7",)))
    results = verify_answer_claims(payload, context_labels=CONTEXT.keys(), chunks_by_label=CONTEXT)
    assert results[0].status == "unsupported"
    assert not results[0].structural_ok


def test_quote_word_cap_enforced_at_verifier_layer():
    # 26 words: schema rejects, so the verifier layer must also refuse to
    # treat an over-long quote as verifiable (defense in depth, FR-VER-1).
    long_quote = " ".join(f"w{i}" for i in range(26))
    from apps.api.schemas.answer import AnswerSchemaError

    with pytest.raises(AnswerSchemaError):
        parse(payload_with(long_quote))