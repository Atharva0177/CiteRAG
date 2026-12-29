"""P5-T04: quote-threshold calibration (D-P5-02, FR-VER-2).

Scores labeled (quote, chunk-text) pairs with the exact production matcher
(``apps.api.verifier.quotes`` normalization + partial ratio, x100), sweeps
candidate thresholds around the incumbent, and selects the operating point
under a stated, safety-first rule:

    argmin over candidates of (false_accepts, false_rejects, |t - incumbent|)

False accepts (an invalid quote passing) dominate false rejects — a paraphrase
accepted as verbatim is the FR-VER-2/D-F08 failure mode; a true quote merely
dented by normalization artifacts is recoverable downstream. The incumbent
proximity tie-break keeps the frozen default unless the evidence strictly
Pareto-dominates it. The incumbent must sit on the curve (ValueError otherwise)
so the comparison is always like-for-like.

Gray-zone rows from the source run (removed-claim gate ratios, multi-chunk
citation siblings, gold-side escape/misattribution artifacts) are excluded
from hard labels by the dataset builder — see proof/P5/quote_calibration.md.

Offline and quota-free: reads a pairs JSONL, writes proof artifacts; no hosted
calls anywhere. Mirrors packages/eval/calibrate_abstention.py conventions:
frozen dataclasses, byte-stable writers, explicit selection rule.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from apps.api.verifier.quotes import normalize_text, partial_ratio

__all__ = [
    "LabeledPair",
    "ScoredPair",
    "ThresholdPoint",
    "RegressionCase",
    "SelectionResult",
    "score_pair",
    "sweep",
    "candidate_thresholds",
    "select_threshold",
    "regression_cases",
    "nearest_boundary_pairs",
    "load_pairs",
    "write_curve_csv",
    "write_regression_jsonl",
    "write_selection_json",
    "main",
]

DEFAULT_PAIRS_PATH = Path("storage/p5_quote_pairs.jsonl")
DEFAULT_OUT_DIR = Path("proof/P5")
DEFAULT_VERSION = "p5-t04-v1"
DEFAULT_BAND = 3.0
THRESHOLD_FLOOR = 1.0
THRESHOLD_CEIL = 100.0
LABELS = ("valid", "invalid")


@dataclass(frozen=True)
class LabeledPair:
    """One labeled (quote, chunk-text) comparison; label is the ground truth.

    ``valid`` = the quote truly belongs in ``chunk_text`` (verbatim, normalized
    artifact, multilingual, over-length, truncation); the gate must accept it.
    ``invalid`` = the quote must not pass (near-copy mutation, wrong-block
    sibling, fabricated/cross-doc, negation); the gate must reject it.
    """

    quote: str
    chunk_text: str
    label: str
    category: str
    item_id: str


@dataclass(frozen=True)
class ScoredPair:
    """A LabeledPair plus its production-matcher ratio (0..100)."""

    quote: str
    chunk_text: str
    label: str
    category: str
    item_id: str
    ratio: float


@dataclass(frozen=True)
class ThresholdPoint:
    """Confusion counts + curve metrics at one candidate threshold."""

    threshold: float
    false_accepts: int  # invalid pairs with ratio >= threshold
    false_rejects: int  # valid pairs with ratio < threshold
    n_valid: int
    n_invalid: int
    precision: float | None  # valid-class precision: (n_valid - fr) / (n_valid - fr + fa)
    recall: float | None  # valid-class recall: (n_valid - fr) / n_valid
    f1: float | None


@dataclass(frozen=True)
class RegressionCase:
    """A pair sitting on the decision boundary at the selected threshold."""

    quote: str
    chunk_text: str
    label: str
    category: str
    item_id: str
    ratio: float
    expected: str  # "accept" | "reject" at the selected threshold


@dataclass(frozen=True)
class SelectionResult:
    """The selected operating point with full provenance."""

    threshold: float
    version: str
    incumbent: float
    kept_incumbent: bool
    point: ThresholdPoint
    corpus_sha256: str
    n_pairs: int
    n_valid: int
    n_invalid: int


def score_pair(pair: LabeledPair) -> ScoredPair:
    """Production matcher semantics: empty sides score 0.0, else normalized
    partial ratio x100 (identical math to ``quotes.match_quote``)."""
    if not pair.quote.strip() or not pair.chunk_text.strip():
        ratio = 0.0
    else:
        ratio = partial_ratio(normalize_text(pair.quote), normalize_text(pair.chunk_text)) * 100.0
    return ScoredPair(
        quote=pair.quote,
        chunk_text=pair.chunk_text,
        label=pair.label,
        category=pair.category,
        item_id=pair.item_id,
        ratio=round(ratio, 6),
    )


def sweep(scored: Sequence[ScoredPair], thresholds: Sequence[float]) -> list[ThresholdPoint]:
    """Confusion counts at each candidate threshold (gate: ratio >= t accepts)."""
    for t in thresholds:
        if not THRESHOLD_FLOOR <= float(t) <= THRESHOLD_CEIL:
            raise ValueError(f"threshold {t} outside [{THRESHOLD_FLOOR:g}, {THRESHOLD_CEIL:g}]")
    valid = [s for s in scored if s.label == "valid"]
    invalid = [s for s in scored if s.label == "invalid"]
    points: list[ThresholdPoint] = []
    for t in thresholds:
        fa = sum(1 for s in invalid if s.ratio >= t)
        fr = sum(1 for s in valid if s.ratio < t)
        n_valid, n_invalid = len(valid), len(invalid)
        tp = n_valid - fr
        precision = tp / (tp + fa) if (tp + fa) else None
        recall = tp / n_valid if n_valid else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and (precision + recall)
            else None
        )
        points.append(ThresholdPoint(
            threshold=round(float(t), 6),
            false_accepts=fa,
            false_rejects=fr,
            n_valid=n_valid,
            n_invalid=n_invalid,
            precision=precision,
            recall=recall,
            f1=f1,
        ))
    return points


def candidate_thresholds(scored: Sequence[ScoredPair], *, incumbent: float = 92.0) -> list[float]:
    """Sweep candidates: config-range ends, midpoints of observed ratio
    clusters (only values that can flip a decision), plus the incumbent."""
    ratios = sorted({s.ratio for s in scored})
    cands: set[float] = {THRESHOLD_FLOOR, THRESHOLD_CEIL, round(float(incumbent), 6)}
    for lo, hi in zip(ratios, ratios[1:]):
        cands.add(round((lo + hi) / 2, 6))
    return sorted(c for c in cands if THRESHOLD_FLOOR <= c <= THRESHOLD_CEIL)


def select_threshold(
    points: Sequence[ThresholdPoint],
    *,
    incumbent: float = 92.0,
    version: str = "",
    corpus_sha256: str = "",
) -> SelectionResult:
    """Stated rule: argmin (false_accepts, false_rejects, |t - incumbent|).

    False accepts dominate: safety first (D-F08). Incumbent proximity breaks
    ties so the frozen default is kept unless evidence strictly Pareto-
    dominates it. The incumbent must appear on the curve — ValueError
    otherwise, so selection is always compared against the same data.
    """
    incumbent = round(float(incumbent), 6)
    by_t = {round(p.threshold, 6): p for p in points}
    if incumbent not in by_t:
        raise ValueError(f"incumbent threshold {incumbent} missing from the sweep curve")
    best = min(points, key=lambda p: (p.false_accepts, p.false_rejects, abs(round(p.threshold, 6) - incumbent)))
    best_t = round(best.threshold, 6)
    return SelectionResult(
        threshold=best_t,
        version=version,
        incumbent=incumbent,
        kept_incumbent=best_t == incumbent,
        point=best,
        corpus_sha256=corpus_sha256,
        n_pairs=best.n_valid + best.n_invalid,
        n_valid=best.n_valid,
        n_invalid=best.n_invalid,
    )


def regression_cases(
    scored: Sequence[ScoredPair],
    *,
    threshold: float = 92.0,
    band: float = DEFAULT_BAND,
) -> list[RegressionCase]:
    """Boundary-band cases: valid pairs just below the threshold (rejected
    though true) and invalid pairs just at/above it (accepted though false),
    within ``band`` points of the decision boundary. Deterministic order."""
    cases: list[RegressionCase] = []
    for s in scored:
        if s.label == "valid":
            if threshold - band <= s.ratio < threshold:
                expected = "accept"
            else:
                continue
        else:
            if threshold <= s.ratio <= threshold + band:
                expected = "reject"
            else:
                continue
        cases.append(RegressionCase(
            quote=s.quote,
            chunk_text=s.chunk_text,
            label=s.label,
            category=s.category,
            item_id=s.item_id,
            ratio=s.ratio,
            expected=expected,
        ))
    cases.sort(key=lambda c: (c.item_id, c.ratio, c.quote))
    return cases


def nearest_boundary_pairs(scored: Sequence[ScoredPair], *, threshold: float) -> list[RegressionCase]:
    """Fallback when the band is empty (wide separation gap): the pair closest
    to the boundary from each side — the highest-ratio invalid (most dangerous
    potential false accept) and the lowest-ratio valid (most fragile true
    quote). Expectations are label-derived, deterministic order."""
    out: list[RegressionCase] = []
    for label in ("invalid", "valid"):
        side = [s for s in scored if s.label == label]
        if not side:
            continue
        nearest = max(side, key=lambda s: s.ratio) if label == "invalid" else min(side, key=lambda s: s.ratio)
        out.append(RegressionCase(
            quote=nearest.quote,
            chunk_text=nearest.chunk_text,
            label=nearest.label,
            category=nearest.category,
            item_id=nearest.item_id,
            ratio=nearest.ratio,
            expected="reject" if nearest.label == "invalid" else "accept",
        ))
    out.sort(key=lambda c: (c.item_id, c.ratio, c.quote))
    return out


def load_pairs(path: Path | str) -> list[LabeledPair]:
    """Load a pairs JSONL; strict label validation (ValueError on anything else)."""
    rows: list[LabeledPair] = []
    with Path(path).open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            for key in ("quote", "chunk_text", "label", "category", "item_id"):
                if not isinstance(rec.get(key), str):
                    raise ValueError(f"{path}:{lineno} missing or non-string field {key!r}")
            if rec["label"] not in LABELS:
                raise ValueError(f"{path}:{lineno} label {rec['label']!r} not in {LABELS}")
            rows.append(LabeledPair(
                quote=rec["quote"],
                chunk_text=rec["chunk_text"],
                label=rec["label"],
                category=rec["category"],
                item_id=rec["item_id"],
            ))
    return rows


def write_curve_csv(points: Sequence[ThresholdPoint], path: Path | str) -> None:
    """Byte-stable CSV of the full threshold curve (LF line endings)."""
    fields = [
        "threshold", "false_accepts", "false_rejects", "n_valid", "n_invalid",
        "precision", "recall", "f1",
    ]
    with Path(path).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for p in points:
            writer.writerow({
                "threshold": p.threshold,
                "false_accepts": p.false_accepts,
                "false_rejects": p.false_rejects,
                "n_valid": p.n_valid,
                "n_invalid": p.n_invalid,
                "precision": p.precision,
                "recall": p.recall,
                "f1": p.f1,
            })


def write_regression_jsonl(cases: Sequence[RegressionCase], path: Path | str) -> None:
    """Byte-stable JSONL of boundary regression cases (LF, newline-terminated)."""
    with Path(path).open("w", encoding="utf-8", newline="\n") as fh:
        for c in cases:
            fh.write(json.dumps({
                "quote": c.quote,
                "chunk_text": c.chunk_text,
                "label": c.label,
                "category": c.category,
                "item_id": c.item_id,
                "ratio": c.ratio,
                "expected_at_threshold": c.expected,
            }, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")


def write_selection_json(sel: SelectionResult, path: Path | str) -> None:
    """Byte-stable JSON of the selection with provenance."""
    payload = {
        "task": "P5-T04",
        "decision": "D-P5-02",
        "version": sel.version,
        "threshold": sel.threshold,
        "incumbent": sel.incumbent,
        "kept_incumbent": sel.kept_incumbent,
        "selection_rule": (
            "argmin (false_accepts, false_rejects, |threshold - incumbent|); "
            "false accepts dominate (FR-VER-2 / D-F08 safety first); "
            "incumbent must sit on the curve"
        ),
        "corpus_sha256": sel.corpus_sha256,
        "n_pairs": sel.n_pairs,
        "n_valid": sel.n_valid,
        "n_invalid": sel.n_invalid,
        "point": {
            "threshold": sel.point.threshold,
            "false_accepts": sel.point.false_accepts,
            "false_rejects": sel.point.false_rejects,
            "n_valid": sel.point.n_valid,
            "n_invalid": sel.point.n_invalid,
            "precision": sel.point.precision,
            "recall": sel.point.recall,
            "f1": sel.point.f1,
        },
    }
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pairs", default=str(DEFAULT_PAIRS_PATH))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--version", default=DEFAULT_VERSION)
    parser.add_argument("--incumbent", type=float, default=None,
                        help="incumbent threshold (default: read from config/verification.yaml)")
    parser.add_argument("--band", type=float, default=DEFAULT_BAND)
    args = parser.parse_args(argv)

    if args.incumbent is None:
        from apps.api.verifier.quotes import load_verification_config
        args.incumbent = load_verification_config()["partial_ratio_threshold"]

    pairs = load_pairs(args.pairs)
    scored = [score_pair(p) for p in pairs]
    cands = candidate_thresholds(scored, incumbent=args.incumbent)
    points = sweep(scored, cands)
    corpus_sha = hashlib.sha256(Path(args.pairs).read_bytes()).hexdigest()
    sel = select_threshold(points, incumbent=args.incumbent, version=args.version, corpus_sha256=corpus_sha)
    cases = regression_cases(scored, threshold=sel.threshold, band=args.band)
    band_empty = not cases
    if band_empty:
        # wide separation gap: nothing sits within +/-band of the boundary;
        # ship the closest pair per side so the regression artifact is never vacuous
        cases = nearest_boundary_pairs(scored, threshold=sel.threshold)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    curve_path = out_dir / "quote_threshold_curve.csv"
    cases_path = out_dir / "quote_regression_cases.jsonl"
    sel_path = out_dir / "quote_selection.json"
    write_curve_csv(points, curve_path)
    write_regression_jsonl(cases, cases_path)
    write_selection_json(sel, sel_path)
    print(json.dumps({
        "selected_threshold": sel.threshold,
        "kept_incumbent": sel.kept_incumbent,
        "version": sel.version,
        "n_pairs": sel.n_pairs,
        "point": {
            "false_accepts": sel.point.false_accepts,
            "false_rejects": sel.point.false_rejects,
            "precision": sel.point.precision,
            "recall": sel.point.recall,
        },
        "n_regression_cases": len(cases),
        "regression_band_empty": band_empty,
        "artifacts": {"curve_csv": str(curve_path), "cases": str(cases_path), "selection": str(sel_path)},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())