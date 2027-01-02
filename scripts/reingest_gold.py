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
UPDATE pages SET parse_status = 'queued', retry_count = 0, raw_output = NULL, parse_ms = NULL, error = NULL;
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


def normalized_text_hash(text: str) -> str:
    import hashlib
    import re

    return hashlib.sha256(
        re.sub(r"\s+", " ", text or "").strip().encode("utf-8")
    ).hexdigest()


def parse_diff_report(expected, actual):
    """Compare (document_id, order_idx, class, text) rows; clean iff every
    document matches on count and ordered (order_idx, class, hash) triples."""

    def index(rows):
        by_doc: dict[int, list] = {}
        for doc_id, order_idx, class_, text in rows:
            by_doc.setdefault(int(doc_id), []).append(
                (int(order_idx), class_, normalized_text_hash(text))
            )
        return {d: sorted(v) for d, v in by_doc.items()}

    exp, act = index(expected), index(actual)
    report: dict = {"clean": True, "documents": {}}
    for doc_id in sorted(set(exp) | set(act)):
        e, a = exp.get(doc_id, []), act.get(doc_id, [])
        doc_report = {"expected_blocks": len(e), "actual_blocks": len(a), "match": e == a}
        if e != a:
            report["clean"] = False
            doc_report["first_differences"] = [
                {"position": i, "expected": e[i] if i < len(e) else None,
                 "actual": a[i] if i < len(a) else None}
                for i in range(min(len(e), len(a)))
                if e[i] != a[i]
            ][:5]
        report["documents"][str(doc_id)] = doc_report
    return report


def _load_blocks_snapshot(path):
    import json

    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            rows.append((row["document_id"], row["order_idx"], row["class"], row["text"]))
    return rows


def phase_diff(dsn: str) -> None:
    """Gate: stop before chunking if the re-parse is not identical to the backup."""
    import json

    import psycopg

    if not BACKUP_BLOCKS.is_file():
        raise SystemExit(f"refusing to diff without the backup snapshot: {BACKUP_BLOCKS} missing")
    expected = _load_blocks_snapshot(BACKUP_BLOCKS)
    with psycopg.connect(dsn) as conn:
        actual_rows = conn.execute(
            "SELECT p.document_id, b.order_idx, b.class, b.text "
            "FROM blocks b JOIN pages p ON p.id = b.page_id "
            "JOIN documents d ON d.id = p.document_id "
            "WHERE d.collection_id = %s ORDER BY p.document_id, b.order_idx",
            (COLLECTION_ID,),
        ).fetchall()
    actual = [(int(r[0]), int(r[1]), r[2], r[3]) for r in actual_rows]
    report = parse_diff_report(expected, actual)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    out = ARTIFACT_DIR / "parse_diff_report.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if not report["clean"]:
        dirty = [d for d, v in report["documents"].items() if not v["match"]]
        raise SystemExit(f"PARSE DIFF: documents {dirty} changed — STOP, do not chunk (see {out})")
    print(f"parse diff clean for all documents; report at {out}")


def chunk_document(repo, document_id: int, config=None):
    """Plan chunks for one document at the fact-level config."""
    from apps.worker.tasks.embed import plan_chunk_inputs

    if config is None:
        config = build_chunk_config()
    return plan_chunk_inputs(repo=repo, document_id=document_id, config=config)


