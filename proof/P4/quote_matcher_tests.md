# P4-T03 — Structural and normalized quote verification

**Date:** 2026-12-18 · **Branch:** `p4-t03-verify-quotes` (stacked on `p4-t01-answer-prompt`) · **Hosted calls: 0**

## Contract implemented

- **FR-VER-1 (structural):** valid JSON, valid claim/connective fields, and every cited chunk ID present in the provided C1–C8 context. Hallucinated IDs are rejected (`apps/api/verifier/structural.py`). Claim enumeration is stable document order, claims-only, indexed 0..n-1 — the same `claim_index` space P4-T04 (`claim_index`) and P4-T05 (removal records) use (D-F07).
- **FR-VER-2 (quote):** both sides normalized with Unicode **NFKC**, whitespace collapse, and casefold, then compared with partial-ratio semantics at the configured threshold (`config/verification.yaml`, default **92**). Stdlib difflib has no `partial_ratio` (that API belongs to fuzzywuzzy/thefuzz), so `partial_ratio` is implemented explicitly: highest `SequenceMatcher.ratio` of the shorter string against any equal-length window of the longer, `autojunk=False`, with a `real_quick_ratio` upper-bound prune to keep the window scan cheap on long chunk texts.
- **Cited-chunk-only comparison:** `match_quote` receives exactly the cited chunk text (`chunks_by_label`); a quote is never compared against a different chunk or generated answer prose. Multi-citation claims match against at least one cited chunk (best ratio wins); every cited ID must still exist in context.
- **Downstream gate:** any structural failure or failed quote → claim `unsupported` with a deterministic reason. P4-T05 policy consumes these statuses; a failed quote can never be displayed as supported (D-F08).
- **Provisional threshold:** `config/verification.yaml` states the calibration is **provisional until D-P5-02** (P5 gate); the loader rejects thresholds outside [1, 100] and requires the calibration statement.

## Tests — `tests/test_quote_matcher.py` (19, offline)

- Normalization: NFKC (fullwidth/ligature fold), whitespace (NBSP/tabs/newlines collapse), casefold; Devanagari stability.
- Matching: exact quote = 100.0; same quote against a **different** chunk fails; transposed word order fails (61.5); empty quote fails with reason; case/whitespace variants still match; multilingual (Devanagari) verbatim matches, different Devanagari sentence fails.
- **Boundary (independent recalculation):** a deletion sweep (10 chars at sliding positions) plus fixed perturbations straddle the threshold; for every fixture the test recomputes the ratio with a naive independent sliding-window implementation and asserts the matcher's ratio matches to 1e-9 and `matched == (ratio >= threshold)`; both sides of the threshold are exercised.
- Structural: hallucinated C9/C7 rejected with the ID named in the reason; valid multi-citation passes; claim enumeration stable; failed quote and hallucinated ID both yield `unsupported` downstream; >25-word quotes are refused (schema layer first — defense in depth).
- Config: default threshold 92 with the provisional calibration statement; out-of-range threshold rejected.

Run: `pytest tests/test_quote_matcher.py` → **19 passed** (suite total 761 passed / 8 skipped; ruff clean).

## Failure proof — `quote_failures.jsonl`

Five deterministic fixtures (no timestamps — byte-stable replay): empty quote (rejected at schema layer), transposed (ratio 61.5), wrong-chunk citation (30.8), hallucinated ID, sub-threshold paraphrase (84.4). All rejected; ratios recorded at the provisional threshold.

## Acceptance

Structural/quote failures are deterministic and audited (reasons on every failure); threshold 92 is explicitly provisional pending D-P5-02; no failed quote can pass the claim gate as supported.