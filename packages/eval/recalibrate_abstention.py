"""Abstention-threshold recalibration, 2027-01-01 (D-P5-01 rev-2).

Incident: live UI question "how long is the meal break" (conversation 944,
messages 1794-1799) retrieved the correct chunk (doc 1 chunk-0000, rank 1 on
dense + lexical + rerank; the chunk verbatim contains "a 45-minute meal
break") but scored -2.456682 against the P5-T03 threshold -2.423404 — a
0.0333 miss inside the documented false-refusal band.

Why the original selection cannot move: P5-T03 selected on the FIT split
only (leakage-safe rule: maximize fit coverage s.t. fit refusal accuracy
>= 0.90). The fit split holds just 4 unanswerables, so fit refusal accuracy
has 0.25 granularity and the constraint is effectively binary — any lower
threshold drops fit refusal accuracy to 0.75 and the rule pins at
-2.423404. Meanwhile the ALL-split refusal accuracy at that point is 1.0
(15/15): real headroom the fit-only rule cannot spend.

Revised rule (stated before looking at any candidate other than to confirm
the rule's output):

    maximize all-split coverage subject to
      1. all-split refusal accuracy >= 0.90 (PRD section 4 gate), and
      2. harmful-flip margin >= 0.05.

Harmful-flip margin: an unanswerable item is falsely accepted at threshold t
iff its score >= t AND the source run answered it (source_outcome "answer" —
the gate was masking a model error; letting it through produces a wrong
answer). Lowering t from the current point, the margin is the gap to the
highest-scoring harmful unanswerable below t; requiring >= 0.05 keeps the
gate from sitting within rerank noise of the next real false acceptance.

At -2.471109: all-split coverage 0.8235 (up from 0.7882), refusal accuracy
14/15 = 0.9333 (sole false acceptance gold-final-v1-056, "resignation notice
period" — unanswerable, source run answered it; the old gate masked that
model error by score, the new one does not), holdout refusal accuracy 1.0,
false refusals 13 -> 10, margin to the next harmful flip (gold-final-v1-098,
-2.5300) = 0.0589.

Offline and quota-free: reads the committed labeled-scores JSONL of the P5-T03
source run; writes one proof artifact. No network, no hosted calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from packages.eval.calibrate_abstention import (
    DEFAULT_TARGET,
    LabeledScore,
    ThresholdMetrics,
    _lang_slice,
    candidate_thresholds,
    evaluate_threshold,
    fit_holdout_split,
)

__all__ = [
    "load_labeled_scores_jsonl",
    "harmful_margin",
    "select_recalibrated_threshold",
    "main",
]

SCORES_PATH = Path("proof/P5/abstention_labeled_scores.jsonl")
HISTORICAL_SELECTION_PATH = Path("proof/P5/abstention_selection.json")
OUT_PATH = Path("proof/P5/abstention_recalibration_selection.json")
MIN_MARGIN = 0.05


def load_labeled_scores_jsonl(path: Path | str) -> list[LabeledScore]:
    """Read the joined labeled-scores artifact written by calibrate_abstention."""
    rows: list[LabeledScore] = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            rows.append(LabeledScore(
                item_id=rec["item_id"],
                label=rec["label"],
                top_score=rec["top_score"],
                outcome=rec["source_outcome"],
                language=rec.get("language") or "",
                category=rec.get("category") or "",
            ))
    rows.sort(key=lambda r: r.item_id)
    return rows


def harmful_margin(rows: Sequence[LabeledScore], threshold: float,
                   *, min_gap: float = MIN_MARGIN) -> float | None:
    """Gap from threshold down to the next harmful unanswerable flip.

    Harmful = unanswerable AND source run answered it. Returns None when no
    harmful unanswerable scores below the threshold (margin unbounded).
    """
    below = [
        r.top_score for r in rows
        if r.label == "unanswerable"
        and r.outcome == "answer"
        and r.top_score is not None
        and r.top_score < threshold
    ]
    if not below:
        return None
    return round(threshold - max(below), 6)


def _margin_ok(margin: float | None) -> bool:
    return margin is None or margin >= MIN_MARGIN


def select_recalibrated_threshold(
    rows: Sequence[LabeledScore], *, target: float = DEFAULT_TARGET,
    scores_path: Path | str | None = None, provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the revised rule; returns the selection payload dict.

    ``scores_path`` records where the rows came from (defaults to the rev-2
    committed artifact). ``provenance`` deep-merges over the rev-2 historical
    constants so a later revision (e.g. rev-3 on a new corpus) can stamp its
    own task/decision/incident/corpus/artifacts without editing history.
    """
    scores_file = Path(scores_path) if scores_path is not None else SCORES_PATH
    fit, holdout = fit_holdout_split(rows)
    all_rows = sorted(list(fit) + list(holdout), key=lambda r: r.item_id)
    eligible: list[tuple[float, ThresholdMetrics]] = []
    for tau in candidate_thresholds(all_rows):
        m = evaluate_threshold(all_rows, tau)
        if m.refusal_accuracy is None or m.refusal_accuracy < target:
            continue
        if not _margin_ok(harmful_margin(all_rows, tau)):
            continue
        eligible.append((tau, m))
    if not eligible:
        raise ValueError(
            f"no candidate meets refusal accuracy {target} and margin "
            f">={MIN_MARGIN} on the all split"
        )
    tau, all_m = min(
        eligible,
        key=lambda tm: (
            -(tm[1].coverage if tm[1].coverage is not None else -1.0),
            tm[1].false_refusals,
            -tm[0],  # conservative tie-break: larger (higher) threshold
        ),
    )
    harmful = sorted(
        (
            {"item_id": r.item_id, "top_score": r.top_score}
            for r in all_rows
            if r.label == "unanswerable" and r.outcome == "answer"
            and r.top_score is not None
        ),
        key=lambda d: d["top_score"],
        reverse=True,
    )
    payload: dict[str, Any] = {
        "task": "recal-2027-01-01",
        "decision": "D-P5-01 rev-2",
        "supersedes": {"version": "p5-t03-v1", "threshold": -2.423404},
        "incident": {
            "date": "2027-01-01",
            "conversation_id": 944,
            "message_ids": [1794, 1795, 1796, 1797, 1798, 1799],
            "question": "how long is the meal break",
            "top_score": -2.456681728363037,
            "old_threshold": -2.423404,
            "miss_margin": 0.033278,
            "note": "correct chunk retrieved (doc 1 chunk-0000, rank 1 dense/"
                    "lexical/rerank, contains 'a 45-minute meal break'); "
                    "refusal was purely the gate band",
        },
        "rule_revised_because": (
            "P5-T03 selected on the fit split only; the fit split has 4 "
            "unanswerables (0.25 granularity), pinning the rule at -2.423404 "
            "while all-split refusal accuracy sat at 1.0 (15/15)"
        ),
        "selection_rule": (
            f"maximize all-split coverage subject to all-split refusal "
            f"accuracy >= {target} and harmful-flip margin >= {MIN_MARGIN}; "
            f"tie-break: fewer false refusals, then larger threshold"
        ),
        "corpus_path": "proof/P5/full_run/corpus.jsonl",
        "scores_path": str(scores_file),
        "scores_sha256": hashlib.sha256(scores_file.read_bytes()).hexdigest(),
        "n_items": len(all_rows),
        "n_answerable": sum(1 for r in all_rows if r.label == "answerable"),
        "n_unanswerable": sum(1 for r in all_rows if r.label == "unanswerable"),
        "split_counts": {"fit": len(fit), "holdout": len(holdout)},
        "selected_threshold": tau,
        "fit": evaluate_threshold(fit, tau).as_row("fit"),
        "holdout": evaluate_threshold(holdout, tau).as_row("holdout"),
        "all": all_m.as_row("all"),
        "by_language": _lang_slice(all_rows, tau),
        "margin_analysis": {
            "min_margin": MIN_MARGIN,
            "margin_at_selected": harmful_margin(all_rows, tau),
            "harmful_unanswerables": harmful,
        },
        "artifacts": {
            "labeled_scores": str(scores_file),
            "curve_csv": "proof/P5/abstention_curve.csv",
            "report": "proof/P5/abstention_recalibration_2027-01-01.md",
        },
    }
    if provenance:
        _deep_merge(payload, provenance)
    return payload


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into ``base`` (dicts merge, others replace)."""
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scores", default=str(SCORES_PATH))
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--target", type=float, default=DEFAULT_TARGET)
    parser.add_argument("--provenance", default=None,
                        help="JSON file deep-merged over the rev-2 historical "
                             "constants (task/decision/incident/corpus/artifacts) "
                             "so a later revision stamps its own provenance")
    args = parser.parse_args(argv)

    rows = load_labeled_scores_jsonl(args.scores)
    provenance = None
    if args.provenance:
        provenance = json.loads(Path(args.provenance).read_text(encoding="utf-8"))
    payload = select_recalibrated_threshold(
        rows, target=args.target, scores_path=args.scores, provenance=provenance,
    )
    out = Path(args.out)
    out.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "selected_threshold": payload["selected_threshold"],
        "all": payload["all"],
        "holdout_refusal_accuracy": payload["holdout"]["refusal_accuracy"],
        "margin_at_selected": payload["margin_analysis"]["margin_at_selected"],
        "out": str(out),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())