def phase_chunk(dsn: str, doc_ids=None, *, connect=None, chunker=None, repo=None) -> None:
    """Delete each document's old chunk rows, then upsert the 250-token chunks.

    Old rows must be deleted first: chunk counts and ids change (1-2 chunks/doc
    becomes 3-5), and leftover rows would land as orphans in the land phase.
    ``connect``/``chunker``/``repo`` are injectable seams for offline tests.
    """
    if connect is None:
        import psycopg

        connect = psycopg.connect
    if chunker is None:
        chunker = chunk_document
    if repo is None:
        from apps.api.repositories.chunks import PsycopgChunkRepository

        repo = PsycopgChunkRepository(dsn)
    if doc_ids is None:
        with connect(dsn) as conn:
            doc_ids = [int(r[0]) for r in conn.execute(
                "SELECT id FROM documents WHERE collection_id = %s ORDER BY id",
                (COLLECTION_ID,),
            ).fetchall()]
    for document_id in doc_ids:
        with connect(dsn) as conn:
            conn.execute(
                "DELETE FROM chunk_blocks WHERE chunk_id IN "
                "(SELECT id FROM chunks WHERE document_id = %s)",
                (document_id,),
            )
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
            conn.commit()
        items, links = chunker(repo, document_id)
        repo.upsert_chunks(document_id=document_id, items=items)
        if links:
            repo.link_continuations(document_id=document_id, links=list(links))
        print(f"doc {document_id}: {len(items)} chunks upserted", flush=True)


class LocalOnlyGateway:
    """Embed/rerank route to the local NVFP4 endpoints; every other role raises.

    The re-ingest spends zero hosted quota by construction: if any code path
    tries a hosted role, the run aborts instead of charging NIM quota.
    """

    def __init__(self):
        from apps.api.nim_gateway.local_embed import LocalEmbedGateway
        from apps.api.nim_gateway.local_rerank import LocalRerankGateway

        self._embed = LocalEmbedGateway()
        self._rerank = LocalRerankGateway()

    def call(self, role, body):
        if role == "embed":
            return self._embed.call(role, body)
        if role == "rerank":
            return self._rerank.call(role, body)
        raise AssertionError(f"re-ingest must not spend hosted calls (role={role})")


def phase_embed(dsn: str) -> None:
    """Re-embed every pending chunk through the local endpoint only.

    run_embedding is idempotent: cache hits skip re-embedding, and the upsert
    it performs is the same one the chunk phase wrote (embed fields reset to
    pending, then filled).
    """
    import psycopg

    from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
    from apps.api.repositories.chunks import PsycopgChunkRepository
    from apps.worker.tasks.embed import run_embedding

    repo = PsycopgChunkRepository(dsn)
    gateway = LocalOnlyGateway()
    with psycopg.connect(dsn) as conn:
        doc_ids = [int(r[0]) for r in conn.execute(
            "SELECT id FROM documents WHERE collection_id = %s ORDER BY id",
            (COLLECTION_ID,),
        ).fetchall()]
    for document_id in doc_ids:
        items, links = chunk_document(repo, document_id)
        summary = run_embedding(
            repo=repo, gateway=gateway, document_id=document_id,
            items=items, model=LOCAL_EMBED_MODEL, continuation_links=links,
        )
        errors = summary.get("errors") or []
        if errors:
            raise SystemExit(f"doc {document_id}: embedding failed: {errors[:3]}")
        print(
            f"doc {document_id}: embedded={summary.get('embedded')} "
            f"cache_hits={summary.get('cache_hits')}",
            flush=True,
        )


PG_DUMP_EXE = Path("D:/PostgreSQL/18/bin/pg_dump.exe")
BACKUP_TABLES = ("documents", "pages", "blocks", "chunks", "chunk_blocks", "embed_cache")


def _snapshot_collection(name: str, out_dir: Path) -> Path:
    """Create a Qdrant collection snapshot and download it under out_dir."""
    import json
    import shutil
    import urllib.request

    out_dir.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(f"{QDRANT_URL}/collections/{name}/snapshots", method="POST")
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.loads(response.read())["result"]
    # Qdrant 1.20 returns result.name (no location field); the download route
    # is GET /collections/{collection}/snapshots/{snapshot_name}.
    snapshot_name = result["name"]
    url = f"{QDRANT_URL}/collections/{name}/snapshots/{snapshot_name}"
    dest = out_dir / snapshot_name
    with urllib.request.urlopen(url, timeout=600) as response, open(dest, "wb") as out:
        shutil.copyfileobj(response, out)
    return dest


