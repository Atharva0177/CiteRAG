"""P2-T06 proof generator: reingestion zero embedding calls.

Writes:
- proof/P2/reingestion_zero_calls.md — two identical ingestions through
  HostedCallGateway (P2-T05): the first spends measured batches (32+8);
  the identical reingestion reuses persisted embed_cache vectors with
  zero embedding API calls and produces no duplicate rows.
- proof/P2/embedding_call_ledger.csv — every CallLedger entry across both
  runs, labelled by run.

Deterministic: fixed clocks, deterministic sender vectors; no network
access anywhere and zero hosted quota spent.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from apps.api.nim_gateway.rate_limit import CallLedger  # noqa: E402
from apps.api.nim_gateway.resilience import HostedCallGateway, load_gateway_controls  # noqa: E402
from apps.worker.tasks.embed import (  # noqa: E402
    normalize_embed_text,
    run_embedding,
    sha256_text,
)
from tests.test_embedding_cache import (  # noqa: E402
    FIXED_NOW,
    EmbeddingSender,
    InMemoryChunkRepo,
    make_items,
)

MODELS_YAML = REPO_ROOT / "config" / "models.yaml"
PROOF_DIR = REPO_ROOT / "proof" / "P2"
DOC_ID = 42
DIM = 8  # sender-side stand-in for the measured 4096; proof is about identity, not width
CHUNK_COUNT = 40


def main() -> int:
    controls = load_gateway_controls(MODELS_YAML)
    PROOF_DIR.mkdir(parents=True, exist_ok=True)

    repo = InMemoryChunkRepo()
    sender = EmbeddingSender(dim=DIM)
    ledger = CallLedger(clock=lambda: FIXED_NOW)
    gateway = HostedCallGateway(
        sender,
        controls=controls,
        secrets=(),
        ledger=ledger,
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )
    items = make_items(CHUNK_COUNT)

    # Run 1: first ingestion — every chunk is a cache miss, embedded in
    # measured batches (32 + 8) through the real gateway control path.
    run1 = run_embedding(repo=repo, gateway=gateway, document_id=DOC_ID, items=items)
    sends_after_run1 = len(sender.calls)
    ledger_after_run1 = len(ledger.entries)

    # Run 2: identical reingestion — persistent cache must absorb everything.
    run2 = run_embedding(repo=repo, gateway=gateway, document_id=DOC_ID, items=items)
    sends_after_run2 = len(sender.calls)

    rows = repo.list_chunks(document_id=DOC_ID)
    batch_shape = [len(call) for call in sender.calls]
    dims = {row.vector_dim for row in rows} | {entry.vector_dim for entry in repo.cache.values()}

    # Proof assertions — the acceptance criteria, enforced, not asserted in prose.
    assert run1["chunks_total"] == CHUNK_COUNT and run1["embedded"] == CHUNK_COUNT
    assert run1["failed"] == 0 and run1["cache_hits"] == 0
    assert batch_shape[:2] == [32, 8], f"expected measured batches 32+8, got {batch_shape}"
    assert sends_after_run1 == 2
    assert run2["cache_hits"] == CHUNK_COUNT and run2["embedded"] == CHUNK_COUNT
    assert sends_after_run2 == sends_after_run1, "reingestion spent embedding sends"
    assert len(rows) == CHUNK_COUNT, "duplicate chunk rows on reingestion"
    assert len({row.chunk_id for row in rows}) == CHUNK_COUNT
    assert len(repo.cache) == CHUNK_COUNT, "duplicate cache rows on reingestion"
    assert all(row.embed_status == "embedded" for row in rows)
    assert dims == {DIM}, f"dimension must come from the response only, got {dims}"
    for row in rows:
        assert row.embed_sha256 == sha256_text(normalize_embed_text(row.embed_text))
        assert row.embed_model
    outcomes = [entry.outcome for entry in ledger.entries]
    assert outcomes == ["passed", "passed"], f"unexpected ledger outcomes {outcomes}"

    # embedding_call_ledger.csv — every hosted-equivalent call, labelled by run.
    csv_path = PROOF_DIR / "embedding_call_ledger.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["run", "timestamp", "role", "model", "outcome", "status_code",
             "latency_ms", "retry_count", "usage", "error_kind"]
        )
        for index, entry in enumerate(ledger.entries):
            run_label = "first_ingestion" if index < ledger_after_run1 else "reingestion"
            data = entry.to_dict()
            writer.writerow(
                [
                    run_label, data["timestamp"], data["role"], data["model"], data["outcome"],
                    data["status_code"], data["latency_ms"], data["retry_count"],
                    json.dumps(data["usage"], sort_keys=True), data["error_kind"],
                ]
            )

    # Captured offline test run for the same acceptance criteria.
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_embedding_cache.py", "-q"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    pytest_tail = "\n".join(proc.stdout.strip().splitlines()[-2:])

    row1 = (
        f"| 1 (first ingestion) | {run1['chunks_total']} | {run1['embedded']} "
        f"| {run1['cache_hits']} | {run1['failed']} | {sends_after_run1} |"
    )
    row2 = (
        f"| 2 (identical reingestion) | {run2['chunks_total']} | {run2['embedded']} "
        f"| {run2['cache_hits']} | {run2['failed']} | {sends_after_run2} |"
    )
    md_path = PROOF_DIR / "reingestion_zero_calls.md"
    md_path.write_text(
        "\n".join(
            [
                "# P2-T06 — Reingestion zero embedding calls",
                "",
                f"Generated {FIXED_NOW.isoformat()} by `scripts/generate_embedding_cache_proof.py`.",
                "Decisions: D-F09 (data model), D-P0-03 (dimension from response), D-P0-04 (measured limits).",
                "Offline and deterministic: real `HostedCallGateway` controls from `config/models.yaml`,",
                "a deterministic sender, fixed clocks. No network, zero hosted quota.",
                "",
                "## Pipeline",
                "",
                "- Migration `0004_embedding_cache.sql`: `chunks` (PRD §8 columns + additive audit fields),",
                "  `chunk_blocks` (ordered many-to-many provenance), `embed_cache` (PK `(text_sha256, model)`).",
                "- `apps/api/repositories/chunks.py`: idempotent upserts keyed `(document_id, chunk_id)`;",
                "  cache puts refuse collisions instead of overwriting another vector.",
                "- `apps/worker/tasks/embed.py`: normalized-text-hash + model cache identity, measured",
                "  batches, dimension read from the first real response, auditable per-chunk failures.",
                "",
                "## Two identical ingestions of 40 chunks",
                "",
                "| Run | Chunks | Embedded | Cache hits | Failed | Hosted sends (cumulative) |",
                "| --- | --- | --- | --- | --- | --- |",
                row1,
                row2,
                "",
                f"- Batch shape on run 1: `{batch_shape}` — the measured embed batch limit (32, D-P0-04).",
                f"- Run 2 spent **{sends_after_run2 - sends_after_run1} embedding API calls**: the persistent",
                "  `embed_cache` (not the per-process gateway cache) absorbed all 40 chunks.",
                f"- No duplicates: {len(rows)} chunk rows, {len({row.chunk_id for row in rows})} distinct chunk_ids,",
                f"  {len(repo.cache)} cache entries after both runs.",
                f"- Dimension: all {len(rows)} chunk rows and all cache rows record vector_dim={DIM}, read from",
                "  the sender's responses; no dimension is configured or guessed (D-P0-03).",
                "- Cache identity: `sha256(NFKC-collapsed embed_text)` AND model, per chunk row and cache PK.",
                "",
                "## Ledger",
                "",
                f"`embedding_call_ledger.csv` carries all {len(ledger.entries)} ledger entries",
                f"(outcomes: {', '.join(outcomes)}); the reingestion contributed none.",
                "",
                "## Offline test run",
                "",
                "```",
                pytest_tail,
                "```",
                "",
                "## Verdict",
                "",
                "PASS — all chunk/provenance/cache rows complete; dimension comes from the response;",
                "identical reingestion spends zero embedding calls and produces no duplicates.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"wrote {md_path}")
    print(f"wrote {csv_path}")
    print(f"sends: run1={sends_after_run1} run2={sends_after_run2} (delta {sends_after_run2 - sends_after_run1})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())