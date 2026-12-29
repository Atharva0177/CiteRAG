"""P5-T05 single-parse ablation driver: single vs double parse on the gold corpus.

TASKS.md P5-T05 step 1 requires the "single versus double parse pass" comparison
against the same frozen gold set. The production corpus (citerag_gold, Qdrant
``citerag_gold_chunks``, double-pass parse per config/parser.yaml) is NEVER
modified: this driver builds an isolated single-pass twin and re-runs the
P5-T05 retrieval grid (scripts/run_p5_t05_ablations.py, rows 25-28) against it.

Isolation design:

- **PG:** a separate database ``citerag_gold_sp`` created by the standard
  migrations, holding copies of the 13 document/page rows (same ids, so gold
  ``document_id``/``page_no`` stay valid) plus single-pass blocks and chunks.
  Production code paths (repositories, chunker, lexical repo) run against it
  unchanged — zero adapters.
- **Qdrant:** a separate collection ``citerag_gold_sp_chunks``; the production
  collection is only read for nothing at all — it is never touched.
- **Parse:** one full-page request per rendered page (``mode="single"``) via
  the WSL2 vLLM parse server; no crop/merge stages. Renders are reused from
  storage/renders (already on disk, produced by the production P1 render).
- **Hosted calls:** zero. Query vectors reuse the rows 25-28 cache
  (proof/P5/ablation_runs/query_vectors.json, same local embed model); chunk
  embedding and rerank go to the local NVFP4 endpoints. The hosted slot of the
  routing gateway is a fail-loud stub: if the grid ever tried to spend a hosted
  call, the run aborts instead of charging quota.

Gold remap: single-pass blocks/chunks carry new ids, so every gold source's
stored quote is re-located inside the single-pass corpus by normalized
containment (block surface first, then chunk surface). Unmatched quotes are
reported per item — a quote the single pass cannot reproduce IS the parse
quality effect this ablation measures (TASKS.md: "measured rather than
assumed"), never silently dropped.

Phases (run separately; each is idempotent):

- ``parse``  — start the WSL2 parse server if needed, single-parse all 27
  rendered pages, dump JSON under storage/single_parse/, stop the server.
- ``build``  — create citerag_gold_sp, migrate, copy documents/pages, insert
  single-pass blocks, chunk (production chunker), embed (local), land into the
  SP Qdrant collection, flip documents to 'indexed'.
- ``remap``  — quote-based remap of gold expected_sources onto SP chunk ids;
  writes remapped_gold.jsonl + remap_report.json under the output dir.
- ``grid``   — the 4-config retrieval grid against the SP corpus with the
  remapped gold; writes traces/metrics/errors/latency, one eval_runs row per
  config, manifest + CSV under proof/P5/ablation_runs/single_parse/.

Usage (repo root, cv env):

    python scripts/run_p5_t05_single_parse.py --phase parse
    python scripts/run_p5_t05_single_parse.py --phase build
    python scripts/run_p5_t05_single_parse.py --phase remap
    python scripts/run_p5_t05_single_parse.py --phase grid
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import unicodedata
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PROD_DSN = os.environ.get("CITERAG_PG_DSN", "postgresql://postgres@127.0.0.1:55440/citerag_gold")
SP_DB = "citerag_gold_sp"
SP_DSN = os.environ.get(
    "CITERAG_SP_DSN", "postgresql://postgres@127.0.0.1:55440/" + SP_DB
)
MAINT_DSN = os.environ.get(
    "CITERAG_MAINT_DSN", "postgresql://postgres@127.0.0.1:55440/postgres"
)
QDRANT_URL = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
SP_COLLECTION = "citerag_gold_sp_chunks"
COLLECTION_ID = 1  # copied documents keep production collection_id
GOLD_PATH = REPO_ROOT / "packages" / "eval" / "gold" / "final_v1.jsonl"
PROD_QUERY_CACHE = REPO_ROOT / "proof" / "P5" / "ablation_runs" / "query_vectors.json"
RENDERS_ROOT = REPO_ROOT / "storage" / "renders"
SP_PARSE_DIR = REPO_ROOT / "storage" / "single_parse"
OUT_DIR = REPO_ROOT / "proof" / "P5" / "ablation_runs" / "single_parse"
CONFIG_NAMES = ["baseline", "no_rerank", "no_hybrid_dense", "no_hybrid_lexical"]
WSL_DISTRO = "Ubuntu-24.04"
PARSE_VENV_PYTHON = "/mnt/e/RAG/storage/parse-service/venv/bin/python"
WSL_PARSE_SCRIPT = "/mnt/e/RAG/storage/tmp_sp_parse_wsl.py"
WSL_STOP_SCRIPT = "/mnt/e/RAG/storage/stop_p0_parse_service.py"
PARSE_HEALTH_URL = "http://127.0.0.1:8000/health"
PARSE_STARTUP_TIMEOUT_S = 900

from apps.api.db import migrate  # noqa: E402
from apps.api.db.repository import PsycopgRepository  # noqa: E402
from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL, LocalEmbedGateway  # noqa: E402
from apps.api.nim_gateway.local_rerank import LocalRerankGateway  # noqa: E402
from apps.api.nim_gateway.resilience import load_gateway_controls  # noqa: E402
from apps.api.repositories.chunks import PsycopgChunkRepository  # noqa: E402
from apps.api.repositories.vector_store import (  # noqa: E402
    QdrantStore,
    VectorPayload,
    VectorPoint,
)
from apps.api.services.retrieval.lexical import PsycopgLexicalRepository  # noqa: E402
from apps.api.services.retrieval.service import PsycopgDocumentScopeRepository  # noqa: E402
from apps.parse_service.postprocess import blocks_to_rows, raw_stages_payload  # noqa: E402
from apps.worker.tasks.embed import (  # noqa: E402
    normalize_embed_text,
    plan_chunk_inputs,
    sha256_text,
    vector_ref_for,
)
from packages.eval.ablate_all import metrics_csv_rows  # noqa: E402
from packages.eval.ablate_retrieval import (  # noqa: E402
    CONFIGS,
    PipelineDeps,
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
from scripts.run_p3_t08_ablations import _stage_latency  # noqa: E402


class _NoHostedGateway:
    """Fail-loud placeholder for the hosted slot: zero hosted spend allowed.

    embed and rerank route to the local endpoints (EmbedRoutingGateway); any
    other role would mean the grid drifted off the frozen local path, so the
    call raises instead of spending quota or silently substituting a model.
    """

    def call(self, role: str, body: Any) -> Any:
        raise RuntimeError(f"P5-T05 single_parse: hosted call role {role!r} is not allowed")

    def close(self) -> None:  # pragma: no cover - parity with real gateways
        return None


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


def _has_devanagari(text: str | None) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in (text or ""))


def _point_id(doc_id: int, chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"citerag:{SP_COLLECTION}:{doc_id}:{chunk_id}"))


# --------------------------------------------------------------------------
# phase parse
# --------------------------------------------------------------------------


def _parse_server_up(timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(PARSE_HEALTH_URL, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def _wsl(args: list[str]) -> int:
    return subprocess.call(["wsl.exe", "-d", WSL_DISTRO, "--", *args])


def phase_parse() -> int:
    if not _parse_server_up():
        print("parse server down; starting WSL2 vLLM (cold start can take minutes)...", flush=True)
        server_log = SP_PARSE_DIR.parent / "parse_service_sp.log"
        server_log.touch(exist_ok=True)
        with server_log.open("a", encoding="utf-8") as log_file:
            launch = subprocess.Popen(
                [
                    "wsl.exe", "-d", WSL_DISTRO, "--", "bash", "-c",
                    "cd /mnt/e/RAG && exec bash apps/parse_service/start.sh serve",
                ],
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        print(f"launched parse server as Windows pid {launch.pid}", flush=True)
        deadline = time.perf_counter() + PARSE_STARTUP_TIMEOUT_S
        while time.perf_counter() < deadline:
            time.sleep(10.0)
            if _parse_server_up(timeout=5.0):
                print("parse server healthy", flush=True)
                break
        else:
            raise SystemExit("parse server did not become healthy in time; see storage/parse_service_sp.log")
    else:
        print("parse server already healthy", flush=True)

    rc = _wsl([PARSE_VENV_PYTHON, WSL_PARSE_SCRIPT])
    if rc != 0:
        raise SystemExit(f"WSL single-pass parse failed with rc={rc}")

    if _parse_server_up():
        print("stopping parse server to free VRAM for embed/rerank...", flush=True)
        _wsl([PARSE_VENV_PYTHON, WSL_STOP_SCRIPT])
    dumps = sorted(SP_PARSE_DIR.glob("*/page_*.json"))
    print(f"single-parse dumps on disk: {len(dumps)}")
    return 0


# --------------------------------------------------------------------------
# phase build
# --------------------------------------------------------------------------


def _ensure_sp_database() -> None:
    import psycopg

    with psycopg.connect(MAINT_DSN, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (SP_DB,)).fetchone()
        if exists is None:
            conn.execute(f'CREATE DATABASE {SP_DB}')  # noqa: S608 — fixed literal name
            print(f"created database {SP_DB}")
        else:
            print(f"database {SP_DB} already exists")


def _copy_documents_and_pages() -> list[tuple[int, int, int, int, int, float]]:
    """Copy collection+document+page rows (same ids) into the SP database. Idempotent.

    Returns [(page_id, document_id, render_w, render_h, scale_to_pdf, placeholder)]
    flattened per page for the block-insert step.
    """
    import psycopg

    with psycopg.connect(PROD_DSN) as prod, psycopg.connect(SP_DSN) as sp:
        users = prod.execute("SELECT id, email, password_hash FROM users ORDER BY id").fetchall()
        for row in users:
            sp.execute(
                "INSERT INTO users (id, email, password_hash) OVERRIDING SYSTEM VALUE "
                "VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                (int(row[0]), row[1], row[2]),
            )
        collections = prod.execute(
            "SELECT id, user_id, name, confidential FROM collections ORDER BY id"
        ).fetchall()
        for row in collections:
            sp.execute(
                "INSERT INTO collections (id, user_id, name, confidential) "
                "OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                (int(row[0]), int(row[1]), row[2], bool(row[3])),
            )
        docs = prod.execute(
            "SELECT id, collection_id, filename, sha256, page_count, pages_done, lang_hint "
            "FROM documents ORDER BY id"
        ).fetchall()
        for row in docs:
            sp.execute(
                "INSERT INTO documents (id, collection_id, filename, sha256, page_count, pages_done, "
                "lang_hint, status, updated_at) OVERRIDING SYSTEM VALUE "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,'indexed',now()) "
                "ON CONFLICT (id) DO NOTHING",
                (int(row[0]), int(row[1]), row[2], row[3], int(row[4]), int(row[5]), row[6]),
            )
        pages = prod.execute(
            "SELECT id, document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, "
            "artifact_path FROM pages ORDER BY id"
        ).fetchall()
        page_rows: list[tuple[int, int, int, int, float, str]] = []
        for row in pages:
            sp.execute(
                "INSERT INTO pages (id, document_id, page_no, render_dpi, render_w, render_h, "
                "scale_to_pdf, parse_status, artifact_path) OVERRIDING SYSTEM VALUE "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,'queued',%s) ON CONFLICT (id) DO NOTHING",
                (
                    int(row[0]), int(row[1]), int(row[2]), row[3], row[4], row[5],
                    float(row[6]) if row[6] is not None else None, row[7],
                ),
            )
            page_rows.append(
                (int(row[0]), int(row[1]), int(row[4]), int(row[5]), float(row[6]), str(row[7]))
            )
        sp.commit()
    print(f"copied {len(docs)} documents, {len(pages)} pages into {SP_DB}")
    return [(p[0], p[1], p[2], p[3], p[4], p[5]) for p in page_rows]


def _insert_sp_blocks(page_rows: list[tuple[int, int, int, int, float, str]]) -> int:
    """Insert single-pass block rows from the WSL dumps. Idempotent per page."""
    repo = PsycopgRepository(SP_DSN)
    inserted = 0
    for page_id, doc_id, render_w, render_h, scale, artifact in page_rows:
        dump = SP_PARSE_DIR / str(doc_id) / f"page_{_page_no_for(page_id):04d}.json"
        if not dump.is_file():
            raise SystemExit(f"missing single-pass dump {dump}; run --phase parse first")
        payload = json.loads(dump.read_text(encoding="utf-8"))
        document = payload["document"]
        meta = payload["meta"]
        image_size = meta.get("image_size")
        if image_size and tuple(image_size) != (render_w, render_h):
            raise SystemExit(
                f"doc {doc_id} page {page_id}: dump image {image_size} != render {(render_w, render_h)}"
            )
        if _page_block_count(page_id):
            continue
        rows = blocks_to_rows(
            document.get("blocks", []),
            render_w=render_w,
            render_h=render_h,
            scale_to_pdf=(scale, scale),
        )
        for row in rows:
            repo.add_block(
                page_id=page_id,
                order_idx=row["order_idx"],
                class_=row["class"],
                bbox_norm=row["bbox_norm"],
                bbox_px=row["bbox_px"],
                bbox_pdf=row["bbox_pdf"],
                text=row["text"],
                html=row["html"],
            )
        repo.set_page_parse_result(
            page_id=page_id,
            status="done",
            raw_output=raw_stages_payload(document),
            parse_ms=meta.get("parse_ms"),
        )
        inserted += len(rows)
        print(f"doc {doc_id} page {page_id}: {len(rows)} single-pass blocks", flush=True)
    print(f"inserted {inserted} SP blocks total")
    return inserted


def _page_block_count(page_id: int) -> int:
    import psycopg

    with psycopg.connect(SP_DSN) as conn:
        row = conn.execute("SELECT count(*) FROM blocks WHERE page_id = %s", (page_id,)).fetchone()
    return int(row[0])


def _page_no_for(page_id: int) -> int:
    import psycopg

    with psycopg.connect(SP_DSN) as conn:
        row = conn.execute("SELECT page_no FROM pages WHERE id = %s", (page_id,)).fetchone()
    return int(row[0])


def _embed_and_land() -> tuple[int, int]:
    """Chunk every SP document, embed with the local endpoint, land in Qdrant.

    Returns (chunks_embedded, points_landed).
    """
    import psycopg

    controls = load_gateway_controls()
    batch_limit = controls.embed_batch_limit
    repo = PsycopgChunkRepository(SP_DSN)
    with psycopg.connect(SP_DSN) as conn:
        doc_ids = [int(r[0]) for r in conn.execute("SELECT id FROM documents ORDER BY id").fetchall()]

    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    store.ensure_collection(SP_COLLECTION)
    gateway = LocalEmbedGateway()
    total_chunks = 0
    total_points = 0
    try:
        for doc_id in doc_ids:
            items, links = plan_chunk_inputs(repo=repo, document_id=doc_id)
            stored = repo.upsert_chunks(document_id=doc_id, items=items)
            by_chunk_id = {s.chunk_id: s for s in stored}

            # Embed pass: dedupe by normalized digest (identical table parts share
            # one vector; put_cached_vector refuses collisions), batch local embed.
            by_digest: dict[str, list[Any]] = {}
            for row in stored:
                item = by_chunk_id[row.chunk_id]
                normalized = normalize_embed_text(item.embed_text)
                if not normalized:
                    repo.set_chunk_embed_result(chunk_pk=row.id, status="failed", error="empty embed_text")
                    continue
                by_digest.setdefault(sha256_text(normalized), []).append((row, item))
            expected_dim: int | None = None
            for start in range(0, len(by_digest), batch_limit):
                group = list(by_digest.values())[start : start + batch_limit]
                texts = [rows[0][1].embed_text for rows in group]
                result = gateway.call(
                    "embed",
                    {
                        "model": LOCAL_EMBED_MODEL,
                        "input": texts,
                        "input_type": "passage",
                        "modality": "text",
                        "encoding_format": "float",
                        "truncate": "NONE",
                    },
                )
                if not result.ok:
                    raise SystemExit(f"local embed failed: {result.error}")
                body = result.body or {}
                if body.get("model") != LOCAL_EMBED_MODEL:
                    raise SystemExit(f"embed response model mismatch: {body.get('model')!r}")
                vectors_by_index = {int(e["index"]): e["embedding"] for e in body.get("data") or []}
                if sorted(vectors_by_index) != list(range(len(texts))):
                    raise SystemExit("malformed embed response: index coverage")
                for position, rows in enumerate(group):
                    vector = [float(v) for v in vectors_by_index[position]]
                    dim = len(vector)
                    if expected_dim is None:
                        expected_dim = dim
                    elif dim != expected_dim:
                        raise SystemExit(f"vector width {dim} != {expected_dim}")
                    for row, item in rows:
                        digest = sha256_text(normalize_embed_text(item.embed_text))
                        ref = vector_ref_for(LOCAL_EMBED_MODEL, digest, doc_id, item.chunk_id)
                        repo.put_cached_vector(
                            text_sha256=digest, model=LOCAL_EMBED_MODEL,
                            vector_dim=dim, vector_ref=ref, vector=vector,
                        )
                        repo.set_chunk_embed_result(
                            chunk_pk=row.id, status="embedded", embed_sha256=digest,
                            embed_model=LOCAL_EMBED_MODEL, vector_dim=dim, vector_ref=ref,
                        )
                        total_chunks += 1
            repo.link_continuations(document_id=doc_id, links=links)

            # Land into the SP Qdrant collection (production collection untouched).
            points: list[VectorPoint] = []
            expected: dict[str, int] = {}
            for row in repo.list_chunks(document_id=doc_id):
                if row.embed_status != "embedded":
                    raise SystemExit(f"doc {doc_id} chunk {row.chunk_id} not embedded: {row.embed_error}")
                cached = repo.get_cached_vector(text_sha256=row.embed_sha256, model=row.embed_model)
                if cached is None:
                    raise SystemExit(f"doc {doc_id} chunk {row.chunk_id}: no cache row")
                points.append(
                    VectorPoint(
                        id=_point_id(doc_id, row.chunk_id),
                        vector=cached.vector,
                        payload=VectorPayload(
                            chunk_id=row.chunk_id,
                            doc_id=doc_id,
                            collection_id=COLLECTION_ID,
                            page_start=row.page_start,
                            page_end=row.page_end,
                            section_path=row.section_path,
                            chunk_type=row.chunk_type,
                            lang="hi" if _has_devanagari(row.embed_text) else "en",
                        ),
                    )
                )
                expected[row.chunk_id] = row.vector_dim
            store.upsert(SP_COLLECTION, points)
            stored_points = {
                p.payload.chunk_id: p
                for p in store.scroll_points(SP_COLLECTION, collection_id=COLLECTION_ID, doc_id=doc_id)
            }
            missing = sorted(set(expected) - set(stored_points))
            orphaned = sorted(set(stored_points) - set(expected))
            if missing or orphaned:
                raise SystemExit(f"doc {doc_id} SP reconciliation failed: missing={missing} orphaned={orphaned}")
            total_points += len(points)
            repo.set_document_status(document_id=doc_id, status="indexed")
            print(f"doc {doc_id}: {len(points)} chunks embedded + landed", flush=True)
    finally:
        gateway.close()
    print(f"SP build complete: {total_chunks} chunks embedded, {total_points} points landed")
    return total_chunks, total_points


def phase_build() -> int:
    _ensure_sp_database()
    applied = migrate.up(SP_DSN)
    print(f"SP migrations applied: {len(applied)}")
    page_rows = _copy_documents_and_pages()
    _insert_sp_blocks(page_rows)
    _embed_and_land()
    return 0


# --------------------------------------------------------------------------
# phase remap
# --------------------------------------------------------------------------


def _sp_surfaces() -> tuple[
    dict[int, dict[int, str]], dict[tuple[int, str], str], dict[tuple[int, str], list[int]]
]:
    """SP block texts, chunk texts, and (document_id, chunk_id) -> block_ids."""
    import psycopg

    blocks: dict[int, dict[int, str]] = {}
    chunks: dict[tuple[int, str], str] = {}
    chunk_to_blocks: dict[tuple[int, str], list[int]] = {}
    with psycopg.connect(SP_DSN) as conn:
        for doc_id, block_id, text in conn.execute(
            "SELECT p.document_id, b.id, b.text FROM blocks b JOIN pages p ON p.id = b.page_id "
            "ORDER BY p.document_id, b.id"
        ).fetchall():
            blocks.setdefault(int(doc_id), {})[int(block_id)] = str(text)
        for doc_id, chunk_id, text in conn.execute(
            "SELECT document_id, chunk_id, text FROM chunks ORDER BY document_id, chunk_id"
        ).fetchall():
            chunks[(int(doc_id), str(chunk_id))] = str(text)
        for doc_id, chunk_id, block_id in conn.execute(
            "SELECT c.document_id, c.chunk_id, cb.block_id FROM chunk_blocks cb "
            "JOIN chunks c ON c.id = cb.chunk_id ORDER BY c.document_id, c.chunk_id"
        ).fetchall():
            chunk_to_blocks.setdefault((int(doc_id), str(chunk_id)), []).append(int(block_id))
    return blocks, chunks, chunk_to_blocks


def _norm_lines(text: str) -> list[str]:
    """Per-line normalized forms: NFKC, whitespace collapsed, outer pipes stripped.

    Table serialization differs between parse passes (markdown pipe table with
    edge pipes vs. LaTeX-tabular-converted rows without them); the line-set
    fallback compares rows without that boundary noise.
    """
    lines = []
    for raw in str(text or "").splitlines():
        line = _norm(raw).strip("|").strip()
        if line:
            lines.append(line)
    return lines


def phase_remap() -> int:
    gold_items = load_gold_items(GOLD_PATH)
    blocks, chunks, chunk_to_blocks = _sp_surfaces()
    norm_blocks = {
        doc_id: {bid: _norm(text) for bid, text in per_doc.items()} for doc_id, per_doc in blocks.items()
    }
    norm_chunks = {key: _norm(text) for key, text in chunks.items()}
    line_blocks = {
        doc_id: {bid: set(_norm_lines(text)) for bid, text in per_doc.items()}
        for doc_id, per_doc in blocks.items()
    }
    line_chunks = {key: set(_norm_lines(text)) for key, text in chunks.items()}

    remapped: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "total_sources": 0,
        "matched_sources": 0,
        "matched_exact": 0,
        "matched_line_fallback": 0,
        "unmatched": [],
    }
    for item in gold_items:
        new_item = json.loads(json.dumps(item))  # deep copy
        sources = new_item.get("expected_sources") or []
        new_sources = []
        for source in sources:
            report["total_sources"] += 1
            doc_id = int(source["document_id"])
            quote_raw = str(source.get("quote") or "")
            quote_n = _norm(quote_raw)
            quote_lines = [ln for ln in _norm_lines(quote_raw) if ln]
            hit_blocks = [
                bid for bid, btext in norm_blocks.get(doc_id, {}).items() if quote_n and quote_n in btext
            ]
            match_mode = "exact" if hit_blocks else None
            if not hit_blocks and quote_lines:
                # Line-set fallback: every normalized quote line must appear as a
                # normalized line of the block surface.
                hit_blocks = [
                    bid
                    for bid, blines in line_blocks.get(doc_id, {}).items()
                    if all(ln in blines for ln in quote_lines)
                ]
                if hit_blocks:
                    match_mode = "line_fallback"
            new_chunk_ids: list[str] = []
            if hit_blocks:
                # Prefer chunks whose own text carries the quote; else every chunk
                # of the hit blocks (table parts, narrative chunks).
                for (c_doc, c_id), c_block_ids in sorted(chunk_to_blocks.items()):
                    if c_doc != doc_id:
                        continue
                    if quote_n and quote_n in norm_chunks.get((c_doc, c_id), ""):
                        new_chunk_ids.append(c_id)
                if not new_chunk_ids and match_mode == "line_fallback":
                    for (c_doc, c_id), c_block_ids in sorted(chunk_to_blocks.items()):
                        if c_doc != doc_id:
                            continue
                        clines = line_chunks.get((c_doc, c_id), set())
                        if all(ln in clines for ln in quote_lines):
                            new_chunk_ids.append(c_id)
                if not new_chunk_ids:
                    for (c_doc, c_id), c_block_ids in sorted(chunk_to_blocks.items()):
                        if c_doc == doc_id and any(bid in hit_blocks for bid in c_block_ids):
                            new_chunk_ids.append(c_id)
            if not new_chunk_ids and not hit_blocks and quote_lines:
                # Block surface missed (e.g. LaTeX-escaped table cells); fall back
                # to chunk surfaces, where the chunker has normalized the table.
                for (c_doc, c_id), c_block_ids in sorted(chunk_to_blocks.items()):
                    if c_doc != doc_id:
                        continue
                    clines = line_chunks.get((c_doc, c_id), set())
                    if all(ln in clines for ln in quote_lines):
                        new_chunk_ids.append(c_id)
                if new_chunk_ids:
                    match_mode = "line_fallback"
            new_source = dict(source)
            new_source["block_ids"] = sorted(hit_blocks)
            new_source["chunk_ids"] = sorted(set(new_chunk_ids))
            new_source["remap_mode"] = match_mode or "unmatched"
            new_sources.append(new_source)
            if new_chunk_ids:
                report["matched_sources"] += 1
                if match_mode == "line_fallback":
                    report["matched_line_fallback"] += 1
                else:
                    report["matched_exact"] += 1
            else:
                report["unmatched"].append(
                    {
                        "item_id": str(item["id"]),
                        "document_id": doc_id,
                        "old_chunk_ids": source.get("chunk_ids"),
                        "quote_prefix": str(source.get("quote"))[:80],
                    }
                )
        new_item["expected_sources"] = new_sources
        remapped.append(new_item)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gold_out = OUT_DIR / "remapped_gold.jsonl"
    with gold_out.open("w", encoding="utf-8") as handle:
        for item in remapped:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    (OUT_DIR / "remap_report.json").write_text(
        json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"remap: {report['matched_sources']}/{report['total_sources']} sources matched "
        f"(exact {report['matched_exact']}, line_fallback {report['matched_line_fallback']}, "
        f"unmatched {len(report['unmatched'])}) -> {gold_out}"
    )
    for entry in report["unmatched"]:
        print(
            f"  UNMATCHED {entry['item_id']} doc{entry['document_id']} "
            f"{entry['old_chunk_ids']}: {entry['quote_prefix']!r}"
        )
    return 0


# --------------------------------------------------------------------------
# phase grid
# --------------------------------------------------------------------------


def phase_grid() -> int:
    import psycopg

    gold_path = OUT_DIR / "remapped_gold.jsonl"
    if not gold_path.is_file():
        raise SystemExit(f"missing {gold_path}; run --phase remap first")
    gold_items = [json.loads(line) for line in gold_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(gold_items) != 100:
        raise SystemExit(f"expected 100 remapped gold items, got {len(gold_items)}")

    # SP surfaces for rerank passages + error-analysis quote checks.
    with psycopg.connect(SP_DSN) as conn:
        chunk_texts = {
            (int(r[0]), str(r[1])): str(r[2])
            for r in conn.execute("SELECT document_id, chunk_id, text FROM chunks").fetchall()
        }
        block_texts = {
            (int(r[0]), int(r[1])): str(r[2])
            for r in conn.execute(
                "SELECT p.document_id, b.id, b.text FROM blocks b JOIN pages p ON p.id = b.page_id"
            ).fetchall()
        }

    query_cache = json.loads(PROD_QUERY_CACHE.read_text(encoding="utf-8"))
    if query_cache.get("model") != LOCAL_EMBED_MODEL:
        raise SystemExit(f"query cache model {query_cache.get('model')!r} != {LOCAL_EMBED_MODEL!r}")
    query_vectors = {k: [float(x) for x in v] for k, v in query_cache["vectors"].items()}
    if len(query_vectors) != 100:
        raise SystemExit(f"expected 100 cached query vectors, got {len(query_vectors)}")

    git_sha = git_head_sha()
    cfg_hash = config_hash(DEFAULT_CONFIG_DIR)
    print(f"git_sha={git_sha} config_hash={cfg_hash}")

    gateway = _NoHostedGateway()
    local_embed = LocalEmbedGateway()
    local_rerank = LocalRerankGateway()
    from apps.api.nim_gateway.local_embed import EmbedRoutingGateway

    routing = EmbedRoutingGateway(hosted=gateway, local_embed=local_embed, local_rerank=local_rerank)
    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    deps = PipelineDeps(
        gateway=routing,
        store=store,
        lexical_repo=PsycopgLexicalRepository(SP_DSN),
        scope_repo=PsycopgDocumentScopeRepository(SP_DSN),
        collection_id=COLLECTION_ID,
        collection_name=SP_COLLECTION,
        chunk_texts=chunk_texts,
    )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now(UTC).isoformat()
    per_config: dict[str, dict[str, Any]] = {}
    try:
        for name in CONFIG_NAMES:
            started = time.perf_counter()
            result = run_config(
                name,
                gold_items,
                deps,
                query_vectors_by_item=query_vectors,
                traces_path=OUT_DIR / f"traces_sp_{name}.jsonl",
            )
            wall_s = time.perf_counter() - started
            report = result.report
            (OUT_DIR / f"metrics_sp_{name}.json").write_text(report_to_json(report) + "\n", encoding="utf-8")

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
            (OUT_DIR / f"errors_sp_{name}.json").write_text(errors.to_json() + "\n", encoding="utf-8")
            latency = _stage_latency(result.runs_by_item)
            (OUT_DIR / f"stage_latency_sp_{name}.json").write_text(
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
                        "gold_dataset": "final_v1 rev-3 (remapped to single-pass chunk ids)",
                        "ablation": "p5-t05-single-parse",
                        "corpus": {
                            "database": SP_DB,
                            "qdrant_collection": SP_COLLECTION,
                            "parse_mode": "single",
                        },
                        "created_at": created_at,
                        "metrics": json.loads(report_to_json(report)),
                        "error_counts": errors.counts,
                    },
                    sort_keys=True,
                ),
                "created_at": created_at,
            }
            run_id = write_eval_run(PROD_DSN, row)
            per_config[name] = {
                "report": report,
                "latency": latency,
                "gateway_calls": result.gateway_calls,
                "wall_s": wall_s,
                "eval_run_id": run_id,
            }
            print(
                f"sp-{name}: chunkR@8={report.recall_at_k_chunk} pageR@8={report.recall_at_k_page} "
                f"mrr={report.mrr} calls={result.gateway_calls} eval_run_id={run_id} wall={wall_s:.1f}s"
            )

        remap_report = json.loads((OUT_DIR / "remap_report.json").read_text(encoding="utf-8"))
        (OUT_DIR / "single_parse_manifest.json").write_text(
            json.dumps(
                {
                    "git_sha": git_sha,
                    "cfg_hash": cfg_hash,
                    "created_at": created_at,
                    "gold": "final_v1 rev-3 remapped (quotes re-located in the single-pass corpus)",
                    "corpus_database": SP_DB,
                    "qdrant_collection": SP_COLLECTION,
                    "parse_mode": "single",
                    "hosted_calls": 0,
                    "remap": {
                        "matched_sources": remap_report["matched_sources"],
                        "total_sources": remap_report["total_sources"],
                        "unmatched_count": len(remap_report["unmatched"]),
                    },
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
        (OUT_DIR / "ablation_metrics_single_parse.csv").write_text(
            metrics_csv_rows(
                {
                    f"single_parse_{name}": {
                        "recall_at_k": per_config[name]["report"].recall_at_k_chunk,
                        "mrr": per_config[name]["report"].mrr,
                        "correctness": None,
                    }
                    for name in CONFIG_NAMES
                }
            ),
            encoding="utf-8",
        )
        print(f"wrote single-parse artifacts under {OUT_DIR}")
        return 0
    finally:
        local_embed.close()
        local_rerank.close()


PHASES = {"parse": phase_parse, "build": phase_build, "remap": phase_remap, "grid": phase_grid}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", required=True, choices=sorted(PHASES))
    args = parser.parse_args(argv)
    return PHASES[args.phase]()


if __name__ == "__main__":
    raise SystemExit(main())