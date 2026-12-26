"""P5-T05 live ablation driver: the retrieval grid on the frozen final_v1 gold.

Runs the P3-T08 stage-toggle harness (:mod:`packages.eval.ablate_retrieval`)
over the **final_v1** gold set (rev-3, 100 items) against the live stack:

- corpus: the 13 landed gold documents (collection id 1) in Qdrant
  ``citerag_gold_chunks`` and the PostgreSQL lexical/tsv index — the same
  index the row-23 bundled run scored against;
- embed + rerank: **local** NVFP4 vLLM endpoints (D-P4-04/D-P4-05) → the
  retrieval grid spends **zero** hosted calls; ``MAX_HOSTED_CALLS`` stays as
  a conservative plan gate;
- outputs: per-config trace JSONL, metrics/errors/stage-latency JSON, a
  retrieval slice of ``ablation_metrics.csv``, and one ``eval_runs`` row per
  config under ``proof/P5/ablation_runs/``.

Authorization follows the P3-T08 pattern: a ``fixtures_only: false`` settings
file beneath ``storage/`` plus ``CITERAG_ALLOW_LIVE_NIM=true`` and
``CITERAG_LIVE_CALL_REASON`` equal to :data:`LIVE_REASON`. ``NVIDIA_API_KEY``
comes from the environment or the repo ``.env`` and is never printed.

The verifier-off and single-parse ablations are separate procedures (they need
hosted answer calls / a re-ingest into a separate collection); this driver
covers the retrieval grid only.
"""
from __future__ import annotations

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
GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"
CONFIG_NAMES = ["baseline", "no_rerank", "no_hybrid_dense", "no_hybrid_lexical"]
RESULTS_DIR = Path(
    os.environ.get("CITERAG_P5_ABLATIONS", str(REPO_ROOT / "proof" / "P5" / "ablation_runs"))
)
LIVE_SETTINGS = REPO_ROOT / "storage" / "p5-t05-live.yaml"
LIVE_SETTINGS_DEFAULT = (
    "environment: development\n"
    "fixtures_only: false\n"
    "development_user_id: p5-t05-live\n"
    "log_level: INFO\n"
)
LIVE_REASON = "P5-T05 ablations on the frozen final_v1 gold set"
# Conservative plan gate: embed/rerank are local since D-P4-04/05, so the real
# hosted spend is 0; the gate mirrors the P3-T08 ceiling (4 embed + 300 rerank).
MAX_HOSTED_CALLS = 304

from apps.api.config import Settings, load_settings  # noqa: E402
from apps.api.db import migrate  # noqa: E402
from apps.api.hosted_calls import HostedCallError  # noqa: E402
from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.nim_gateway.local_embed import (  # noqa: E402
    LOCAL_EMBED_MODEL,
    EmbedRoutingGateway,
    LocalEmbedGateway,
)
from apps.api.nim_gateway.local_rerank import (  # noqa: E402
    LOCAL_RERANK_MODEL,
    LocalRerankGateway,
)
from apps.api.nim_gateway.rate_limit import CallLedger  # noqa: E402
from apps.api.nim_gateway.resilience import HostedCallGateway, load_gateway_controls  # noqa: E402
from apps.api.nim_gateway.transport import HttpxSender  # noqa: E402
from apps.api.repositories.vector_store import QdrantStore  # noqa: E402
from apps.api.services.retrieval.lexical import PsycopgLexicalRepository  # noqa: E402
from apps.api.services.retrieval.service import PsycopgDocumentScopeRepository  # noqa: E402
from packages.eval.ablate_all import metrics_csv_rows  # noqa: E402
from packages.eval.ablate_retrieval import (  # noqa: E402
    CONFIGS,
    PipelineDeps,
    batch_embed_queries,
    check_quota,
    plan_gateway_calls,
    run_config,
)
from packages.eval.error_analysis import analyze_errors, records_from_query_runs  # noqa: E402
from packages.eval.retrieval_metrics import DEFAULT_K, report_to_json  # noqa: E402
from packages.eval.run_retrieval import (  # noqa: E402
    DEFAULT_CONFIG_DIR,
    config_hash,
    git_head_sha,
    load_gold_items,
    write_eval_run,
)
from scripts.run_p3_t08_ablations import (  # noqa: E402
    CountingSender,
    _block_texts,
    _chunk_texts,
    _ensure_api_key,
    _ledger_summary,
    _stage_latency,
)


