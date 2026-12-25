"""P5-T02 full evaluation driver: gold + answer corpus -> complete metrics.

Reads the frozen gold JSONL and a P4-style answer corpus (records written
by :mod:`packages.eval.run_answer_draft`), computes the complete PRD §4
metric suite via :mod:`packages.eval.metrics`, reconciles every aggregate
against the per-question rows, and assembles the ``eval_runs`` row
(config hash, git SHA, metrics JSON with dataset/model/prompt identities).

Provenance is mandatory (D-F10): the run fails explicitly when the config
hash is empty, the git SHA is unavailable, or model/prompt identities are
missing from the corpus traces — a run without provenance is never stored.

LLM-free: no gateway, no judge calls. Judge scores (Ultra) are an optional
input file; without them answer correctness is reported ``not_judged``.
Writing the ``eval_runs`` row happens only with an explicit ``--dsn``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from packages.eval.metrics import compute_full_metrics, reconcile
from packages.eval.retrieval_metrics import DEFAULT_K
from packages.eval.run_retrieval import config_hash, git_head_sha, write_eval_run
from packages.eval.schemas import (
    ProvenanceError,
    validate_judge_scores,
    validate_provenance,
    validate_records,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"
DEFAULT_CORPUS_PATH = REPO_ROOT / "proof" / "P4" / "corpus.jsonl"
DEFAULT_CONFIG_DIR = REPO_ROOT / "config"


def load_jsonl(path: Path | str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def file_sha256(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_provenance(
    config_dir: Path | str,
    gold_path: Path | str,
    corpus_path: Path | str,
    records: Sequence[dict[str, Any]],
    *,
    git_sha: str | None = None,
) -> dict[str, Any]:
    """Assemble and validate the eval-run provenance block; fail explicitly."""
    models: dict[str, set[str]] = {}
    prompt_versions: set[str] = set()
    for record in records:
        trace = record.get("trace") or {}
        for role, model in (trace.get("models") or {}).items():
            if model:
                models.setdefault(role, set()).add(str(model))
        prompt_version = (trace.get("rewrite") or {}).get("prompt_version")
        if prompt_version:
            prompt_versions.add(str(prompt_version))
    provenance = {
        "config_hash": config_hash(config_dir),
        "git_sha": git_sha if git_sha is not None else git_head_sha(),
        "gold_path": str(gold_path),
        "gold_sha256": file_sha256(gold_path),
        "corpus_path": str(corpus_path),
        "corpus_sha256": file_sha256(corpus_path),
        "models": {role: ",".join(sorted(values)) for role, values in sorted(models.items())},
        "prompt_versions": sorted(prompt_versions),
    }
    validate_provenance(provenance)
    return provenance


def run_full(
    gold_path: Path | str,
    corpus_path: Path | str,
    config_dir: Path | str,
    *,
    judge_path: Path | str | None = None,
    git_sha: str | None = None,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    """Full pipeline: validate -> provenance -> metrics -> reconcile -> payload."""
    gold_items = load_jsonl(gold_path)
    records = load_jsonl(corpus_path)
    validate_records(records)

    gold_ids = {str(item["id"]) for item in gold_items}
    unknown = [str(record.get("item_id")) for record in records if str(record.get("item_id")) not in gold_ids]
    if unknown:
        raise ValueError(f"corpus records reference unknown gold ids: {sorted(unknown)}")

    # The --gold file is the citation authority (D-P5-06): corpus records embed
    # a gold snapshot written at run time (run_answer_draft); rescoring an older
    # corpus must score against the current frozen gold, never the stale
    # snapshot. For a freshly generated corpus this refresh is a no-op.
    gold_by_id = {str(item["id"]): item for item in gold_items}
    for record in records:
        item = gold_by_id.get(str(record.get("item_id")))
        if item is not None:
            record["gold"] = {
                "expected_answer": item.get("expected_answer"),
                "expected_sources": item.get("expected_sources") or [],
                "answerability": item.get("answerability") or {},
                "review_status": (item.get("review") or {}).get("status"),
            }

    judge_scores = None
    if judge_path is not None:
        judge_scores = validate_judge_scores(load_jsonl(judge_path))

    provenance = build_provenance(config_dir, gold_path, corpus_path, records, git_sha=git_sha)
    report = compute_full_metrics(gold_items, records, judge_scores=judge_scores, k=k)
    payload = report.payload()
    violations = reconcile(payload)
    if violations:
        raise ValueError("aggregate reconciliation failed:\n" + "\n".join(violations))
    return {
        "provenance": provenance,
        "metrics": payload,
    }


def build_eval_run_row(result: dict[str, Any], *, now: str | None = None) -> dict[str, Any]:
    """Assemble the eval_runs row from a completed run (metrics JSON embedded)."""
    from datetime import UTC, datetime

    provenance = result["provenance"]
    metrics_json = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {
        "config_hash": provenance["config_hash"],
        "git_sha": provenance["git_sha"],
        "metrics_json": metrics_json,
        "created_at": now or datetime.now(UTC).isoformat(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P5-T02 full metric run (LLM-free)")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_PATH))
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS_PATH))
    parser.add_argument("--judge", default=None, help="judge scores JSONL ({item_id, score})")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_DIR))
    parser.add_argument("--git-sha", default=None)
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument("--out", default=None, help="write the full result JSON here")
    parser.add_argument("--dsn", default=None, help="PostgreSQL DSN to store the eval_runs row")
    args = parser.parse_args(argv)

    try:
        result = run_full(
            args.gold,
            args.corpus,
            args.config,
            judge_path=args.judge,
            git_sha=args.git_sha,
            k=args.k,
        )
    except (ProvenanceError, ValueError) as error:
        print(f"run failed: {error}", file=sys.stderr)
        return 2

    payload = json.dumps(result, sort_keys=True, indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    if args.dsn:
        row = build_eval_run_row(result)
        run_id = write_eval_run(args.dsn, row)
        print(f"stored eval_runs id {run_id}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
