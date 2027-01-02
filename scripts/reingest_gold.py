"""Full re-ingest driver for the citerag_gold corpus at fact-level granularity.

Spec: docs/superpowers/specs/2027-01-02-chunk-granularity-reingest-design.md

Phases (run separately; each idempotent):

- ``backup``  pg_dump gold tables + blocks snapshot + Qdrant snapshot
- ``reset``   truncate chunks/chunk_blocks/blocks (RESTART IDENTITY), reset pages
- ``parse``   WSL2 Nemotron-3.5-Parse double pass -> blocks (chat API + NVFP4
              servers must be stopped: port 8000 + VRAM)
- ``diff``    compare re-parsed blocks against the backup snapshot; exit 1 on any delta
- ``chunk``   delete old chunk rows, plan_chunk_inputs(max_tokens=250), upsert
- ``embed``   run_embedding with a local-only gateway (zero hosted quota)
- ``land``    recreate citerag_gold_chunks, reembed_local --apply --collections
- ``verify``  scenario battery + incident questions through the live path

Usage (repo root, cv env):

    python scripts/reingest_gold.py --phase backup
    python scripts/reingest_gold.py --phase reset
    ...
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

CHUNK_MAX_TOKENS = 250
OVERLAP_RATIO = 0.12
CHUNK_MIN_TOKENS = 150

COLLECTION_ID = 1
COLLECTION = "citerag_gold_chunks"

BACKUP_DIR = REPO_ROOT / "storage" / "backups"
BACKUP_SQL = BACKUP_DIR / "pre_chunk_rework_2027-01-02.sql"
BACKUP_BLOCKS = BACKUP_DIR / "pre_chunk_rework_2027-01-02_blocks.jsonl"
QDRANT_SNAPSHOT_DIR = BACKUP_DIR / "qdrant_citerag_gold_chunks_2027-01-02"
ARTIFACT_DIR = REPO_ROOT / "proof" / "P5" / "chunk_rework_2027-01-02"

PG_DSN = "postgresql://postgres@127.0.0.1:55440/citerag_gold"
QDRANT_URL = "http://127.0.0.1:6333"


def build_chunk_config():
    """Fact-level chunking config (D-F05 revision, 2027-01-02).

    ``plan_chunk_inputs`` reads config/chunking.yaml only for tokenizer assets;
    max_tokens must be passed explicitly or the dataclass default (800) wins.
    """
    from apps.worker.tasks.embed import _chunking_assets_dir
    from packages.chunking.models import ChunkingConfig
    from packages.chunking.tokenizer import get_counter

    return ChunkingConfig(
        min_tokens=CHUNK_MIN_TOKENS,
        max_tokens=CHUNK_MAX_TOKENS,
        overlap_ratio=OVERLAP_RATIO,
        counter=get_counter(_chunking_assets_dir()),
    )


RESET_SQL = """
TRUNCATE chunk_blocks, chunks, blocks RESTART IDENTITY;
UPDATE pages SET parse_status = 'pending', raw_output = NULL, parse_ms = NULL, error = NULL;
UPDATE documents SET status = 'parsing', error = NULL;
"""


def phase_reset(dsn: str) -> None:
    """Truncate derived tables and reset parse state. Pages/documents rows kept.

    Multi-table TRUNCATE satisfies the FKs in one statement and is the only form
    that restarts identity, so blocks/chunks ids are reissued from 1 exactly as
    today (gold expected_sources[].block_ids stay meaningful).
    """
    if not BACKUP_SQL.is_file():
        raise SystemExit(f"refusing to reset without a backup: {BACKUP_SQL} missing")
    import psycopg

    with psycopg.connect(dsn) as conn:
        conn.execute(RESET_SQL)
        conn.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", required=True,
                        choices=["backup", "reset", "parse", "diff", "chunk",
                                 "embed", "land", "verify"])
    args = parser.parse_args(argv)
    if args.phase == "reset":
        phase_reset(PG_DSN)
        return 0
    raise SystemExit(f"phase {args.phase!r} not implemented yet")


if __name__ == "__main__":
    raise SystemExit(main())