def phase_backup(dsn: str) -> None:
    """pg_dump the gold tables, export the blocks snapshot, snapshot Qdrant.

    The blocks snapshot is the diff gate's baseline; the SQL dump and the
    Qdrant snapshots are the rollback path (spec §11). Both Qdrant collections
    are snapshotted: citerag_gold_chunks is recreated at land time, but
    citterag_chunks — what retrieval actually reads — is landed in place, so
    without its snapshot there would be no rollback for the search index.
    """
    import hashlib
    import json
    import subprocess

    import psycopg

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [str(PG_DUMP_EXE), f"--dbname={dsn}", "--no-owner"]
    for table in BACKUP_TABLES:
        cmd += ["-t", table]
    with open(BACKUP_SQL, "wb") as out:
        result = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise SystemExit(f"pg_dump failed ({result.returncode}): {result.stderr.decode(errors='replace')[:400]}")
    dump_sha = hashlib.sha256(BACKUP_SQL.read_bytes()).hexdigest()

    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT p.document_id, b.order_idx, b.class, b.text "
            "FROM blocks b JOIN pages p ON p.id = b.page_id "
            "JOIN documents d ON d.id = p.document_id "
            "WHERE d.collection_id = %s ORDER BY p.document_id, b.order_idx",
            (COLLECTION_ID,),
        ).fetchall()
        counts = {
            table: int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
            for table in BACKUP_TABLES
        }
    with open(BACKUP_BLOCKS, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(
                {"document_id": int(row[0]), "order_idx": int(row[1]),
                 "class": row[2], "text": row[3]},
                ensure_ascii=False,
            ) + "\n")

    gold_snap = _snapshot_collection(COLLECTION, QDRANT_SNAPSHOT_DIR)
    search_snap = _snapshot_collection(
        "citterag_chunks", BACKUP_DIR / "qdrant_citterag_chunks_2027-01-02"
    )
    print(f"counts={counts}")
    print(f"blocks_snapshot_rows={len(rows)}")
    print(f"dump={BACKUP_SQL} sha256={dump_sha}")
    print(f"qdrant_snapshots: {gold_snap} | {search_snap}")


class RemoteParseAgent:
    """Proxy parser: sends rendered pages to scripts/parse_agent_wsl.py in WSL.

    ``nemotron_parse`` (the double-pass inference package behind
    ``build_parser``) exists only in the WSL2 parse venv, but ``run_ingestion``
    must run on Windows against PostgreSQL. The agent (loopback :8123, started
    with the parse venv python inside WSL) owns the DocumentParser; this stub
    owns only transport, so parse_page/validate/postprocess stay production.
    """

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def parse_double(self, image) -> dict:
        import base64
        import json
        import urllib.request
        from io import BytesIO

        stream = BytesIO()
        image.save(stream, format="PNG")
        payload = json.dumps({"image_b64": base64.b64encode(stream.getvalue()).decode("ascii")}).encode()
        request = urllib.request.Request(
            f"{self.base_url}/parse",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=3600) as response:
            body = json.load(response)
        if "error" in body:
            raise RuntimeError(f"parse agent: {body['error']}")
        return body