def _load_live_settings() -> Settings:
    if not LIVE_SETTINGS.exists():
        LIVE_SETTINGS.write_text(LIVE_SETTINGS_DEFAULT, encoding="utf-8")
    if LIVE_SETTINGS.parent.resolve() != (REPO_ROOT / "storage").resolve():
        raise HostedCallError("Live settings must live beneath storage/")
    settings: Settings = load_settings(LIVE_SETTINGS)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    if not settings.allow_live_nim:
        raise HostedCallError("CITERAG_ALLOW_LIVE_NIM must be true")
    if settings.live_call_reason != LIVE_REASON:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {LIVE_REASON!r}")
    if not settings.nim_api_key:
        raise HostedCallError("NVIDIA_API_KEY is missing")
    return settings


def main() -> int:
    # -- offline phase: data, quota plan, identity (zero hosted calls) --------
    gold_items = load_gold_items(GOLD_PATH)
    if len(gold_items) != 100:
        raise SystemExit(f"expected the frozen 100-item final_v1 gold set, got {len(gold_items)}")
    chunk_texts = _chunk_texts()
    if len(chunk_texts) != 56:
        raise SystemExit(f"expected 56 gold-corpus chunk texts, got {len(chunk_texts)}")
    block_texts = _block_texts()

    plan = plan_gateway_calls(CONFIG_NAMES, n_items=len(gold_items), batch_limit=32)
    check_quota(plan, max_hosted_calls=MAX_HOSTED_CALLS)
    print("quota plan:", json.dumps(plan, sort_keys=True))

    git_sha = git_head_sha()
    cfg_hash = config_hash(DEFAULT_CONFIG_DIR)
    print(f"git_sha={git_sha} config_hash={cfg_hash}")

    # -- live authorization gates --------------------------------------------
    _ensure_api_key()
    settings = _load_live_settings()
    controls = load_gateway_controls()
    batch_limit = controls.embed_batch_limit
    plan = plan_gateway_calls(CONFIG_NAMES, n_items=len(gold_items), batch_limit=batch_limit)
    check_quota(plan, max_hosted_calls=MAX_HOSTED_CALLS)

    ledger = CallLedger()
    sender = CountingSender(HttpxSender(settings, expected_reason=LIVE_REASON))
    hosted_gateway = HostedCallGateway(
        sender, controls=controls, secrets=(settings.nim_api_key,), ledger=ledger
    )
    local_embed = LocalEmbedGateway()
    local_rerank = LocalRerankGateway()
    gateway = EmbedRoutingGateway(
        hosted=hosted_gateway, local_embed=local_embed, local_rerank=local_rerank
    )
    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    store.ensure_collection(COLLECTION)

    deps = PipelineDeps(
        gateway=gateway,
        store=store,
        lexical_repo=PsycopgLexicalRepository(PG_DSN),
        scope_repo=PsycopgDocumentScopeRepository(PG_DSN),
        collection_id=COLLECTION_ID,
        collection_name=COLLECTION,
        chunk_texts=chunk_texts,
    )

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now(UTC).isoformat()
    per_config: dict[str, dict[str, Any]] = {}
    run_started = time.perf_counter()

    try:
        applied = migrate.up(PG_DSN)
        print(f"migrations applied: {applied or 'none'}")

        cache_path = RESULTS_DIR / "query_vectors.json"
        query_vectors_by_item: dict[str, list[float]] = {}
        if cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("model") == LOCAL_EMBED_MODEL and len(cached.get("vectors", {})) == len(gold_items):
                query_vectors_by_item = {k: [float(x) for x in v] for k, v in cached["vectors"].items()}
                print(f"loaded {len(query_vectors_by_item)} cached query vectors from {cache_path}")
        if len(query_vectors_by_item) < len(gold_items):
            missing = [item for item in gold_items if str(item["id"]) not in query_vectors_by_item]
            vectors = batch_embed_queries(
                [str(item["question"]) for item in missing], gateway, batch_limit=batch_limit
            )
            for item, vector in zip(missing, vectors):
                query_vectors_by_item[str(item["id"])] = vector
            cache_path.write_text(
                json.dumps({"model": LOCAL_EMBED_MODEL, "vectors": query_vectors_by_item}, sort_keys=True),
                encoding="utf-8",
            )
            print(f"embedded {len(missing)} queries (local, cached)")

        for name in CONFIG_NAMES:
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
            (RESULTS_DIR / f"metrics_{name}.json").write_text(report_to_json(report) + "\n", encoding="utf-8")

            records = records_from_query_runs(name, result.runs_by_item)
            page_hits = {m.item_id: m.page_hit for m in report.per_item if m.page_hit is not None}
            errors = analyze_errors(
                gold_items,
                records,
                chunk_texts,
                k=DEFAULT_K,
                page_hits_by_item=page_hits,
                block_texts=block_texts,
            )
            (RESULTS_DIR / f"errors_{name}.json").write_text(errors.to_json() + "\n", encoding="utf-8")
            latency = _stage_latency(result.runs_by_item)
            (RESULTS_DIR / f"stage_latency_{name}.json").write_text(
                json.dumps(latency, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )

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
                        "gold_dataset": "final_v1",
                        "ablation": "p5-t05-retrieval",
                        "quota_plan": plan,
                        "created_at": created_at,
                        "metrics": json.loads(report_to_json(report)),
                        "error_counts": errors.counts,
                    },
                    sort_keys=True,
                ),
                "created_at": created_at,
            }
            run_id = write_eval_run(PG_DSN, row)
            per_config[name] = {
                "report": report,
                "errors": errors,
                "latency": latency,
                "gateway_calls": result.gateway_calls,
                "wall_s": wall_s,
                "eval_run_id": run_id,
            }
            print(
                f"{name}: chunkR@8={report.recall_at_k_chunk} pageR@8={report.recall_at_k_page} "
                f"mrr={report.mrr} calls={result.gateway_calls} eval_run_id={run_id} wall={wall_s:.1f}s"
            )

        total_wall = time.perf_counter() - run_started
        quota_usage = {
            "plan": plan,
            "max_hosted_calls": MAX_HOSTED_CALLS,
            "http_attempts": sender.attempts,
            "ledger": _ledger_summary(ledger),
            "total_wall_s": round(total_wall, 1),
            "created_at": created_at,
            "embed_model": LOCAL_EMBED_MODEL,
            "rerank_model": LOCAL_RERANK_MODEL,
            "hosted_note": "embed/rerank are local (D-P4-04/D-P4-05): zero hosted spend",
        }
        (RESULTS_DIR / "quota_usage.json").write_text(
            json.dumps(quota_usage, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        (RESULTS_DIR / "retrieval_manifest.json").write_text(
            json.dumps(
                {
                    "git_sha": git_sha,
                    "cfg_hash": cfg_hash,
                    "created_at": created_at,
                    "gold": "final_v1 rev-3",
                    "configs": {
                        name: {
                            "eval_run_id": per_config[name]["eval_run_id"],
                            "gateway_calls": per_config[name]["gateway_calls"],
                            "wall_s": round(per_config[name]["wall_s"], 1),
                        }
                        for name in CONFIG_NAMES
                    },
                },
                sort_keys=True,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        csv_text = metrics_csv_rows(
            {
                name: {
                    "recall_at_k": per_config[name]["report"].recall_at_k_chunk,
                    "mrr": per_config[name]["report"].mrr,
                    "correctness": None,
                }
                for name in CONFIG_NAMES
            }
        )
        (RESULTS_DIR / "ablation_metrics_retrieval.csv").write_text(csv_text, encoding="utf-8")
        print(f"wrote retrieval ablation artifacts under {RESULTS_DIR}")
        return 0
    finally:
        sender.close()
        local_embed.close()
        local_rerank.close()


if __name__ == "__main__":
    raise SystemExit(main())