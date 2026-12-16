"""P2-T08 proof hardening: live 4096-dim embeddings + live Qdrant + real fixtures.

Closes the five assessment gaps on top of the offline P2-T08 proofs:
  1. real hosted NIM embeddings (measured 4096 dims, D-P0-03) instead of the
     dim-8 sender stand-in;
  2. a live Qdrant server instead of the in-memory REST fake;
  3./5. the recorded multi-page EN/HI fixture with real parsed table geometry
     and genuinely embedded Devanagari (no placeholder fallback);
  4. real pinned-tokenizer counts (the worker glue reads
     ``counting.tokenizer_assets_dir``; this script asserts ``kind == "real"``
     before spending any quota).

Hosted-call authorization follows the P0-T04/P0-T06 pattern: a
``fixtures_only: false`` settings file beneath storage/ plus the env gates
``CITERAG_ALLOW_LIVE_NIM=true`` and ``CITERAG_LIVE_CALL_REASON`` equal to
``LIVE_REASON`` below. ``NVIDIA_API_KEY`` comes from the environment or the
repo ``.env`` and is never printed.

Writes:
- proof/P2/live_index_proof.md — identity, quota, live Qdrant reconciliation,
  dense-search rank checks, audit-CLI verdict, limitations.
- proof/P2/live_quota_usage.md — ledger reconciliation for the live run.

Requires CITERAG_PG_DSN (real PostgreSQL, migrations applied and rolled
back), a live Qdrant at CITERAG_QDRANT_URL (default http://127.0.0.1:6333),
and the recorded multipage parse fixtures in proof/P1.
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

PG_DSN = os.environ.get("CITERAG_PG_DSN", "")
if not PG_DSN:
    raise SystemExit(
        "CITERAG_PG_DSN is required (real PostgreSQL); migrations are applied and "
        "rolled back by this script."
    )
QDRANT_URL = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")

import psycopg  # noqa: E402

# Reuse the committed offline-proof helpers (block extraction, bootstrap,
# provenance links, audit CLI runner) so the live run indexes exactly the
# same corpus shape.
import scripts.generate_index_audit_proof as audit  # noqa: E402
from apps.api.config import load_settings  # noqa: E402
from apps.api.db import migrate  # noqa: E402
from apps.api.hosted_calls import HostedCallError  # noqa: E402
from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION  # noqa: E402
from apps.api.nim_gateway.contracts import EXPECTED_MODELS  # noqa: E402
from apps.api.nim_gateway.rate_limit import CallLedger  # noqa: E402
from apps.api.nim_gateway.resilience import HostedCallGateway, load_gateway_controls  # noqa: E402
from apps.api.nim_gateway.transport import HttpxSender  # noqa: E402
from apps.api.repositories.chunks import PsycopgChunkRepository  # noqa: E402
from apps.api.repositories.vector_store import QdrantStore  # noqa: E402
from apps.worker.tasks.embed import _chunking_assets_dir, plan_chunk_inputs, run_embedding  # noqa: E402
from packages.chunking.tokenizer import get_counter  # noqa: E402
from packages.eval import report_quota  # noqa: E402

PROOF_DIR = REPO_ROOT / "proof" / "P2"
LIVE_SETTINGS = REPO_ROOT / "storage" / "p2-t08-live.yaml"
LIVE_SETTINGS_DEFAULT = (
    "environment: development\n"
    "fixtures_only: false\n"
    "development_user_id: p2-t08-live\n"
    "log_level: INFO\n"
)
LIVE_REASON = (
    "P2-T08 proof hardening: real 4096-dim embeddings, live Qdrant, real "
    "multi-page fixtures"
)
COLLECTION = audit.COLLECTION
EMBED_MODEL = EXPECTED_MODELS["embed"]
# Quota gate: abort before the first live send if the plan exceeds this many
# batched embed calls. 5 documents x 1 batch each (<=32 inputs per batch) = 5,
# plus 1 batched query-embedding call made directly through the gateway = 6.
MAX_BATCH_CALLS = 6


class CountingSender:
    """Delegates to the live sender and counts actual HTTP attempts."""

    def __init__(self, inner: HttpxSender) -> None:
        self._inner = inner
        self.attempts = 0

    def send(self, request):  # noqa: ANN001 - Sender protocol
        self.attempts += 1
        return self._inner.send(request)

    def close(self) -> None:
        self._inner.close()

    def __enter__(self) -> CountingSender:
        self._inner.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        self._inner.__exit__(exc_type, exc, tb)


def _ensure_api_key() -> None:
    """NVIDIA_API_KEY from the environment, else the repo .env. Never printed."""
    if os.environ.get("NVIDIA_API_KEY"):
        return
    env_path = REPO_ROOT / ".env"
    if not env_path.is_file():
        raise SystemExit("NVIDIA_API_KEY is not set and no .env was found")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("NVIDIA_API_KEY="):
            value = line.split("=", 1)[1].strip().strip("\"'")
            if value:
                os.environ["NVIDIA_API_KEY"] = value
                return
    raise SystemExit("NVIDIA_API_KEY is not set and .env carries no value")


def _load_live_settings():
    from apps.api.config import Settings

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


def _passed(ledger: CallLedger) -> int:
    return sum(1 for entry in ledger.entries if entry.outcome == "passed")


def _multipage_document() -> dict:
    """The recorded four-page EN/HI fixture, one page per recorded sample."""
    pages = []
    for page_no in range(1, 5):
        path = audit.P1_DIR / f"parse_multipage_real_p{page_no}.json"
        if not path.is_file():
            raise SystemExit(
                f"Missing recording {path}: run apps.parse_service.client_p1 with "
                "tests/fixtures/parse/manifest_p2_hardening.json against the live "
                "parse service first."
            )
        pages.append({"page_no": page_no, "blocks": audit._p1_blocks(path)})
    return {
        "key": "multipage_real",
        "filename": "multipage_real.pdf",
        "lang_hint": "en",
        "pages": pages,
    }


def _qdrant_identity() -> dict:
    import httpx

    with httpx.Client(timeout=120.0, trust_env=False) as client:
        health = client.get(QDRANT_URL.rstrip("/") + "/")
        health.raise_for_status()
        body = health.json()
        # The root endpoint carries title/version/commit at the top level; some
        # deployments nest them under "result". Accept both.
        result = body.get("result") or body
        collections = client.get(QDRANT_URL.rstrip("/") + "/collections")
        collections.raise_for_status()
        payload = collections.json().get("result", [])
        # Qdrant 1.20+ wraps the list: {"result": {"collections": [...]}}.
        if isinstance(payload, dict):
            payload = payload.get("collections", [])
        names = {item["name"] for item in payload}
        if COLLECTION in names:
            deleted = client.delete(QDRANT_URL.rstrip("/") + f"/collections/{COLLECTION}")
            deleted.raise_for_status()
    return {
        "title": result.get("title"),
        "version": result.get("version"),
        "commit": result.get("commit"),
        "collection_dropped_for_clean_slate": COLLECTION in names,
    }


def _pick_query_row(rows: list) -> object:
    """Prefer a Devanagari-bearing chunk (exercises HI dense vectors), else first."""
    for row in rows:
        if audit._has_devanagari(row.embed_text):
            return row
    return rows[0]


def _mask_dsn(dsn: str) -> str:
    if "@" in dsn:
        scheme, rest = dsn.split("://", 1)
        return f"{scheme}://***@{rest.split('@', 1)[1]}"
    return dsn


def main() -> int:
    _ensure_api_key()
    settings = _load_live_settings()
    controls = load_gateway_controls()

    counter = get_counter(_chunking_assets_dir())
    assert counter.kind == "real", (
        f"pinned tokenizer assets missing; counter fell back to {counter.kind!r} "
        "(gap 4 regression guard)"
    )

    multipage = _multipage_document()
    qdrant = _qdrant_identity()

    repo = PsycopgChunkRepository(PG_DSN)
    ledger = CallLedger()
    sender = CountingSender(HttpxSender(settings, expected_reason=LIVE_REASON))
    gateway = HostedCallGateway(sender, controls=controls, secrets=(settings.nim_api_key,), ledger=ledger)
    # 4096-dim point writes on this host have been observed to take ~60s
    # server-side; the default 30s client timeout aborts a write that would
    # otherwise succeed, so allow generous headroom.
    store = QdrantStore(QDRANT_URL, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0)
    store.ensure_collection(COLLECTION)

    migrate.up(PG_DSN)
    try:
        with psycopg.connect(PG_DSN) as conn:
            docs = audit._bootstrap(conn, [*audit._fixture_documents(), multipage])
        document_ids = [doc["id"] for doc in docs]

        # Plan offline first: the quota gate runs before any live send.
        planned = {}
        estimated_sends = 0
        for doc in docs:
            items, links = plan_chunk_inputs(repo=repo, document_id=doc["id"])
            planned[doc["key"]] = (items, links)
            estimated_sends += math.ceil(len(items) / controls.embed_batch_limit)
        if estimated_sends > MAX_BATCH_CALLS:
            raise SystemExit(
                f"quota gate: {estimated_sends} batched embed calls planned exceeds "
                f"MAX_BATCH_CALLS={MAX_BATCH_CALLS}; refusing to spend hosted quota"
            )

        # Run 1: first ingestion through the live gateway (real 4096-dim NIM).
        summaries = {}
        runs2 = {}
        for doc in docs:
            items, links = planned[doc["key"]]
            summary = run_embedding(
                repo=repo, gateway=gateway, document_id=doc["id"], items=items,
                continuation_links=links,
            )
            assert summary["failed"] == 0, summary
            assert summary["embedded"] == len(items), summary
            summaries[doc["key"]] = {**summary, "planned": len(items), "links": links}
        first_run_attempts = sender.attempts
        first_run_passed = _passed(ledger)
        run1_entries = list(ledger.entries)
        total_chunks = sum(s["planned"] for s in summaries.values())

        # Measured dimension: every embedded row must carry the frozen width.
        dims = {
            row.vector_dim
            for doc in docs
            for row in repo.list_chunks(document_id=doc["id"])
            if row.embed_status == "embedded"
        }
        assert dims == {NATIVE_EMBED_DIMENSION}, (
            f"response widths {dims} disagree with the frozen {NATIVE_EMBED_DIMENSION} (D-P0-03)"
        )

        # Land the real vectors in the live Qdrant and reconcile per document.
        landed = 0
        for doc in docs:
            landed += audit._land_vectors(repo, store, doc, doc["collection_id"])
            repo.set_document_status(document_id=doc["id"], status="indexed")
        assert landed == total_chunks, (landed, total_chunks)

        # Dense rank checks with one batched query embedding (input_type query).
        query_rows = [_pick_query_row(repo.list_chunks(document_id=doc["id"])) for doc in docs]
        query_texts = [row.embed_text for row in query_rows]
        query_result = gateway.call(
            "embed",
            {
                "model": EMBED_MODEL,
                "input": query_texts,
                "input_type": "query",
                "modality": "text",
                "encoding_format": "float",
                "truncate": "NONE",
            },
        )
        assert query_result.ok, query_result
        query_vectors = {
            int(entry["index"]): [float(value) for value in entry["embedding"]]
            for entry in query_result.body["data"]
        }
        search_results = []
        for doc, row, vector in zip(docs, query_rows, [query_vectors[i] for i in range(len(docs))]):
            hits = store.search(
                COLLECTION, vector=vector, collection_id=doc["collection_id"], doc_id=doc["id"], limit=5
            )
            assert hits, f"{doc['key']}: scoped search returned no hits"
            assert hits[0].payload.chunk_id == row.chunk_id, (
                f"{doc['key']}: rank-1 is {hits[0].payload.chunk_id}, expected {row.chunk_id}"
            )
            assert all(hit.payload.doc_id == doc["id"] for hit in hits), "scope leaked"
            search_results.append(
                {
                    "document": doc["key"],
                    "chunk_id": row.chunk_id,
                    "rank": 1,
                    "score": round(hits[0].score, 6),
                    "devanagari": audit._has_devanagari(row.embed_text),
                }
            )
        # Cross-document scoping: document A's scope never sees B's vectors.
        first_doc = docs[0]
        leak_hits = store.search(
            COLLECTION,
            vector=query_vectors[1],
            collection_id=first_doc["collection_id"],
            doc_id=first_doc["id"],
            limit=5,
        )
        assert all(hit.payload.doc_id == first_doc["id"] for hit in leak_hits), "cross-doc leak"
        query_attempts = sender.attempts

        # Run 2: identical reingestion — zero hosted sends, full cache absorption.
        for doc in docs:
            items, links = planned[doc["key"]]
            summary = run_embedding(
                repo=repo, gateway=gateway, document_id=doc["id"], items=items,
                continuation_links=links,
            )
            runs2[doc["key"]] = summary
            # run_embedding leaves the document at 'embedding' on success (the
            # store-landing step owns the advance to 'indexed'); reingestion
            # re-enters 'embedding', so advance again before the audit CLI.
            repo.set_document_status(document_id=doc["id"], status="indexed")
        reingestion_attempts = sender.attempts - query_attempts
        reingestion_hits = sum(s["cache_hits"] for s in runs2.values())
        assert reingestion_attempts == 0, f"reingestion spent {reingestion_attempts} sends"
        assert reingestion_hits == total_chunks, (reingestion_hits, total_chunks)
        assert all(s["failed"] == 0 for s in runs2.values())

        # Audit CLI: clean index verdict.
        id_list = ",".join(str(i) for i in document_ids)
        clean = audit._run_cli(["--documents", id_list, "--reingestion-sends", "0"])
        assert clean.returncode == 0, clean.stdout + clean.stderr

        # Quota reconciliation over the run-1 ledger slice (query and reingestion
        # entries are documented separately in the proof).
        quota = report_quota.reconcile_quota(
            run1_entries,
            first_run_sends=first_run_passed,
            reingestion_sends=0,
            reingestion_cache_hits=reingestion_hits,
            embedded_chunks=total_chunks * 2,
        )
        assert quota.ok, quota
        report_quota.write_quota_markdown(
            quota,
            PROOF_DIR / "live_quota_usage.md",
            title="P2-T08 hardening — live quota usage",
            notes=[
                "LIVE run: real `HostedCallGateway` + `HttpxSender` against the NIM "
                "embed endpoint under the P0-T04 authorization pattern; reason "
                f"`{LIVE_REASON}`.",
                f"Run-1 ledger `passed` ({first_run_passed}) reconciles with run-1 "
                "batched sends; HTTP attempts "
                f"{first_run_attempts} (retries would show as extra attempts).",
                f"One extra batched call ({query_attempts - first_run_attempts} attempt(s)) "
                "embedded the dense-search query vectors (`input_type: query`).",
                "Identical reingestion spent zero sends; the persistent cache absorbed "
                f"all {total_chunks} chunks.",
            ],
        )

        # -- live_index_proof.md ------------------------------------------------
        batch_shapes = {
            doc["key"]: math.ceil(len(planned[doc["key"]][0]) / controls.embed_batch_limit)
            for doc in docs
        }
        (PROOF_DIR / "live_index_proof.md").write_text(
            "\n".join(
                [
                    "# P2-T08 hardening — live indexing proof",
                    "",
                    "Generated by `scripts/generate_live_index_proof.py`. Closes assessment "
                    "gaps 1-5 on top of the offline P2-T08 proofs.",
                    "",
                    "## Identity",
                    "",
                    f"- Embedding model: `{EMBED_MODEL}`; measured response width "
                    f"**{NATIVE_EMBED_DIMENSION}** dims on every embedded row (D-P0-03, "
                    "read from the first real response, never configured).",
                    f"- Token counting: pinned tokenizer **real** "
                    f"(`{counter.method_version}`); the worker glue reads "
                    "`counting.tokenizer_assets_dir` (gap-4 regression fixed, test "
                    "`test_chunking_assets_dir_reads_frozen_config_key`).",
                    f"- Vector store: live Qdrant **{qdrant['version']}** "
                    f"(`{qdrant['commit']}`) at `{_mask_dsn(QDRANT_URL)}`; collection "
                    f"`{COLLECTION}` recreated clean for this run: "
                    f"{qdrant['collection_dropped_for_clean_slate']}.",
                    f"- PostgreSQL: `{_mask_dsn(PG_DSN)}` (migrations applied and rolled "
                    "back by the script).",
                    f"- Hosted-call reason: `{LIVE_REASON}`.",
                    "",
                    "## Corpus",
                    "",
                    f"- {len(docs)} documents, {total_chunks} chunks: the three recorded "
                    "single-page P1 fixtures, the frozen table corpus, and the recorded "
                    "**four-page EN/HI fixture with real parsed table geometry and an "
                    "embedded Devanagari font** (gaps 3+5; recorded via "
                    "`apps/parse_service/client_p1.py` from "
                    "`tests/fixtures/parse/manifest_p2_hardening.json`).",
                    f"- Planned batch shapes per document (limit "
                    f"{controls.embed_batch_limit}): {json.dumps(batch_shapes)}.",
                    "",
                    "## Live run",
                    "",
                    f"- Run-1 batched embed calls: **{first_run_passed}** "
                    f"(HTTP attempts {first_run_attempts}).",
                    f"- Dense-search query embedding: **1** batched call "
                    f"(attempts {query_attempts - first_run_attempts}).",
                    f"- Reingestion: **0** sends, **{reingestion_hits}** cache hits "
                    f"(persistent `embed_cache`, P2-T06).",
                    f"- Vectors landed in live Qdrant: **{landed}** points; per-document "
                    "reconciliation clean (missing `[]`, mismatched `[]`, orphaned `[]`).",
                    "",
                    "## Dense rank-1 checks (real 4096-dim vectors)",
                    "",
                    "| Document | Query chunk | Rank | Score | Devanagari |",
                    "| --- | --- | --- | --- | --- |",
                    *(
                        f"| {r['document']} | `{r['chunk_id']}` | {r['rank']} | "
                        f"{r['score']} | {'yes' if r['devanagari'] else 'no'} |"
                        for r in search_results
                    ),
                    "",
                    "Every scoped search returns its source chunk at rank 1; document "
                    "scopes never leak (cross-document probe asserted).",
                    "",
                    "## Audit CLI",
                    "",
                    "```",
                    clean.stdout.strip(),
                    "```",
                    "",
                    "## Limitations (documented, not assumed away)",
                    "",
                    "- The table-corpus fixture document still uses synthetic bbox geometry "
                    "(its frozen examples carry no source-page coordinates); the new "
                    "multipage fixture carries recorded geometry verbatim.",
                    "- The old `multilingual_en_hi` recording still needs the documented "
                    f"repair: {audit.FIXTURE_REPAIR}",
                    "- The vector-store `lang` payload uses the Devanagari-presence "
                    "heuristic (en/hi only); a production langid pass is out of P2 scope.",
                    "- Devanagari renders without complex-text shaping (logical code-point "
                    "order); fixture strings avoid leading matras.",
                    "",
                    "## Verdict",
                    "",
                    "PASS — real hosted 4096-dim embeddings, live Qdrant persistence and "
                    "scoped dense search, real multi-page parsed fixtures, real tokenizer "
                    "counts, and zero-call reingestion all verified in one run.",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        print(f"documents: {[(d['key'], d['id']) for d in docs]}")
        print(
            f"chunks: {total_chunks} | run-1 sends: {first_run_passed} "
            f"(attempts {first_run_attempts}) | query attempts: "
            f"{query_attempts - first_run_attempts} | reingestion sends: "
            f"{reingestion_attempts} | cache hits: {reingestion_hits}"
        )
        print(f"qdrant: {qdrant['version']} | dim: {NATIVE_EMBED_DIMENSION} | counter: {counter.kind}")
        print(f"wrote {PROOF_DIR / 'live_index_proof.md'}")
        print(f"wrote {PROOF_DIR / 'live_quota_usage.md'}")
        return 0
    finally:
        sender.close()
        migrate.down(PG_DSN, all=True)


if __name__ == "__main__":
    raise SystemExit(main())