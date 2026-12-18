"""P2-T06: cached embeddings + chunk provenance persistence — offline, zero hosted calls.

Covers migration 0004 (chunks, chunk_blocks, embed_cache), the embedding
worker task on top of HostedCallGateway (P2-T05), normalized-text-hash +
model cache identity (D-F09/D-P0-03), dimension read from the first real
response, collision/failure handling that never returns another model's
vector, and idempotent reingestion with zero embedding API calls.

Routine tests run offline against in-memory fakes and scripted senders;
PostgreSQL-backed tests run only when CITTERAG_PG_DSN is set.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.nim_gateway.rate_limit import CallLedger
from apps.api.nim_gateway.resilience import CallResult, HostedCallGateway
from apps.api.nim_gateway.transport import TransportResponse
from apps.api.repositories.chunks import EmbedCacheCollisionError
from apps.worker.tasks.embed import (
    DimensionMismatchError,
    EmbedChunkInput,
    normalize_embed_text,
    plan_batches,
    run_embedding,
    sha256_text,
)
from tests.test_nim_resilience import FIXED_NOW, make_controls

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = REPO_ROOT / "apps" / "api" / "migrations"
MIGRATION_0004 = MIGRATIONS / "0004_embedding_cache.sql"
MIGRATION_0004_DOWN = MIGRATIONS / "0004_embedding_cache_down.sql"
PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")

EMBED_MODEL = EXPECTED_MODELS["embed"]


# ---------------------------------------------------------------------------
# Offline fakes: in-memory chunk repository + deterministic stub gateway
# ---------------------------------------------------------------------------


def vector_for(model: str, text: str, dim: int) -> list[float]:
    """Deterministic per-(model, text) vector; distinct models never collide."""

    digest = hashlib.sha256(f"{model}\x00{text}".encode()).digest()
    return [round(((digest[i % len(digest)] * (i + 7)) % 251) / 250.0, 4) for i in range(dim)]


@dataclass
class StoredChunkRow:
    id: int
    document_id: int
    chunk_id: str
    chunk_type: str
    text: str
    embed_text: str
    token_count: int
    section_path: str | None
    page_start: int
    page_end: int
    continues_from: int | None
    html: str | None
    embed_sha256: str | None
    embed_model: str | None
    vector_dim: int | None
    vector_ref: str | None
    embed_status: str
    embed_error: str | None


@dataclass
class CacheRow:
    text_sha256: str
    model: str
    vector_dim: int
    vector_ref: str
    vector: list[float]


class InMemoryChunkRepo:
    """Fake of the ChunkRepository protocol with SQL-equivalent guarantees:
    UNIQUE(document_id, chunk_id) upsert, PK (text_sha256, model) cache with
    collision rejection, and injectable write failures."""

    def __init__(
        self,
        *,
        fail_put_shas: frozenset[str] = frozenset(),
        hide_from_get: frozenset[str] = frozenset(),
    ) -> None:
        self.chunks: dict[tuple[int, str], StoredChunkRow] = {}
        self.provenance: dict[int, list[tuple[int, int]]] = {}
        self.cache: dict[tuple[str, str], CacheRow] = {}
        self.statuses: list[tuple[str, str | None]] = []
        self._next_pk = 1
        self.block_rows: list[tuple] = []
        self._fail_put_shas = fail_put_shas
        # Simulates a stale reader (concurrent writer inserts between the
        # cache lookup and the cache put): these shas read as misses.
        self._hide_from_get = hide_from_get

    # document status -------------------------------------------------------

    def set_document_status(self, *, document_id: int, status: str, error: str | None = None) -> None:
        self.statuses.append((status, error))

    # chunks ----------------------------------------------------------------

    def upsert_chunks(self, *, document_id: int, items: list[EmbedChunkInput]) -> list[StoredChunkRow]:
        out: list[StoredChunkRow] = []
        for item in items:
            key = (document_id, item.chunk_id)
            row = self.chunks.get(key)
            if row is None:
                row = StoredChunkRow(
                    id=self._next_pk,
                    document_id=document_id,
                    chunk_id=item.chunk_id,
                    chunk_type=item.chunk_type,
                    text=item.text,
                    embed_text=item.embed_text,
                    token_count=item.token_count,
                    section_path=item.section_path,
                    page_start=item.page_start,
                    page_end=item.page_end,
                    continues_from=item.continues_from,
                    html=item.html,
                    embed_sha256=None,
                    embed_model=None,
                    vector_dim=None,
                    vector_ref=None,
                    embed_status="pending",
                    embed_error=None,
                )
                self._next_pk += 1
                self.chunks[key] = row
            else:
                row.chunk_type = item.chunk_type
                row.text = item.text
                row.embed_text = item.embed_text
                row.token_count = item.token_count
                row.section_path = item.section_path
                row.page_start = item.page_start
                row.page_end = item.page_end
                row.continues_from = item.continues_from
                row.html = item.html
                row.embed_status = "pending"
                row.embed_error = None
            self.provenance[row.id] = [(block_id, order) for order, block_id in enumerate(item.block_ids)]
            out.append(row)
        return out

    def list_chunks(self, *, document_id: int) -> list[StoredChunkRow]:
        return [row for (doc, _), row in self.chunks.items() if doc == document_id]

    def list_document_blocks(self, *, document_id: int) -> list[tuple]:
        return list(self.block_rows)

    def link_continuations(self, *, document_id: int, links: list[tuple[str, str]]) -> None:
        by_chunk_id = {
            row.chunk_id: row for (doc, _), row in self.chunks.items() if doc == document_id
        }
        for chunk_id, from_chunk_id in links:
            row = by_chunk_id.get(chunk_id)
            source = by_chunk_id.get(from_chunk_id)
            if row is not None and source is not None:
                row.continues_from = source.id

    def set_chunk_embed_result(
        self,
        *,
        chunk_pk: int,
        status: str,
        error: str | None = None,
        embed_sha256: str | None = None,
        embed_model: str | None = None,
        vector_dim: int | None = None,
        vector_ref: str | None = None,
    ) -> None:
        row = next(r for r in self.chunks.values() if r.id == chunk_pk)
        row.embed_status = status
        row.embed_error = error
        if embed_sha256 is not None:
            row.embed_sha256 = embed_sha256
        if embed_model is not None:
            row.embed_model = embed_model
        if vector_dim is not None:
            row.vector_dim = vector_dim
        if vector_ref is not None:
            row.vector_ref = vector_ref

    # embed cache ------------------------------------------------------------

    def get_cached_vector(self, *, text_sha256: str, model: str) -> CacheRow | None:
        if text_sha256 in self._hide_from_get:
            return None
        return self.cache.get((text_sha256, model))

    def put_cached_vector(
        self,
        *,
        text_sha256: str,
        model: str,
        vector_dim: int,
        vector_ref: str,
        vector: list[float],
    ) -> None:
        if text_sha256 in self._fail_put_shas:
            raise RuntimeError("vector store transaction failed")
        key = (text_sha256, model)
        existing = self.cache.get(key)
        if existing is not None:
            if list(existing.vector) != list(vector) or existing.vector_dim != vector_dim:
                raise EmbedCacheCollisionError(
                    f"embed cache collision for {text_sha256[:12]}… under model {model}: "
                    "stored vector differs from the new one; refusing to overwrite"
                )
            return  # idempotent: identical vector already cached
        self.cache[key] = CacheRow(
            text_sha256=text_sha256,
            model=model,
            vector_dim=vector_dim,
            vector_ref=vector_ref,
            vector=list(vector),
        )


class StubGateway:
    """Offline gateway double returning deterministic per-(model, text) vectors."""

    def __init__(
        self,
        *,
        model: str = EMBED_MODEL,
        dim: int = 5,
        fail_texts: frozenset[str] = frozenset(),
        resp_model: str | None = None,
        dim_schedule: list[int] | None = None,
    ) -> None:
        self.model = model
        self.dim = dim
        self.fail_texts = set(fail_texts)
        self.resp_model = resp_model
        self.dim_schedule = list(dim_schedule) if dim_schedule else None
        self.calls: list[list[str]] = []

    def call(self, role: str, body: dict) -> CallResult:
        assert role == "embed"
        inputs = list(body["input"])
        self.calls.append(inputs)
        if any(text in self.fail_texts for text in inputs):
            return CallResult(
                ok=False, status_code=429, body=None, attempts=4, cache_hit=False,
                latency_ms=1.0, error="throttled", fallback=None,
            )
        dim = self.dim
        if self.dim_schedule:
            dim = self.dim_schedule[min(len(self.calls) - 1, len(self.dim_schedule) - 1)]
        data = [
            {"index": i, "embedding": vector_for(self.model, text, dim)}
            for i, text in enumerate(inputs)
        ]
        return CallResult(
            ok=True, status_code=200,
            body={"model": self.resp_model or self.model, "data": data, "usage": {"total_tokens": len(inputs)}},
            attempts=1, cache_hit=False, latency_ms=1.0, error=None, fallback=None,
        )


class EmbeddingSender:
    """Scripted-sender double for the real HostedCallGateway: answers every
    embed request with deterministic vectors and counts hosted sends."""

    def __init__(self, *, dim: int = 5) -> None:
        self.dim = dim
        self.calls: list[list[str]] = []

    def send(self, request) -> TransportResponse:
        inputs = list(request.body["input"])
        self.calls.append(inputs)
        data = [
            {"object": "embedding", "index": i, "embedding": vector_for(request.model, text, self.dim)}
            for i, text in enumerate(inputs)
        ]
        return TransportResponse(
            200,
            {"content-type": "application/json"},
            {"model": request.model, "data": data, "usage": {"total_tokens": len(inputs)}},
        )


def make_items(count: int, *, prefix: str = "chunk") -> list[EmbedChunkInput]:
    return [
        EmbedChunkInput(
            chunk_id=f"{prefix}-{i:04d}",
            text=f"text body {i} " + ("word " * 20),
            embed_text=f"Section > Subsection: text body {i} " + ("word " * 20),
            token_count=25 + i,
            block_ids=[100 + i * 2, 101 + i * 2],
            page_start=1 + (i % 3),
            page_end=1 + (i % 3),
        )
        for i in range(count)
    ]


# ---------------------------------------------------------------------------
# Normalization + hashing (cache identity: normalized text hash AND model)
# ---------------------------------------------------------------------------


def test_normalize_collapses_whitespace_and_composes_unicode():
    assert normalize_embed_text("  Hello  \n  world  ") == "Hello world"
    # NFKC: decomposed é (e + combining acute) composes to precomposed é
    assert normalize_embed_text("café") == normalize_embed_text("café")
    assert normalize_embed_text("   ") == ""


def test_sha256_text_is_stable_and_content_keyed():
    assert sha256_text("Hello world") == sha256_text("Hello world")
    assert sha256_text("Hello world") != sha256_text("Hello  world")  # raw differs
    assert sha256_text(normalize_embed_text("Hello  world")) == sha256_text("Hello world")


def test_plan_batches_respects_limit():
    texts = [f"t{i}" for i in range(33)]
    batches = plan_batches(texts, 32)
    assert [len(b) for b in batches] == [32, 1]
    assert plan_batches([], 32) == []


def test_chunking_assets_dir_reads_frozen_config_key():
    """The worker glue must read `counting.tokenizer_assets_dir` from the frozen config.

    Regression: `_chunking_assets_dir` read a nonexistent `counting.assets_dir`
    key, so the pipeline silently fell back to the whitespace proxy even when
    the pinned tokenizer assets are present (the frozen config declares
    "real counts when present, else proxy").
    """

    from apps.worker.tasks.embed import _chunking_assets_dir

    assets = _chunking_assets_dir()
    assert assets == "storage/p0-t05-tokenizer"

    if not (REPO_ROOT / assets).is_dir():
        # storage/ is local-only (gitignored); CI checkouts have no pinned
        # assets and the documented proxy fallback is the correct behavior.
        pytest.skip("pinned tokenizer assets not present in this checkout")

    from packages.chunking.tokenizer import get_counter

    counter = get_counter(assets)
    assert counter.kind == "real", "pinned tokenizer assets present but counter fell back to proxy"
    assert "bb53a52" in counter.method_version


# ---------------------------------------------------------------------------
# First ingestion: persistence, provenance, cache, dimension from response
# ---------------------------------------------------------------------------


def test_first_ingestion_persists_chunks_provenance_and_cache():
    repo = InMemoryChunkRepo()
    gateway = StubGateway(dim=5)
    items = make_items(3)

    summary = run_embedding(repo=repo, gateway=gateway, document_id=7, items=items)

    assert summary["chunks_total"] == 3
    assert summary["embedded"] == 3
    assert summary["cache_hits"] == 0
    assert summary["failed"] == 0
    assert len(gateway.calls) == 1
    assert gateway.calls[0] == [item.embed_text for item in items]

    rows = repo.list_chunks(document_id=7)
    assert len(rows) == 3
    for row, item in zip(rows, items):
        assert row.embed_status == "embedded"
        assert row.embed_error is None
        assert row.embed_model == EMBED_MODEL
        assert row.embed_sha256 == sha256_text(normalize_embed_text(item.embed_text))
        assert row.vector_dim == 5  # dimension came from the response, not config
        assert row.vector_ref
        assert row.chunk_id == item.chunk_id
        assert row.token_count == item.token_count
        assert row.page_start == item.page_start
        assert row.page_end == item.page_end

    # ordered many-to-many provenance: block_ids in chunk order
    for index, row in enumerate(rows):
        assert [block_id for block_id, _ in repo.provenance[row.id]] == [100 + index * 2, 101 + index * 2]
        assert [order for _, order in repo.provenance[row.id]] == [0, 1]

    # cache keyed by normalized hash AND model, vector stored with measured dim
    assert len(repo.cache) == 3
    for row in rows:
        cached = repo.cache[(row.embed_sha256, EMBED_MODEL)]
        assert cached.vector_dim == 5
        assert cached.vector == vector_for(EMBED_MODEL, row.embed_text, 5)


def test_identical_reingestion_makes_zero_gateway_calls_and_no_duplicates():
    repo = InMemoryChunkRepo()
    gateway = StubGateway(dim=5)
    items = make_items(3)

    run_embedding(repo=repo, gateway=gateway, document_id=7, items=items)
    first_sends = len(gateway.calls)
    rows_after_first = sorted(row.id for row in repo.list_chunks(document_id=7))

    gateway2 = StubGateway(dim=5)
    summary2 = run_embedding(repo=repo, gateway=gateway2, document_id=7, items=items)

    assert first_sends == 1
    assert summary2["cache_hits"] == 3
    assert summary2["embedded"] == 3
    assert len(gateway2.calls) == 0  # zero embedding API calls on reingestion
    assert sorted(row.id for row in repo.list_chunks(document_id=7)) == rows_after_first
    assert len(repo.cache) == 3
    assert all(row.embed_status == "embedded" for row in repo.list_chunks(document_id=7))


def test_real_gateway_counts_sends_on_first_and_zero_on_reingestion():
    repo = InMemoryChunkRepo()
    sender = EmbeddingSender(dim=5)
    ledger = CallLedger(clock=lambda: FIXED_NOW)
    gateway = HostedCallGateway(
        sender,
        controls=make_controls(),
        secrets=(),
        ledger=ledger,
        sleeper=lambda _s: None,
        rand=lambda: 0.5,
        monotonic_clock=lambda: 0.0,
        clock=lambda: FIXED_NOW,
    )
    items = make_items(40)  # 32 + 8: two measured-limit batches

    first = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert first["embedded"] == 40
    assert [len(call) for call in sender.calls] == [32, 8]

    second = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert second["cache_hits"] == 40
    assert len(sender.calls) == 2  # identical reingestion spends zero sends
    outcomes = [entry.outcome for entry in ledger.entries]
    assert outcomes == ["passed", "passed"]  # cache hits never even reach the sender


def test_vector_ref_is_deterministic_and_model_scoped():
    repo = InMemoryChunkRepo()
    run_embedding(repo=repo, gateway=StubGateway(), document_id=1, items=make_items(2))
    refs_a = {row.vector_ref for row in repo.list_chunks(document_id=1)}
    assert len(refs_a) == 2
    run_embedding(repo=repo, gateway=StubGateway(), document_id=1, items=make_items(2))
    refs_b = {row.vector_ref for row in repo.list_chunks(document_id=1)}
    assert refs_a == refs_b  # stable across reingestion


def test_identical_text_chunks_get_distinct_refs_and_share_one_cache_entry():
    # Regression: byte-identical chunk text within one document (table
    # continuation parts at a split boundary) used to share a single
    # content-level vector_ref, so the second Qdrant upsert silently
    # overwrote the first point. Per-chunk refs keep both retrievable while
    # embed dedup still spends one call for the identical text.
    repo = InMemoryChunkRepo()
    gateway = StubGateway()
    items = [
        EmbedChunkInput(
            chunk_id=chunk_id,
            text="identical boundary text",
            embed_text="identical boundary text",
            token_count=3,
            block_ids=[100],
            page_start=1,
            page_end=1,
        )
        for chunk_id in ("table-part-05-0", "table-part-05-1")
    ]
    summary = run_embedding(repo=repo, gateway=gateway, document_id=9, items=items)
    assert summary["embedded"] == 2
    assert summary["failed"] == 0
    assert len(gateway.calls) == 1
    rows = {row.chunk_id: row for row in repo.list_chunks(document_id=9)}
    assert rows["table-part-05-0"].vector_ref != rows["table-part-05-1"].vector_ref
    assert len(repo.cache) == 1  # one cache entry per (text, model)

    # Reingestion: both chunks are cache hits, refs stay stable.
    gateway2 = StubGateway()
    summary2 = run_embedding(repo=repo, gateway=gateway2, document_id=9, items=items)
    assert summary2["cache_hits"] == 2
    assert len(gateway2.calls) == 0
    rows2 = {row.chunk_id: row for row in repo.list_chunks(document_id=9)}
    assert rows2["table-part-05-0"].vector_ref == rows["table-part-05-0"].vector_ref
    assert rows2["table-part-05-1"].vector_ref == rows["table-part-05-1"].vector_ref


# ---------------------------------------------------------------------------
# Batching, oversize, empty text
# ---------------------------------------------------------------------------


def test_batches_split_at_gateway_limit():
    repo = InMemoryChunkRepo()
    gateway = StubGateway()
    summary = run_embedding(repo=repo, gateway=gateway, document_id=1, items=make_items(33))
    assert [len(call) for call in gateway.calls] == [32, 1]
    assert summary["embedded"] == 33


def test_oversized_input_is_rejected_before_any_send():
    repo = InMemoryChunkRepo()
    sender = EmbeddingSender()
    gateway = HostedCallGateway(
        sender, controls=make_controls(), secrets=(), ledger=CallLedger(clock=lambda: FIXED_NOW),
        sleeper=lambda _s: None, rand=lambda: 0.5, monotonic_clock=lambda: 0.0, clock=lambda: FIXED_NOW,
    )
    items = make_items(1)
    items[0] = EmbedChunkInput(
        chunk_id=items[0].chunk_id, text="x", embed_text="x" * 60001, token_count=1,
        block_ids=[1], page_start=1, page_end=1,
    )
    summary = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert sender.calls == []  # rejected before send (D-P0-04 char cap)
    assert summary["failed"] == 1
    row = repo.list_chunks(document_id=1)[0]
    assert row.embed_status == "failed"
    assert "safe max" in row.embed_error


def test_empty_embed_text_never_reaches_gateway():
    repo = InMemoryChunkRepo()
    gateway = StubGateway()
    items = make_items(2)
    items[0] = EmbedChunkInput(
        chunk_id="empty-1", text="", embed_text="", token_count=0, block_ids=[1], page_start=1, page_end=1,
    )
    items[1] = EmbedChunkInput(
        chunk_id="blank-1", text="t", embed_text="   \n\t ", token_count=1, block_ids=[2], page_start=1, page_end=1,
    )
    summary = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert gateway.calls == []
    assert summary["failed"] == 2
    rows = {row.chunk_id: row for row in repo.list_chunks(document_id=1)}
    assert rows["empty-1"].embed_status == "failed"
    assert "empty embed_text" in rows["empty-1"].embed_error
    assert "empty embed_text" in rows["blank-1"].embed_error
    assert repo.cache == {}


# ---------------------------------------------------------------------------
# Dimension consistency + model identity (never another model's vector)
# ---------------------------------------------------------------------------


def test_dimension_mismatch_aborts_and_caches_nothing_wrong():
    repo = InMemoryChunkRepo()
    gateway = StubGateway(dim_schedule=[5, 7])  # first batch 5-wide, second 7-wide
    items = make_items(33)  # two batches

    with pytest.raises(DimensionMismatchError):
        run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)

    # only the consistent first batch is cached; nothing 7-wide exists
    assert len(repo.cache) == 32
    assert {row.vector_dim for row in repo.cache.values()} == {5}
    rows = repo.list_chunks(document_id=1)
    assert all(row.embed_status != "embedded" or row.vector_dim == 5 for row in rows)


def test_response_model_mismatch_is_never_cached():
    repo = InMemoryChunkRepo()
    gateway = StubGateway(resp_model="some/other-embed-model")
    summary = run_embedding(repo=repo, gateway=gateway, document_id=1, items=make_items(2))
    assert summary["embedded"] == 0
    assert summary["failed"] == 2
    assert repo.cache == {}
    for row in repo.list_chunks(document_id=1):
        assert row.embed_status == "failed"
        assert "model" in row.embed_error


def test_model_change_creates_separate_cache_rows_and_never_mixes_vectors():
    repo = InMemoryChunkRepo()
    items = make_items(2)
    run_embedding(repo=repo, gateway=StubGateway(model="model-a", dim=4), document_id=1, items=items, model="model-a")
    rows_a = {row.chunk_id: row for row in repo.list_chunks(document_id=1)}
    vec_a = {cid: repo.cache[(row.embed_sha256, "model-a")].vector for cid, row in rows_a.items()}

    gateway_b = StubGateway(model="model-b", dim=4)
    summary_b = run_embedding(repo=repo, gateway=gateway_b, document_id=1, items=items, model="model-b")

    assert summary_b["cache_hits"] == 0  # model B misses model A's entries
    assert len(gateway_b.calls) == 1
    assert len(repo.cache) == 4  # two rows per text, one per model
    for cid, vec in vec_a.items():
        assert repo.cache[(sha256_text(normalize_embed_text(
            next(i.embed_text for i in items if i.chunk_id == cid))), "model-a")].vector == vec
    rows_b = {row.chunk_id: row for row in repo.list_chunks(document_id=1)}
    for cid, row in rows_b.items():
        assert row.embed_model == "model-b"
        assert repo.cache[(row.embed_sha256, "model-b")].vector == vector_for(
            "model-b", next(i.embed_text for i in items if i.chunk_id == cid), 4
        )


def test_cache_collision_refuses_overwrite_and_fails_the_chunk():
    items = make_items(1)
    item = items[0]
    digest = sha256_text(normalize_embed_text(item.embed_text))
    # Another writer cached a different vector for this key after our lookup:
    # the read misses (stale view) but the put must collide and refuse.
    repo = InMemoryChunkRepo(hide_from_get=frozenset({digest}))
    repo.put_cached_vector(
        text_sha256=digest, model=EMBED_MODEL, vector_dim=2, vector_ref="stale-ref", vector=[1.0, 2.0],
    )

    summary = run_embedding(repo=repo, gateway=StubGateway(dim=2), document_id=1, items=items)

    assert summary["failed"] == 1
    row = repo.list_chunks(document_id=1)[0]
    assert row.embed_status == "failed"
    assert "collision" in row.embed_error
    stored = repo.cache[(digest, EMBED_MODEL)]
    assert stored.vector == [1.0, 2.0]  # never overwritten
    assert stored.vector_ref == "stale-ref"


# ---------------------------------------------------------------------------
# Partial failure + resumability
# ---------------------------------------------------------------------------


def test_partial_gateway_failure_is_isolated_and_resumable():
    repo = InMemoryChunkRepo()
    items = make_items(33)
    bad_text = items[32].embed_text  # alone in the second batch
    gateway = StubGateway(fail_texts=frozenset({bad_text}))

    first = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert first["embedded"] == 32
    assert first["failed"] == 1

    healthy = StubGateway()
    second = run_embedding(repo=repo, gateway=healthy, document_id=1, items=items)
    assert second["cache_hits"] == 32  # cached chunks spend nothing
    assert second["embedded"] == 33
    assert healthy.calls == [[bad_text]]  # only the failed chunk is re-embedded
    rows = repo.list_chunks(document_id=1)
    assert len(rows) == 33  # no duplicates
    assert all(row.embed_status == "embedded" for row in rows)


def test_vector_store_write_failure_marks_chunk_failed_without_losing_cache():
    items = make_items(2)
    bad_sha = sha256_text(normalize_embed_text(items[0].embed_text))
    repo = InMemoryChunkRepo(fail_put_shas=frozenset({bad_sha}))
    summary = run_embedding(repo=repo, gateway=StubGateway(), document_id=1, items=items)
    assert summary["embedded"] == 1
    assert summary["failed"] == 1
    rows = {row.chunk_id: row for row in repo.list_chunks(document_id=1)}
    failed = rows[items[0].chunk_id]
    assert failed.embed_status == "failed"
    assert "vector store transaction failed" in failed.embed_error
    assert len(repo.cache) == 1  # the healthy chunk is cached and stays


def test_document_status_transitions_are_recorded():
    repo = InMemoryChunkRepo()
    run_embedding(repo=repo, gateway=StubGateway(), document_id=1, items=make_items(2))
    assert repo.statuses[0] == ("embedding", None)

    repo2 = InMemoryChunkRepo()
    run_embedding(
        repo=repo2,
        gateway=StubGateway(fail_texts=frozenset({make_items(2)[0].embed_text})),
        document_id=1,
        items=make_items(2),
    )
    assert repo2.statuses[-1][0] == "failed"


# ---------------------------------------------------------------------------
# Worker chain: persisted blocks -> deterministic chunking -> embedding
# ---------------------------------------------------------------------------


def test_document_block_chain_chunks_and_embeds_end_to_end():
    from apps.worker.tasks.embed import chunk_inputs_for_document

    repo = InMemoryChunkRepo()
    repo.block_rows = [
        (1, 10, 1, 0, "Section-header", "Intro", None, {}, {}, {}),
        (2, 10, 1, 1, "Text", "word " * 300, None, {}, {}, {}),
        (3, 10, 1, 2, "Text", "word " * 300, None, {}, {}, {}),
        (4, 10, 2, 0, "Text", "word " * 500, None, {}, {}, {}),
    ]
    items = chunk_inputs_for_document(repo=repo, document_id=1)
    assert items, "expected at least one text chunk"
    for item in items:
        assert item.embed_text
        assert item.token_count > 0
        assert item.page_start >= 1
        assert item.page_end >= item.page_start
        assert item.block_ids
        assert item.chunk_type == "text"
    # the heading block itself is never chunked, but its section path reaches
    # the embed input of the chunk it introduces (P2-T03/D-F05)
    assert any(item.section_path == "Intro" for item in items)

    gateway = StubGateway()
    summary = run_embedding(repo=repo, gateway=gateway, document_id=1, items=items)
    assert summary["embedded"] == len(items)
    assert summary["failed"] == 0

    gateway2 = StubGateway()
    second = run_embedding(repo=repo, gateway=gateway2, document_id=1, items=items)
    assert second["cache_hits"] == len(items)
    assert gateway2.calls == []  # identical reingestion: zero embedding calls


# ---------------------------------------------------------------------------
# Migration 0004 DDL contract (offline)
# ---------------------------------------------------------------------------


def _sql(path: Path) -> str:
    assert path.is_file(), f"missing migration {path.name}"
    return path.read_text(encoding="utf-8")


def test_migration_0004_has_prd_columns_and_constraints():
    sql = _sql(MIGRATION_0004)
    chunks = re.search(r"CREATE TABLE chunks \((.*?)\n\);", sql, re.DOTALL).group(1)
    for column in (
        "document_id", "chunk_type", "text", "embed_text", "token_count",
        "section_path", "page_start", "page_end", "continues_from", "tsv",
    ):
        assert re.search(rf"^\s*{column}\s+", chunks, re.MULTILINE), f"chunks.{column} missing"
    assert "REFERENCES documents (id) ON DELETE CASCADE" in chunks
    assert "UNIQUE (document_id, chunk_id)" in chunks
    assert re.search(r"CREATE INDEX \w+ ON chunks \(document_id\)", sql)
    assert re.search(r"CREATE INDEX \w+ ON chunks \(embed_sha256\)", sql)

    links = re.search(r"CREATE TABLE chunk_blocks \((.*?)\n\);", sql, re.DOTALL).group(1)
    for column in ("chunk_id", "block_id", "order_idx"):
        assert re.search(rf"^\s*{column}\s+", links, re.MULTILINE), f"chunk_blocks.{column} missing"
    assert "REFERENCES chunks (id) ON DELETE CASCADE" in links
    assert "REFERENCES blocks (id) ON DELETE CASCADE" in links
    assert re.search(r"CREATE INDEX \w+ ON chunk_blocks \(block_id\)", sql)

    cache = re.search(r"CREATE TABLE embed_cache \((.*?)\n\);", sql, re.DOTALL).group(1)
    for column in ("text_sha256", "model", "vector_dim", "vector_ref"):
        assert re.search(rf"^\s*{column}\s+", cache, re.MULTILINE), f"embed_cache.{column} missing"
    assert "PRIMARY KEY (text_sha256, model)" in cache
    assert "vector_dim" in cache and "CHECK" in cache


def test_migration_0004_down_drops_new_tables_in_reverse_order():
    sql = _sql(MIGRATION_0004_DOWN)
    drops = re.findall(r"DROP TABLE IF EXISTS (\w+);", sql)
    assert drops == ["chunk_blocks", "chunks", "embed_cache"]


# ---------------------------------------------------------------------------
# PostgreSQL-backed integration (only with CITTERAG_PG_DSN)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_psycopg_chunk_repository_roundtrip_on_postgres():
    import psycopg

    from apps.api.db import migrate
    from apps.api.repositories.chunks import PsycopgChunkRepository

    migrate.up(PG_DSN)
    repo = PsycopgChunkRepository(PG_DSN)
    try:
        with psycopg.connect(PG_DSN) as conn:
            row = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES ('t06@x.y', 'x') RETURNING id"
            ).fetchone()
            user_id = row[0]
            collection_id = conn.execute(
                "INSERT INTO collections (user_id, name) VALUES (%s, 'c') RETURNING id", (user_id,)
            ).fetchone()[0]
            document_id = conn.execute(
                "INSERT INTO documents (collection_id, filename, sha256) "
                "VALUES (%s, 'f.pdf', %s) RETURNING id",
                (collection_id, "ab" * 32),
            ).fetchone()[0]
            # make_items references blocks 100-103 and chunk_blocks has an FK to
            # blocks, so seed the referenced rows (explicit ids need OVERRIDING
            # SYSTEM VALUE because blocks.id is GENERATED ALWAYS AS IDENTITY).
            page_id = conn.execute(
                "INSERT INTO pages (document_id, page_no, parse_status) "
                "VALUES (%s, 1, 'done') RETURNING id",
                (document_id,),
            ).fetchone()[0]
            for block_id in range(100, 104):
                conn.execute(
                    "INSERT INTO blocks (id, page_id, order_idx, class, bbox_norm, bbox_px, "
                    "bbox_pdf, text, html) "
                    "OVERRIDING SYSTEM VALUE VALUES (%s, %s, %s, 'Text', %s, %s, %s, %s, NULL)",
                    (
                        block_id, page_id, block_id - 100,
                        "[]", "[]", "[]", f"seeded block {block_id}",
                    ),
                )
            conn.commit()

        items = make_items(2)
        stored = repo.upsert_chunks(document_id=document_id, items=items)
        assert len(stored) == 2
        # idempotent upsert: same (document_id, chunk_id) updates in place
        again = repo.upsert_chunks(document_id=document_id, items=items)
        assert [r.id for r in again] == [r.id for r in stored]
        assert len(repo.list_chunks(document_id=document_id)) == 2

        digest = sha256_text(normalize_embed_text(items[0].embed_text))
        repo.put_cached_vector(
            text_sha256=digest, model=EMBED_MODEL, vector_dim=3,
            vector_ref="ref-1", vector=[0.1, 0.2, 0.3],
        )
        cached = repo.get_cached_vector(text_sha256=digest, model=EMBED_MODEL)
        assert cached is not None and cached.vector_dim == 3
        assert repo.get_cached_vector(text_sha256=digest, model="other/model") is None
        # identical re-put is a no-op
        repo.put_cached_vector(
            text_sha256=digest, model=EMBED_MODEL, vector_dim=3,
            vector_ref="ref-1", vector=[0.1, 0.2, 0.3],
        )
        with pytest.raises(EmbedCacheCollisionError):
            repo.put_cached_vector(
                text_sha256=digest, model=EMBED_MODEL, vector_dim=3,
                vector_ref="ref-2", vector=[0.9, 0.9, 0.9],
            )
    finally:
        migrate.down(PG_DSN, all=True)