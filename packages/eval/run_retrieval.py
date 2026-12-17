"""P3-T07 retrieval evaluation runner: gold set + stored traces -> eval_runs row.

Reads the gold JSONL (``packages/eval/gold/draft_v1.jsonl``) and a trace JSONL
(one ``{"item_id": ..., "candidates": [...]}`` record per query, in stored
rerank order), computes chunk/page Recall@8 and MRR with
:mod:`packages.eval.retrieval_metrics`, and assembles the PRD §8 ``eval_runs``
row (config hash, git SHA, metrics JSON, created timestamp).

The runner is LLM-free: no gateway, no hosted calls, no network. Writing the
row to PostgreSQL happens only when a DSN is supplied explicitly
(``--dsn``); offline runs emit the report JSON to stdout or ``--out``.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.eval.retrieval_metrics import DEFAULT_K, compute_metrics, report_to_json

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "draft_v1.jsonl"
DEFAULT_CONFIG_DIR = REPO_ROOT / "config"


def load_gold_items(path: Path | str) -> list[dict[str, Any]]:
    """Load gold items from a JSONL file, preserving file order."""
    items: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def load_traces(path: Path | str) -> dict[str, list[dict[str, Any]]]:
    """Load stored traces keyed by item id; duplicate ids raise (ambiguous replay)."""
    traces: dict[str, list[dict[str, Any]]] = {}
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            item_id = str(record["item_id"])
            if item_id in traces:
                raise ValueError(f"duplicate trace record for item {item_id}")
            candidates = record.get("candidates") or []
            if not isinstance(candidates, list):
                raise ValueError(f"trace for {item_id} must carry a candidates list")
            traces[item_id] = candidates
    return traces


def config_hash(config_dir: Path | str) -> str:
    """Stable sha256 over every file under the config directory, sorted by path.

    Any change to any frozen config file changes the hash (D-F10
    reproducibility: each eval run records the config hash).
    """
    root = Path(config_dir)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(path.read_bytes())
    return digest.hexdigest()


def git_head_sha(
    cwd: Path | str = REPO_ROOT,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> str:
    """Current git HEAD SHA; ``unknown`` when git is unavailable (never fails a run)."""
    try:
        result = runner(
            ["git", "rev-parse", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if result.returncode != 0:
        return "unknown"
    return result.stdout.strip() or "unknown"


def build_eval_run(
    gold_path: Path | str,
    traces_path: Path | str,
    config_dir: Path | str,
    *,
    git_sha: str | None = None,
    now: datetime | None = None,
    k: int = DEFAULT_K,
) -> dict[str, Any]:
    """Assemble one eval_runs row (PRD §8): config hash, git SHA, metrics JSON, created_at."""
    gold_items = load_gold_items(gold_path)
    traces = load_traces(traces_path)
    report = compute_metrics(gold_items, traces, k=k)
    return {
        "config_hash": config_hash(config_dir),
        "git_sha": git_sha if git_sha is not None else git_head_sha(),
        "metrics_json": report_to_json(report),
        "created_at": (now or datetime.now(UTC)).isoformat(),
    }


def write_eval_run(dsn: str, row: dict[str, Any]) -> int:
    """Insert one eval_runs row and return its id (psycopg imported lazily)."""
    import psycopg  # lazy: offline runs never import the driver

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO eval_runs (config_hash, git_sha, metrics_json, created_at) "
                "VALUES (%s, %s, %s::jsonb, %s) RETURNING id",
                (row["config_hash"], row["git_sha"], row["metrics_json"], row["created_at"]),
            )
            run_id = int(cur.fetchone()[0])
        conn.commit()
    return run_id


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="P3-T07 LLM-free retrieval metrics run")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_PATH))
    parser.add_argument("--traces", required=True)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_DIR))
    parser.add_argument("--git-sha", default=None)
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument("--out", default=None, help="write the eval_runs row JSON here")
    parser.add_argument("--dsn", default=None, help="PostgreSQL DSN to store the eval_runs row")
    args = parser.parse_args(argv)

    row = build_eval_run(args.gold, args.traces, args.config, git_sha=args.git_sha, k=args.k)
    payload = json.dumps(row, sort_keys=True, indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    if args.dsn:
        run_id = write_eval_run(args.dsn, row)
        print(f"stored eval_runs id {run_id}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())