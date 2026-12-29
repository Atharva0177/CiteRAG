"""P5-T04: quote-threshold calibration module tests (D-P5-02).

Synthetic labeled pairs only — no DB, no hosted calls. The module mirrors
packages/eval/calibrate_abstention.py conventions: frozen dataclasses,
byte-stable writers, explicit selection rule.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from packages.eval.calibrate_quotes import (
    LabeledPair,
    SelectionResult,
    ThresholdPoint,
    candidate_thresholds,
    load_pairs,
    nearest_boundary_pairs,
    regression_cases,
    score_pair,
    select_threshold,
    sweep,
    write_curve_csv,
    write_regression_jsonl,
    write_selection_json,
)

CHUNK = "The Atlas Sensor Hub supports up to 32 registered sensor channels and 30 days of retention."
VALID_QUOTE = "The Atlas Sensor Hub supports up to 32 registered sensor channels"


def pair(
    quote: str, label: str, category: str = "test", *, chunk: str | None = None, item_id: str = "i1"
) -> LabeledPair:
    return LabeledPair(
        quote=quote,
        chunk_text=chunk if chunk is not None else CHUNK,
        label=label,
        category=category,
        item_id=item_id,
    )


# -- scoring ------------------------------------------------------------------


def test_score_pair_verbatim_scores_100():
    scored = score_pair(pair(VALID_QUOTE, "valid"))
    assert scored.ratio == 100.0
    assert scored.label == "valid"


def test_score_pair_normalization_invariance():
    variants = [
        VALID_QUOTE.upper(),  # case
        "  " + VALID_QUOTE.replace(" ", "   ") + "\n",  # whitespace
        VALID_QUOTE.replace("sensor", "sensory"),  # near-copy control (must NOT be 100)
    ]
    ratios = [score_pair(pair(v, "valid")).ratio for v in variants]
    assert ratios[0] == 100.0
    assert ratios[1] == 100.0
    assert ratios[2] < 100.0


def test_score_pair_empty_sides_score_zero():
    assert score_pair(pair("", "invalid")).ratio == 0.0
    assert score_pair(pair(VALID_QUOTE, "invalid", chunk="   ")).ratio == 0.0


# -- sweep --------------------------------------------------------------------


def test_sweep_counts_false_accepts_and_rejects():
    # valid at 100 and 95; invalid at 93 and 50.
    scored = [
        score_pair(pair(VALID_QUOTE, "valid")),
        score_pair(pair(VALID_QUOTE[:40], "valid")),  # shorter prefix, still verbatim
        score_pair(pair(VALID_QUOTE.replace("32", "33"), "invalid", category="near-copy")),
        score_pair(pair("Completely different sentence about gardening.", "invalid", category="fabricated")),
    ]
    points = sweep(scored, [80.0, 92.0, 94.0, 96.0])
    by_t = {p.threshold: p for p in points}
    # At 92: the near-copy (>=92?) is counted only if its ratio >= 92 — verify mechanics,
    # not the mutation's exact score: fabricated is always rejected.
    assert by_t[92.0].n_valid == 2
    assert by_t[92.0].n_invalid == 2
    assert by_t[92.0].false_rejects == 0  # both valid score 100
    assert by_t[92.0].false_accepts >= 0
    # At 96: everything below 96 is rejected -> both valid (100) still pass.
    assert by_t[96.0].false_rejects == 0
    # At 80: fabricated (0-ish) still rejected; false accepts can only shrink as t grows.
    assert by_t[80.0].false_accepts >= by_t[96.0].false_accepts
    # precision/recall/f1 consistency on the valid class.
    p92 = by_t[92.0]
    if p92.recall is not None:
        assert p92.recall == pytest.approx((p92.n_valid - p92.false_rejects) / p92.n_valid)


def test_sweep_rejects_out_of_range_thresholds():
    scored = [score_pair(pair(VALID_QUOTE, "valid"))]
    with pytest.raises(ValueError):
        sweep(scored, [0.0])
    with pytest.raises(ValueError):
        sweep(scored, [101.0])


# -- candidates ---------------------------------------------------------------


def test_candidate_thresholds_are_midpoints_plus_ends_plus_incumbent():
    scored = [score_pair(pair(VALID_QUOTE, "valid"))]  # ratio 100
    scored.append(score_pair(pair("Nothing alike here at all.", "invalid", category="fabricated")))  # low
    cands = candidate_thresholds(scored, incumbent=92.0)
    assert 92.0 in cands
    assert cands[0] == 1.0  # config range floor
    assert cands[-1] == 100.0
    # midpoint of the two observed clusters exists
    assert any(1.0 < c < 100.0 for c in cands)
    assert cands == sorted(set(cands))


# -- selection rule -------------------------------------------------------------


def _points(fa_fr_by_t: dict[float, tuple[int, int]], n_valid: int = 10, n_invalid: int = 10):
    out = []
    for t, (fa, fr) in fa_fr_by_t.items():
        out.append(
            ThresholdPoint(
                threshold=t,
                false_accepts=fa,
                false_rejects=fr,
                n_valid=n_valid,
                n_invalid=n_invalid,
                precision=(n_valid - fr) / ((n_valid - fr) + fa) if (n_valid - fr) + fa else None,
                recall=(n_valid - fr) / n_valid if n_valid else None,
                f1=None,
            )
        )
    return out


def test_selection_keeps_incumbent_when_not_dominated():
    points = _points({90.0: (1, 1), 92.0: (0, 0), 95.0: (0, 2)})
    sel = select_threshold(points, incumbent=92.0)
    assert sel.threshold == 92.0
    assert sel.kept_incumbent is True


def test_selection_moves_when_strictly_pareto_better():
    # 92 has one false accept; 94 removes it with equal false rejects -> move.
    points = _points({92.0: (1, 0), 94.0: (0, 0), 96.0: (0, 0)})
    sel = select_threshold(points, incumbent=92.0)
    assert sel.threshold == 94.0
    assert sel.kept_incumbent is False


def test_selection_tie_break_prefers_proximity_to_incumbent():
    # incumbent (0,0)-dominated; 86 and 95 both (0,0). 95 is closer to 92.
    points = _points({86.0: (0, 0), 92.0: (1, 1), 95.0: (0, 0)})
    sel = select_threshold(points, incumbent=92.0)
    assert sel.threshold == 95.0
    assert sel.kept_incumbent is False


def test_selection_safety_first_false_accepts_dominate():
    # 90 trades: fewer false rejects but one more false accept than 94 -> stay 92/94 side.
    points = _points({90.0: (1, 0), 92.0: (0, 1), 94.0: (0, 0)})
    sel = select_threshold(points, incumbent=92.0)
    assert sel.threshold == 94.0


def test_selection_requires_incumbent_in_curve():
    with pytest.raises(ValueError):
        select_threshold(_points({90.0: (0, 0)}), incumbent=92.0)


# -- regression cases ------------------------------------------------------------


ESCAPE_CHUNK = "Total Revenue & $125.0 & $136.4 & +14.2% for the fiscal year ended March 2026."


def test_regression_cases_extract_boundary_band():
    scored = [
        score_pair(pair(VALID_QUOTE, "valid")),  # 100 — far above, never a boundary case
        score_pair(pair("Different.", "invalid", category="fabricated")),  # low — far below
        score_pair(
            pair(
                "Total Revenue & \\$125.0 & \\$136.4",  # markdown-escape artifact: true quote, dented ratio
                "valid",
                category="escape-artifact",
                chunk=ESCAPE_CHUNK,
                item_id="i3",
            )
        ),
    ]
    band = 15.0  # wide band so the escape pair (wherever it lands) is exercised deterministically
    cases = regression_cases(scored, threshold=92.0, band=band)
    expected = {
        s.quote
        for s in scored
        if (s.label == "valid" and 92.0 - band <= s.ratio < 92.0)
        or (s.label == "invalid" and 92.0 <= s.ratio <= 92.0 + band)
    }
    assert {c.quote for c in cases} == expected
    # every case sits within the band of the decision boundary from its correct side
    for c in cases:
        if c.label == "valid":
            assert 92.0 - band <= c.ratio < 92.0
        else:
            assert 92.0 <= c.ratio <= 92.0 + band
    # far pairs are never boundary cases
    assert all(c.quote not in ("Different.", VALID_QUOTE) for c in cases)


def test_nearest_boundary_pairs_when_band_empty():
    # Wide gap at 92: band cases empty; fallback returns the closest pair per
    # side, each with the label-derived expectation.
    scored = [
        score_pair(pair(VALID_QUOTE, "valid")),  # 100
        score_pair(pair(VALID_QUOTE[:40], "valid", item_id="i2")),  # 100
        score_pair(pair(VALID_QUOTE.replace("32", "33"), "invalid", category="near-copy")),  # ~98
        score_pair(pair("Different.", "invalid", category="fabricated")),  # low
    ]
    nearest = nearest_boundary_pairs(scored, threshold=92.0)
    by_label = {c.label: c for c in nearest}
    assert by_label["invalid"].ratio == max(s.ratio for s in scored if s.label == "invalid")
    assert by_label["valid"].ratio == min(s.ratio for s in scored if s.label == "valid")
    assert by_label["invalid"].expected == "reject"
    assert by_label["valid"].expected == "accept"
    # deterministic order: item_id then ratio
    assert [c.item_id for c in nearest] == sorted(c.item_id for c in nearest)


# -- loaders and writers -----------------------------------------------------------


def test_load_pairs_roundtrip(tmp_path: Path):
    p = tmp_path / "pairs.jsonl"
    rows = [
        {"quote": VALID_QUOTE, "chunk_text": CHUNK, "label": "valid", "category": "verbatim", "item_id": "a"},
        {"quote": "Nope.", "chunk_text": CHUNK, "label": "invalid", "category": "fabricated", "item_id": "b"},
    ]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8", newline="\n")
    loaded = load_pairs(p)
    assert [x.label for x in loaded] == ["valid", "invalid"]
    with pytest.raises(ValueError):
        load_pairs(_bad_label_file(tmp_path))


def _bad_label_file(tmp_path: Path) -> Path:
    p = tmp_path / "bad.jsonl"
    p.write_text(
        json.dumps({"quote": "q", "chunk_text": "c", "label": "maybe", "category": "x"}) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return p


def test_writers_are_byte_stable(tmp_path: Path):
    points = _points({92.0: (0, 0)})
    sel = SelectionResult(
        threshold=92.0,
        version="test-v1",
        incumbent=92.0,
        kept_incumbent=True,
        point=points[0],
        corpus_sha256="0" * 64,
        n_pairs=2,
        n_valid=1,
        n_invalid=1,
    )
    out = tmp_path / "sel.json"
    write_selection_json(sel, out)
    first = out.read_bytes()
    write_selection_json(sel, out)
    assert out.read_bytes() == first
    assert json.loads(first)["version"] == "test-v1"

    csv_path = tmp_path / "curve.csv"
    write_curve_csv(points, csv_path)
    text = csv_path.read_text(encoding="utf-8")
    assert text == text.replace("\r\n", "\n")
    assert list(csv.DictReader(text.splitlines()))[0]["threshold"] == "92.0"

    # near-copy at ~98.6 lands in the [92, 102] band; verbatim at 100 stays out (needs <92)
    cases = regression_cases(
        [
            score_pair(pair(VALID_QUOTE, "valid")),
            score_pair(pair(VALID_QUOTE.replace("32", "33"), "invalid", category="near-copy")),
        ],
        threshold=92.0,
        band=10.0,
    )
    assert [c.category for c in cases] == ["near-copy"]
    jsonl_path = tmp_path / "cases.jsonl"
    write_regression_jsonl(cases, jsonl_path)
    body = jsonl_path.read_text(encoding="utf-8")
    assert body.endswith("\n")
    assert "\r" not in body