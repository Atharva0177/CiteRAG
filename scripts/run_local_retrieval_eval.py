"""Zero-quota retrieval evaluation of the local NVFP4 embed vectors (D-P4-04).

Re-measures retrieval over the re-landed gold index with the **local** embed
endpoint and compares against the recorded P3-T08 baseline. Only configs that
spend **zero hosted calls** run here:

- ``no_rerank`` — the frozen hybrid pipeline (dense + lexical + RRF) with the
  rerank stage off. This is the one P3 config with ``rerank=False``, so its
  metrics are directly comparable to the P3 baseline (Recall@8 1.0000, MRR
  0.8801). Every embed call goes to the local vLLM endpoint; the lexical stage
  is PostgreSQL; the rerank model never sees a request.
- ``dense_local`` — a diagnostic dense-only variant (no fusion, no rerank)
  that isolates the dense channel's quality under the new vectors. It has no
  P3 counterpart (P3's dense ablation kept rerank on) and is labelled as a
  new config everywhere it is recorded.

The P3 driver (``scripts/run_p3_t08_ablations.py``) is deliberately untouched:
its 300 hosted rerank calls need explicit quota approval and its proof
artifacts under ``proof/P3/results/`` are historical. This script writes fresh
artifacts under ``proof/embed_local/retrieval_eval/`` and inserts new
``eval_runs`` rows (config hash + git SHA) when ``--write-eval-runs`` is given.

Usage::

    python scripts/run_local_retrieval_eval.py                # artifacts only
    python scripts/run_local_retrieval_eval.py --write-eval-runs

Requires PostgreSQL (``CITERAG_PG_DSN``), Qdrant (``CITERAG_QDRANT_URL``), and
the local embed server. No ``NVIDIA_API_KEY``, no hosted gateway, no quota.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PG_DSN = os.environ.get("CITERAG_PG_DSN", "postgresql://postgres@127.0.0.1:55440/citerag_gold")
QDRANT_URL = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
COLLECTION = "citerag_gold_chunks"
COLLECTION_ID = 1
DEFAULT_CONFIG_DIR = REPO_ROOT / "config"
GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "draft_v1.jsonl"
RESULTS_DIR = REPO_ROOT / "proof" / "embed_local" / "retrieval_eval"
P3_RESULTS_DIR = REPO_ROOT / "proof" / "P3" / "results"

from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL, LocalEmbedGateway  # noqa: E402
from apps.api.repositories.vector_store import QdrantStore  # noqa: E402
from apps.api.services.retrieval.lexical import PsycopgLexicalRepository  # noqa: E402
from apps.api.services.retrieval.service import PsycopgDocumentScopeRepository  # noqa: E402
from packages.eval.ablate_retrieval import (  # noqa: E402
    CONFIGS,
    PipelineDeps,
    StageConfig,
    batch_embed_queries,
    run_config,
)
from packages.eval.retrieval_metrics import report_to_json  # noqa: E402
from packages.eval.run_retrieval import (  # noqa: E402
    config_hash,
    git_head_sha,
    load_gold_items,
    write_eval_run,
)

# Diagnostic dense-only config (no P3 counterpart; registered locally so
# run_config's CONFIGS lookup works). Not a production pipeline change.
CONFIGS["dense_local"] = StageConfig("dense_local", dense=True, lexical=False, fuse=False, rerank=False)
LOCAL_CONFIGS = ["no_rerank", "dense_local"]


def _load_p3_baseline() -> dict[str, Any]:
    """P3-T08 recorded metrics for the configs we compare against, if present."""

    out: dict[str, Any] = {}
    for name in LOCAL_CONFIGS:
        path = P3_RESULTS_DIR / f"metrics_{name}.json"
        if path.is_file():
            out[name] = json.loads(path.read_text(encoding="utf-8"))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--write-eval-runs",
        action="store_true",
        help="insert one eval_runs row per config (needs the PostgreSQL DSN)",
    )
    args = parser.parse_args(argv)

    gold_items = load_gold_items(GOLD_PATH)
    if len(gold_items) != 100:
        raise SystemExit(f"expected the frozen 100-item draft gold set, got {len(gold_items)}")

    git_sha = git_head_sha()
    cfg_hash = config_hash(DEFAULT_CONFIG_DIR)
    print(f"embed_model={LOCAL_EMBED_MODEL} git_sha={git_sha} config_hash={cfg_hash}")
    print("quota plan: 0 hosted calls (embed is local; no reranking configs)")

    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    store.ensure_collection(COLLECTION)  # validates dimension; collection already re-landed

    gateway = LocalEmbedGateway()  # the only gateway: no hosted role is reachable here
    deps = PipelineDeps(
        gateway=gateway,
        store=store,
        lexical_repo=PsycopgLexicalRepository(PG_DSN),
        scope_repo=PsycopgDocumentScopeRepository(PG_DSN),
        collection_id=COLLECTION_ID,
        collection_name=COLLECTION,
        chunk_texts={},  # only the rerank stage consumes texts; no reranking configs run
    )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now(UTC).isoformat()
    summary: dict[str, Any] = {
        "created_at": created_at,
        "embed_model": LOCAL_EMBED_MODEL,
        "git_sha": git_sha,
        "config_hash": cfg_hash,
        "hosted_calls": 0,
        "collection": COLLECTION,
        "collection_id": COLLECTION_ID,
        "configs": {},
    }

    try:
        # One batched local embed pass, shared across configs (same discipline
        # as the P3 driver, zero quota cost). Vectors cached for retries.
        cache_path = RESULTS_DIR / "query_vectors_local.json"
        query_vectors_by_item: dict[str, list[float]] = {}
        if cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                cached.get("model") == LOCAL_EMBED_MODEL
                and len(cached.get("vectors", {})) == len(gold_items)
            ):
                query_vectors_by_item = {k: [float(x) for x in v] for k, v in cached["vectors"].items()}
                print(f"loaded {len(query_vectors_by_item)} cached local query vectors")
        if len(query_vectors_by_item) < len(gold_items):
            missing = [item for item in gold_items if str(item["id"]) not in query_vectors_by_item]
            started = time.perf_counter()
            vectors = batch_embed_queries(
                [str(item["question"]) for item in missing], gateway, batch_limit=32
            )
            for item, vector in zip(missing, vectors):
                query_vectors_by_item[str(item["id"])] = vector
            cache_path.write_text(
                json.dumps(
                    {"model": LOCAL_EMBED_MODEL, "vectors": query_vectors_by_item}, sort_keys=True
                ),
                encoding="utf-8",
            )
            print(
                f"embedded {len(missing)} queries locally in "
                f"{(time.perf_counter() - started) * 1000:.0f}ms"
            )

        p3_baseline = _load_p3_baseline()
        for name in LOCAL_CONFIGS:
            started = time.perf_counter()
            result = run_config(
                name,
                gold_items,
                deps,
                query_vectors_by_item=query_vectors_by_item,
                traces_path=RESULTS_DIR / f"traces_{name}.jsonl",
            )
            wall_s = time.perf_counter() - started
            report = result.report
            (RESULTS_DIR / f"metrics_{name}.json").write_text(
                report_to_json(report) + "\n", encoding="utf-8"
            )
            entry: dict[str, Any] = {
                "wall_s": round(wall_s, 2),
                "gateway_calls": result.gateway_calls,
                "metrics": json.loads(report_to_json(report)),
            }
            if name in p3_baseline:
                entry["p3_baseline"] = p3_baseline[name]
            if args.write_eval_runs:
                # Same row shape as the P3-T08 driver so rows stay comparable.
                row = {
                    "config_hash": cfg_hash,
                    "git_sha": git_sha,
                    "metrics_json": json.dumps(
                        {
                            "config": name,
                            "stage_config": {
                                "dense": CONFIGS[name].dense,
                                "lexical": CONFIGS[name].lexical,
                                "fuse": CONFIGS[name].fuse,
                                "rerank": CONFIGS[name].rerank,
                            },
                            "gold_dataset": "draft_v1",
                            "quota_plan": {
                                "embed_model": LOCAL_EMBED_MODEL,
                                "embed_batch_calls_local": 4,
                                "hosted_calls": 0,
                            },
                            "created_at": created_at,
                            "metrics": json.loads(report_to_json(report)),
                        },
                        sort_keys=True,
                    ),
                    "created_at": created_at,
                }
                entry["eval_run_id"] = write_eval_run(PG_DSN, row)
            summary["configs"][name] = entry
            metrics = json.loads(report_to_json(report))
            print(
                f"{name}: chunkR@8={metrics['recall_at_k_chunk']} pageR@8={metrics['recall_at_k_page']} "
                f"mrr={metrics['mrr']} hosted_calls={entry['gateway_calls']} wall={entry['wall_s']}s"
                + (f" eval_run_id={entry['eval_run_id']}" if "eval_run_id" in entry else "")
            )
    finally:
        gateway.close()

    (RESULTS_DIR / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {RESULTS_DIR / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())