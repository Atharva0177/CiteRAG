"""P5-T03: labeled abstention-threshold calibration (D-P5-01, FR-RET-5).

Joins the rank-1 rerank score of every labeled corpus record to its gold
answerability label, sweeps candidate thresholds **without assuming score
scale** (P0-measured logits are negative, D-P0-05, but the sweep only uses
observed values), and reports the selection curve — coverage, refusal
accuracy, false refusals, false acceptances — at each candidate.

Threshold semantics mirror the production gate exactly
(``apps.api.services.abstention.evaluate_abstention``): the gate refuses
only when ``top_score < threshold`` (equal passes); a missing/unusable top
score refuses (``no_candidates``/``invalid_score`` paths). Predicted
outcomes keep the source run's model/verifier-caused refusals — the source
run had the gate disabled, so enabling the gate can only add refusals.

Leakage safety: items split deterministically by ``sha256(item_id)`` into
fit/holdout halves; the threshold is selected on the **fit** split only
(stated rule: maximize coverage subject to fit refusal accuracy >= target;
tie-break fewer false refusals, then the smaller threshold). The holdout
half is measured at the selected point and reported, never selected on.

Offline and quota-free: this module reads a corpus.jsonl and writes proof
artifacts; no hosted calls anywhere.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "LabeledScore",
    "ThresholdMetrics",
    "SelectionResult",
    "load_labeled_scores",
    "fit_holdout_split",
    "candidate_thresholds",
    "evaluate_threshold",
    "selection_curve",
    "select_threshold",
    "write_labeled_scores",
    "write_curve_csv",
    "main",
]

DEFAULT_CORPUS_PATH = Path("proof/P5/full_run/corpus.jsonl")
DEFAULT_OUT_DIR = Path("proof/P5")
DEFAULT_TARGET = 0.90  # PRD §4 refusal accuracy gate


@dataclass(frozen=True)
class LabeledScore:
    """One labeled item: gold answerability joined to its rank-1 rerank score."""

    item_id: str
    label: str  # "answerable" | "unanswerable"
    top_score: float | None  # rank-1 rerank score; None when unusable/missing
    outcome: str  # source-run outcome: answer | refusal | failure
    language: str
    category: str


@dataclass(frozen=True)
class ThresholdMetrics:
    """Confusion counts + curve metrics at one candidate threshold."""

    threshold: float
    coverage: float | None  # answerables predicted answered / answerables
    refusal_accuracy: float | None  # unanswerables predicted refused / unanswerables
    false_refusals: int  # answerables the gate refuses (top < threshold)
    false_acceptances: int  # unanswerables predicted answered at this threshold
    unanswerable_refused: int  # gate-caused + source-run model-caused refusals
    n_answerable: int
    n_unanswerable: int

    def as_row(self, split: str) -> dict[str, Any]:
        return {
            "split": split,
            "threshold": self.threshold,
            "coverage": self.coverage,
            "refusal_accuracy": self.refusal_accuracy,
            "false_refusals": self.false_refusals,
            "false_acceptances": self.false_acceptances,
            "unanswerable_refused": self.unanswerable_refused,
            "n_answerable": self.n_answerable,
            "n_unanswerable": self.n_unanswerable,
        }


@dataclass(frozen=True)
class SelectionResult:
    """The selected operating point with fit/holdout/all measurements."""

    threshold: float
    target: float
    rule: str
    fit: ThresholdMetrics
    holdout: ThresholdMetrics
    all_rows: ThresholdMetrics


def _top_rerank_score(retrieved: Sequence[dict[str, Any]]) -> float | None:
    """Rank-1 rerank score (never list position); None when unusable."""
    for cand in retrieved:
        if cand.get("rerank_rank") == 1:
            score = cand.get("rerank_score")
            return float(score) if isinstance(score, (int, float)) else None
    vals = [
        float(c.get("rerank_score"))
        for c in retrieved
        if isinstance(c.get("rerank_score"), (int, float))
    ]
    return max(vals) if vals else None


def load_labeled_scores(corpus_path: Path | str) -> list[LabeledScore]:
    """Join every corpus record's rank-1 rerank score to its gold label."""
    rows: list[LabeledScore] = []
    seen: set[str] = set()
    with Path(corpus_path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            item_id = rec["item_id"]
            if item_id in seen:
                raise ValueError(f"duplicate item_id in corpus: {item_id}")
            seen.add(item_id)
            answerability = rec["gold"]["answerability"]
            label = (
                "answerable"
                if answerability.get("chunk") == "answerable"
                and answerability.get("page") == "answerable"
                else "unanswerable"
            )
            rows.append(LabeledScore(
                item_id=item_id,
                label=label,
                top_score=_top_rerank_score(rec.get("trace", {}).get("retrieved") or []),
                outcome=rec.get("outcome") or "failure",
                language=rec.get("language") or "",
                category=rec.get("category") or "",
            ))
    rows.sort(key=lambda r: r.item_id)
    return rows


def fit_holdout_split(rows: Sequence[LabeledScore]) -> tuple[list[LabeledScore], list[LabeledScore]]:
    """Deterministic leakage-safe split: sha256(item_id) parity halves."""
    fit: list[LabeledScore] = []
    holdout: list[LabeledScore] = []
    for r in rows:
        digest = int(hashlib.sha256(r.item_id.encode("utf-8")).hexdigest(), 16)
        (fit if digest % 2 == 0 else holdout).append(r)
    return fit, holdout


def candidate_thresholds(rows: Sequence[LabeledScore]) -> list[float]:
    """Observed-range candidates: midpoints between unique scores + both ends.

    No scale assumption: only values observed in ``rows`` seed the sweep, so
    the curve spans exactly the separation points that can change a decision.
    """
    scores = sorted({r.top_score for r in rows if r.top_score is not None})
    if not scores:
        return []
    span = max(1.0, scores[-1] - scores[0])
    cands = [scores[0] - span, scores[-1] + span]
    for lo, hi in zip(scores, scores[1:]):
        cands.append((lo + hi) / 2)
    rounded = sorted({round(c, 6) for c in cands})
    return rounded


def evaluate_threshold(rows: Sequence[LabeledScore], threshold: float) -> ThresholdMetrics:
    """Confusion counts at one candidate, gate semantics identical to prod.

    Predicted outcome: refusal when the gate refuses (top < threshold, or an
    unusable/missing top score), else the source-run outcome (the run had the
    gate disabled, so model/verifier refusals persist unchanged).
    """
    n_ans = sum(1 for r in rows if r.label == "answerable")
    n_un = sum(1 for r in rows if r.label == "unanswerable")
    false_refusals = 0
    false_acceptances = 0
    unanswerable_refused = 0
    answered_answerable = 0
    for r in rows:
        gate_refuses = r.top_score is None or r.top_score < threshold
        predicted_refusal = gate_refuses or r.outcome == "refusal"
        if r.label == "answerable":
            if gate_refuses:
                false_refusals += 1
            if not predicted_refusal:
                answered_answerable += 1
        else:
            if predicted_refusal:
                unanswerable_refused += 1
            else:
                false_acceptances += 1
    return ThresholdMetrics(
        threshold=round(threshold, 6),
        coverage=(answered_answerable / n_ans) if n_ans else None,
        refusal_accuracy=(unanswerable_refused / n_un) if n_un else None,
        false_refusals=false_refusals,
        false_acceptances=false_acceptances,
        unanswerable_refused=unanswerable_refused,
        n_answerable=n_ans,
        n_unanswerable=n_un,
    )


def selection_curve(rows: Sequence[LabeledScore], *, target: float = DEFAULT_TARGET) -> list[dict[str, Any]]:
    """Every candidate threshold × {fit, holdout, all} curve rows (flat dicts)."""
    fit, holdout = fit_holdout_split(rows)
    out: list[dict[str, Any]] = []
    for tau in candidate_thresholds(rows):
        for split_name, split_rows in (("fit", fit), ("holdout", holdout), ("all", rows)):
            out.append(evaluate_threshold(split_rows, tau).as_row(split_name))
    return out


def select_threshold(
    fit_rows: Sequence[LabeledScore],
    holdout_rows: Sequence[LabeledScore],
    *,
    target: float = DEFAULT_TARGET,
) -> SelectionResult:
    """Stated rule: max fit coverage s.t. fit refusal accuracy >= target.

    Tie-break: fewer fit false refusals, then the smaller threshold. The
    holdout split is measured at the selected point and never selected on.
    Raises ValueError when no candidate meets the target on fit.
    """
    all_rows = sorted(list(fit_rows) + list(holdout_rows), key=lambda r: r.item_id)
    eligible: list[tuple[float, ThresholdMetrics]] = []
    for tau in candidate_thresholds(all_rows):
        m = evaluate_threshold(fit_rows, tau)
        if m.refusal_accuracy is not None and m.refusal_accuracy >= target:
            eligible.append((tau, m))
    if not eligible:
        raise ValueError(
            f"no candidate threshold reaches refusal accuracy {target} on the fit split"
        )
    best_key = min(
        eligible,
        key=lambda tm: (
            -(tm[1].coverage if tm[1].coverage is not None else -1.0),
            tm[1].false_refusals,
            tm[0],
        ),
    )
    tau, fit_m = best_key
    return SelectionResult(
        threshold=tau,
        target=target,
        rule=(
            "maximize fit-split coverage subject to fit-split refusal accuracy "
            f">= {target}; tie-break: fewer false refusals, then smaller threshold"
        ),
        fit=fit_m,
        holdout=evaluate_threshold(holdout_rows, tau),
        all_rows=evaluate_threshold(all_rows, tau),
    )


def write_labeled_scores(rows: Sequence[LabeledScore], path: Path | str) -> None:
    """Byte-stable JSONL: every labeled item, sorted by item_id."""
    with Path(path).open("w", encoding="utf-8") as fh:
        for r in sorted(rows, key=lambda r: r.item_id):
            fh.write(json.dumps({
                "item_id": r.item_id,
                "label": r.label,
                "top_score": r.top_score,
                "source_outcome": r.outcome,
                "language": r.language,
                "category": r.category,
            }, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")


def write_curve_csv(points: Sequence[dict[str, Any]], path: Path | str) -> None:
    """Byte-stable CSV of the full selection curve (split × threshold)."""
    fields = [
        "split", "threshold", "coverage", "refusal_accuracy",
        "false_refusals", "false_acceptances", "unanswerable_refused",
        "n_answerable", "n_unanswerable",
    ]
    with Path(path).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for point in points:
            writer.writerow({k: point[k] for k in fields})


def _lang_slice(rows: Sequence[LabeledScore], threshold: float) -> dict[str, dict[str, Any]]:
    """Per-language metrics at the selected threshold (D-P5-01 requirement)."""
    by_lang: dict[str, list[LabeledScore]] = {}
    for r in rows:
        by_lang.setdefault(r.language or "unknown", []).append(r)
    return {
        lang: evaluate_threshold(lang_rows, threshold).as_row("language")
        for lang, lang_rows in sorted(by_lang.items())
    }


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS_PATH))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--target", type=float, default=DEFAULT_TARGET)
    args = parser.parse_args(argv)

    rows = load_labeled_scores(args.corpus)
    fit, holdout = fit_holdout_split(rows)
    selected = select_threshold(fit, holdout, target=args.target)
    curve = selection_curve(rows, target=args.target)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    scores_path = out_dir / "abstention_labeled_scores.jsonl"
    curve_path = out_dir / "abstention_curve.csv"
    write_labeled_scores(rows, scores_path)
    write_curve_csv(curve, curve_path)

    corpus_sha = hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest()
    payload = {
        "task": "P5-T03",
        "decision": "D-P5-01",
        "corpus_path": args.corpus,
        "corpus_sha256": corpus_sha,
        "target_refusal_accuracy": args.target,
        "selection_rule": selected.rule,
        "n_items": len(rows),
        "n_answerable": sum(1 for r in rows if r.label == "answerable"),
        "n_unanswerable": sum(1 for r in rows if r.label == "unanswerable"),
        "split_counts": {"fit": len(fit), "holdout": len(holdout)},
        "selected_threshold": selected.threshold,
        "fit": selected.fit.as_row("fit"),
        "holdout": selected.holdout.as_row("holdout"),
        "all": selected.all_rows.as_row("all"),
        "by_language": _lang_slice(rows, selected.threshold),
        "artifacts": {
            "labeled_scores": str(scores_path),
            "curve_csv": str(curve_path),
        },
    }
    selection_path = out_dir / "abstention_selection.json"
    selection_path.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "selected_threshold": selected.threshold,
        "all": payload["all"],
        "holdout_refusal_accuracy": selected.holdout.refusal_accuracy,
        "selection_path": str(selection_path),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