def phase_parse(dsn: str) -> None:
    """Re-parse every document through the WSL2 Nemotron-3.5-Parse server.

    Pages are kept (reset only flips parse_status), so run_ingestion skips
    rendering and parses the existing storage/renders PNGs. The chat API and
    both NVFP4 servers must be stopped: the parse server binds 127.0.0.1:8000
    (same port as the chat API via WSL forwarding) and needs ~11.4 GiB VRAM.
    Resumable: pages already 'done' are skipped; an outage pauses the doc.

    Inference runs in WSL via scripts/parse_agent_wsl.py (nemotron_parse is a
    WSL-venv-only package); PARSE_AGENT_URL points at that agent, not vLLM.
    """
    import os

    import psycopg

    from apps.api.db.repository import PsycopgRepository
    from apps.worker.tasks.ingest import run_ingestion

    agent_url = os.environ.get("PARSE_AGENT_URL", "http://127.0.0.1:8123")
    renders_root = REPO_ROOT / "storage" / "renders"
    corpus_root = REPO_ROOT / "Test_RAG"
    repo = PsycopgRepository(dsn)
    with psycopg.connect(dsn) as conn:
        docs = conn.execute(
            "SELECT id, filename FROM documents WHERE collection_id = %s ORDER BY id",
            (COLLECTION_ID,),
        ).fetchall()
    for document_id, filename in docs:
        source = corpus_root / filename
        summary = run_ingestion(
            repo=repo,
            document_id=int(document_id),
            source_path=source,
            parser_factory=lambda: RemoteParseAgent(agent_url),
            renders_root=renders_root,
            confidential=False,
        )
        if summary.get("paused"):
            raise SystemExit(
                f"doc {document_id}: parse service outage — paused (resumable); "
                f"fix the server and re-run: {summary.get('error')}"
            )
        print(
            f"doc {document_id}: pages_done={summary.get('pages_done')}/"
            f"{summary.get('page_count')} completed={summary.get('completed')}",
            flush=True,
        )
        if not summary.get("completed"):
            raise SystemExit(
                f"doc {document_id}: not completed — inspect failed pages before continuing"
            )


def recreate_collection(url: str, collection: str, *, store_factory=None,
                        delete=None) -> None:
    """DELETE the collection, then ensure_collection recreates it empty.

    Required before landing the gold index: the 56 old points reference chunk
    ids that no longer exist, and _reconcile fails the land on orphaned points.
    ``delete`` and ``store_factory`` are the injectable seams used by tests;
    production issues the urllib DELETE. A 404 means "already gone".
    """
    import urllib.error
    import urllib.request

    if store_factory is None:
        from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION
        from apps.api.repositories.vector_store import QdrantStore

        def store_factory(url, **kw):  # noqa: F811
            return QdrantStore(url, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)

    if delete is None:

        def delete(target):  # noqa: F811
            request = urllib.request.Request(target, method="DELETE")
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    return response.status
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return 404
                raise

    delete(f"{url}/collections/{collection}")
    store = store_factory(url)
    store.ensure_collection(collection)


def phase_land(dsn: str) -> None:
    """Recreate the gold collection, then re-embed-miss + land + flip status.

    Lands BOTH collections (reembed_local default): retrieval reads
    ``citterag_chunks`` (DEFAULT_QDRANT_COLLECTION), so landing only the gold
    index would leave search on stale vectors. ``citterag_chunks`` is landed
    in place — its _reconcile is the orphan gate (no recreate: recreating
    would silently hide orphans). Old chunk ids are a per-document subset of
    new ones (diff-clean parse -> deterministic table/chart ids; more text
    chunks at 250), so in-place overwrite produces no orphans; if that
    assumption breaks, reconcile fails loudly and the run stops.
    """
    import subprocess

    recreate_collection(QDRANT_URL, COLLECTION)
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reembed_local.py"), "--apply"],
        cwd=str(REPO_ROOT),
    )
    if result.returncode != 0:
        raise SystemExit(f"reembed_local --apply failed with {result.returncode}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", required=True,
                        choices=["backup", "reset", "parse", "diff", "chunk",
                                 "embed", "land", "verify"])
    args = parser.parse_args(argv)
    if args.phase == "backup":
        phase_backup(PG_DSN)
        return 0
    if args.phase == "reset":
        phase_reset(PG_DSN)
        return 0
    if args.phase == "parse":
        phase_parse(PG_DSN)
        return 0
    if args.phase == "diff":
        phase_diff(PG_DSN)
        return 0
    if args.phase == "chunk":
        phase_chunk(PG_DSN)
        return 0
    if args.phase == "embed":
        phase_embed(PG_DSN)
        return 0
    if args.phase == "land":
        phase_land(PG_DSN)
        return 0
    raise SystemExit(f"phase {args.phase!r} not implemented yet")


if __name__ == "__main__":
    raise SystemExit(main())