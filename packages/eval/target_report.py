"""P5-T07 baseline target report: check the eight §4 metrics against their targets.

Reads committed eval-run index rows (``proof/P5/eval_run_rows.jsonl``), picks the
baseline row (the judged bundled run, row 24), and verifies every §4 target from
TASKS.md P5-T07 step 1:

- Recall@8 >= 0.90          (chunk level; page level mirrored)
- MRR >= 0.75
- Citation precision >= 0.95
- Citation recall >= 0.98
- Unsupported claim rate <= 3%
- Refusal accuracy >= 0.90
- Answer correctness >= 0.85
- Query latency p95 <= 30 s

The report links the raw eval rows and per-item traces so a reviewer can walk
from any number to its source. Metric misses are *not* silently accepted: the
CLI exits non-zero when a target fails, and every miss must be dispositioned
under D-P5-03 in ``proof/P5/target_decisions.md`` before the P5 gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# metric key in key_metrics -> (target, comparison, human label)
TARGETS: dict[str, tuple[float, str, str]] = {
    "recall_at_k_chunk": (0.90, ">=", "Recall@8 (chunk)"),
    "mrr": (0.75, ">=", "MRR"),
    "citation_precision": (0.95, ">=", "Citation precision"),
    "citation_recall": (0.98, ">=", "Citation recall"),
    "unsupported_claim_rate": (0.03, "<=", "Unsupported claim rate"),
    "refusal_accuracy": (0.90, ">=", "Refusal accuracy"),
    "answer_correctness": (0.85, ">=", "Answer correctness"),
    "latency_answer_total_p95_ms": (30000.0, "<=", "Latency p95 (answer total, ms)"),
}

TRACE_PATH = "proof/P5/bundled_run/corpus.jsonl"
ANSWERS_PATH = "proof/P5/bundled_run/answers/"


@dataclass(frozen=True)
class TargetResult:
    metric: str
    label: str
    target: float
    op: str
    value: float | None
    passed: bool


def load_rows(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def find_row(rows: list[dict[str, Any]], eval_runs_id: int) -> dict[str, Any]:
    for row in rows:
        if row.get("eval_runs_id") == eval_runs_id:
            return row
    raise KeyError(f"eval_runs_id {eval_runs_id} not found in rows")


def _passes(value: float | None, target: float, op: str) -> bool:
    if value is None:
        return False
    return value >= target if op == ">=" else value <= target


def check_targets(row: dict[str, Any]) -> list[TargetResult]:
    key_metrics = row.get("key_metrics", {})
    results: list[TargetResult] = []
    for metric, (target, op, label) in TARGETS.items():
        value = key_metrics.get(metric)
        results.append(
            TargetResult(
                metric=metric,
                label=label,
                target=target,
                op=op,
                value=value,
                passed=_passes(value, target, op),
            )
        )
    return results


def _fmt(value: float | None, metric: str) -> str:
    if value is None:
        return "missing"
    if metric == "latency_answer_total_p95_ms":
        return f"{value / 1000:.2f} s"
    return f"{value:.4f}"


def render_markdown(row: dict[str, Any], rows_path: str | Path = "proof/P5/eval_run_rows.jsonl") -> str:
    results = check_targets(row)
    provenance = row.get("provenance", {})
    counts = row.get("key_metrics", {}).get("counts", {})
    judge = row.get("judge", {})
    language_means = judge.get("language_means", {})
    lines: list[str] = []
    lines.append(f"## §4 target check — eval_runs row {row.get('eval_runs_id')}")
    lines.append("")
    lines.append(f"Raw rows: `{rows_path}` · traces: `{TRACE_PATH}` · answers: `{ANSWERS_PATH}`")
    lines.append(
        f"Provenance: git `{provenance.get('git_sha', '?')}`, config hash "
        f"`{provenance.get('config_hash', '?')}`"
    )
    lines.append("")
    lines.append("| Metric | Target | Value | Verdict |")
    lines.append("|---|---|---|---|")
    for r in results:
        verdict = "PASS" if r.passed else "**FAIL**"
        lines.append(
            f"| {r.label} (`{r.metric}`) | {r.op} {_fmt(r.target, r.metric)} "
            f"| {_fmt(r.value, r.metric)} | {verdict} |"
        )
    lines.append("")
    if counts:
        lines.append(
            f"Denominators: {counts.get('records', '?')} records → {counts.get('answers', '?')} answers, "
            f"{counts.get('refusals', '?')} refusals, {counts.get('failures', '?')} failures."
        )
        lines.append("")
    if language_means:
        lines.append("Per-language answer correctness:")
        lines.append("")
        for lang, info in language_means.items():
            lines.append(f"- {lang}: {info.get('mean'):.4f} (n={info.get('n')})")
        lines.append("")
    failed = [r for r in results if not r.passed]
    if failed:
        lines.append(
            f"**{len(failed)} target(s) FAIL** — each miss must be dispositioned under "
            "D-P5-03 in `proof/P5/target_decisions.md` before the P5 gate."
        )
    else:
        lines.append("All eight targets PASS. No recalibration required (D-P5-03: no miss to record).")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", default="proof/P5/eval_run_rows.jsonl")
    parser.add_argument("--row-id", type=int, default=24)
    parser.add_argument("--out", default=None, help="optional file to write the markdown table to")
    args = parser.parse_args(argv)

    rows = load_rows(args.rows)
    row = find_row(rows, args.row_id)
    md = render_markdown(row, rows_path=args.rows)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    results = check_targets(row)
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())