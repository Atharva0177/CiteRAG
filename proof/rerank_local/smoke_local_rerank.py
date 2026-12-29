#!/usr/bin/env python
"""Local rerank smoke — D-P4-05 parity evidence, zero hosted quota.

Probes the live local vLLM rerank server (http://127.0.0.1:8002) through the
production adapter (``LocalRerankGateway``) and records, per D-P4-05:

1. health + served model identity;
2. one-pair ordering sanity (relevant doc beats irrelevant doc);
3. determinism (same batch twice -> identical logits);
4. batch-30 latency + non-increasing rankings;
5. ``/rerank`` vs per-pair ``/classify`` cross-check (the model card's only
   documented /rerank caveat is image-placeholder handling; text-only must
   agree);
6. GPU memory footprint measured, not assumed (nvidia-smi before/after).

Usage (repo root, cv env, server already up via scripts/local_model_ctl.py):
    PYTHONPATH=E:/RAG python -I proof/rerank_local/smoke_local_rerank.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import httpx  # noqa: E402

from apps.api.nim_gateway.local_rerank import (  # noqa: E402
    LOCAL_RERANK_MODEL,
    LocalRerankGateway,
)

CLASSIFY_URL = "http://127.0.0.1:8002/classify"
QUERY = "What is the installed solar capacity in Karnataka?"
RELEVANT = (
    "Karnataka's installed solar capacity reached 4.5 GW by 2024, led by the "
    "Pavagada and Kurnul ground-mounted plants."
)
IRRELEVANT = (
    "The Bidari arhat rest house on the Kumta Paradis plateau serves trekkers "
    "with basic meals and water."
)
FILLER = [
    f"Neutral corpus sentence number {i} about irrigation, roads, and schools "
    f"in southern districts, unrelated to solar capacity."
    for i in range(28)
]


def gpu_mib() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return int(out.stdout.strip().splitlines()[0])
    except Exception:
        return None


def nvidia_body(texts: list[str], query: str = QUERY) -> dict:
    return {
        "model": "nvidia/nemotron-3.5-rerank-8b",
        "query": {"text": query},
        "passages": [{"text": t} for t in texts],
        "truncate": "NONE",
    }


def main() -> int:
    report: dict = {"model": LOCAL_RERANK_MODEL, "checks": {}}
    gpu_before = gpu_mib()

    # 1. health
    with httpx.Client(trust_env=False, timeout=10.0) as client:
        health = client.get("http://127.0.0.1:8002/health")
    report["checks"]["health"] = {"status": health.status_code}
    if health.status_code != 200:
        print(json.dumps(report, indent=2))
        return 1

    gw = LocalRerankGateway()
    try:
        # 2. ordering sanity
        started = time.perf_counter()
        result = gw.call("rerank", nvidia_body([IRRELEVANT, RELEVANT]))
        single_ms = round((time.perf_counter() - started) * 1000.0, 1)
        assert result.ok, f"single-pair call failed: {result.error}"
        rankings = result.body["rankings"]
        report["checks"]["ordering"] = {
            "ok": result.ok,
            "latency_ms": single_ms,
            "model_echoed": result.body["model"],
            "top_index": rankings[0]["index"],
            "top_logit": rankings[0]["logit"],
            "bottom_logit": rankings[-1]["logit"],
            "relevant_wins": rankings[0]["index"] == 1,
            "logits": [r["logit"] for r in rankings],
        }

        # 3. determinism (same batch twice)
        texts = [RELEVANT, IRRELEVANT] + FILLER
        first = gw.call("rerank", nvidia_body(texts))
        second = gw.call("rerank", nvidia_body(texts))
        assert first.ok and second.ok, "determinism calls failed"
        logits_first = [r["logit"] for r in first.body["rankings"]]
        logits_second = [r["logit"] for r in second.body["rankings"]]
        report["checks"]["determinism"] = {
            "identical": logits_first == logits_second,
            "max_abs_diff": max(
                abs(a - b) for a, b in zip(logits_first, logits_second)
            ),
        }

        # 4. batch-30
        started = time.perf_counter()
        batch = gw.call("rerank", nvidia_body(texts))
        batch_ms = round((time.perf_counter() - started) * 1000.0, 1)
        assert batch.ok, f"batch-30 call failed: {batch.error}"
        batch_logits = [r["logit"] for r in batch.body["rankings"]]
        report["checks"]["batch30"] = {
            "ok": batch.ok,
            "latency_ms": batch_ms,
            "count": len(batch_logits),
            "non_increasing": all(
                a >= b for a, b in zip(batch_logits, batch_logits[1:])
            ),
            "unique_indices": len({r["index"] for r in batch.body["rankings"]}),
        }

        # 5. /rerank vs /classify cross-check (3 pairs, raw logits)
        with httpx.Client(trust_env=False, timeout=60.0) as client:
            classify_logits = []
            for text in (RELEVANT, IRRELEVANT, FILLER[0]):
                payload = {
                    "model": LOCAL_RERANK_MODEL,
                    "messages": [
                        {"role": "query", "content": [{"type": "text", "text": QUERY}]},
                        {"role": "document", "content": [{"type": "text", "text": text}]},
                    ],
                    "add_special_tokens": False,
                    "use_activation": False,
                }
                response = client.post(CLASSIFY_URL, json=payload)
                response.raise_for_status()
                classify_logits.append(response.json()["data"][0]["probs"][0])
        # adapter logits for the same three docs, in classify order
        trio = gw.call("rerank", nvidia_body([RELEVANT, IRRELEVANT, FILLER[0]]))
        assert trio.ok, "trio call failed"
        by_index = {r["index"]: r["logit"] for r in trio.body["rankings"]}
        adapter_logits = [by_index[i] for i in range(3)]
        diffs = [abs(a - b) for a, b in zip(adapter_logits, classify_logits)]
        report["checks"]["classify_crosscheck"] = {
            "rerank_logits": adapter_logits,
            "classify_logits": classify_logits,
            "max_abs_diff": round(max(diffs), 6),
            "same_order": sorted(adapter_logits, reverse=True)
            == sorted(classify_logits, reverse=True),
        }
    finally:
        gw.close()

    report["checks"]["gpu_mib"] = {"before": gpu_before, "after": gpu_mib()}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())