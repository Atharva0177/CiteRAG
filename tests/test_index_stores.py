"""P2-T07 index-store contract tests: Qdrant vector store + PostgreSQL lexical search.

Routine tests are fully offline: the Qdrant store is exercised over
httpx.MockTransport against an in-memory fake that speaks the Qdrant REST
contract (conftest blocks sockets, so no live server is ever contacted), and
the lexical repository's SQL shape is checked with a recording connection.
PostgreSQL-backed tests run only when CITTERAG_PG_DSN is set.

Decisions under test: D-P0-03 (Qdrant, frozen 4096-dim), D-F02 (storage
stack), FR-IDX-2 (required Qdrant payload), FR-IDX-3 (tsvector with the
`simple` configuration so Hindi/Marathi tokens survive).
"""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

import httpx
import pytest

from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION
from apps.api.repositories.lexical import LexicalHit, PsycopgLexicalRepository
from apps.api.repositories.vector_store import (
    PAYLOAD_FIELDS,
    ExpectedVector,
    IndexAuditReport,
    QdrantStore,
    SearchHit,
    StoredVectorPoint,
    VectorDimensionMismatchError,
    VectorPayload,
    VectorPoint,
    VectorStoreError,
    reconcile_document,
)

PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")
MIGRATIONS = Path(__file__).resolve().parent.parent / "apps" / "api" / "migrations"
MIGRATION_0005 = MIGRATIONS / "0005_lexical_tsv.sql"
MIGRATION_0005_DOWN = MIGRATIONS / "0005_lexical_tsv_down.sql"
CORPUS = Path("tests/fixtures/nim/embed_rerank/corpus.jsonl")
QUERIES = Path("tests/fixtures/nim/embed_rerank/queries.jsonl")


def _payload(**overrides) -> VectorPayload:
    fields = dict(
        chunk_id="c1",
        doc_id=7,
        collection_id=3,
        page_start=1,
        page_end=2,
        section_path="Intro",
        chunk_type="text",
        lang="en",
    )
    fields.update(overrides)
    return VectorPayload(**fields)


def _point(vector_ref: str = "ref-1", dim: int = 3, vector=None, **payload_overrides) -> VectorPoint:
    if vector is None:
        vector = [0.0] * dim
        vector[0] = 1.0
    return VectorPoint(id=vector_ref, vector=list(vector), payload=_payload(**payload_overrides))


def _store(dim: int = 3, fake: FakeQdrant | None = None, base_url: str = "http://qdrant.test") -> QdrantStore:
    fake = fake if fake is not None else FakeQdrant()
    return QdrantStore(base_url, dimension=dim, transport=fake.transport()), fake


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class FakeQdrant:
    """In-memory Qdrant REST fake behind httpx.MockTransport."""

    def __init__(self) -> None:
        self.collections: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    # -- helpers ------------------------------------------------------------
    def _collection(self, name: str) -> dict:
        try:
            return self.collections[name]
        except KeyError:
            return pytest.fail(f"unknown collection {name!r}")

    @staticmethod
    def _matches(payload: dict, filt: dict | None) -> bool:
        if not filt:
            return True
        for condition in filt.get("must", []):
            if payload.get(condition["key"]) != condition["match"]["value"]:
                return False
        return True

    def _point_json(self, point_id: str, record: dict, *, with_vector: bool) -> dict:
        out = {"id": point_id, "payload": record["payload"]}
        if with_vector:
            out["vector"] = record["vector"]
        return out

    # -- routing ------------------------------------------------------------
    def _handle(self, request: httpx.Request) -> httpx.Response:
        method = request.method
        path = request.url.path
        self.calls.append((method, path))
        body = json.loads(request.content) if request.content else {}

        if method == "GET" and re.fullmatch(r"/collections/[^/]+", path):
            name = path.rsplit("/", 1)[1]
            if name not in self.collections:
                return httpx.Response(404, json={"status": {"error": f"Not found: {name}"}})
            return httpx.Response(200, json={"result": {"config": self.collections[name]["config"]}})

        if method == "PUT" and re.fullmatch(r"/collections/[^/]+", path):
            name = path.rsplit("/", 1)[1]
            if name in self.collections:
                return httpx.Response(409, json={"status": {"error": "already exists"}})
            self.collections[name] = {"config": body, "indexes": [], "points": {}}
            return httpx.Response(200, json={"result": True, "time": 0.0})

        if method == "PUT" and re.fullmatch(r"/collections/[^/]+/index", path):
            name = path.split("/")[2]
            self.collections[name]["indexes"].append(body["field_name"])
            return httpx.Response(200, json={"result": True, "time": 0.0})

        if method == "PUT" and re.fullmatch(r"/collections/[^/]+/points", path):
            name = path.split("/")[2]
            collection = self.collections[name]
            for point in body["points"]:
                collection["points"][str(point["id"])] = {
                    "vector": list(point["vector"]),
                    "payload": dict(point["payload"]),
                }
            return httpx.Response(200, json={"result": {"operation_id": 1, "status": "completed"}})

        if method == "POST" and re.fullmatch(r"/collections/[^/]+/points/search", path):
            name = path.split("/")[2]
            collection = self.collections[name]
            scored = []
            for point_id, record in collection["points"].items():
                if not self._matches(record["payload"], body.get("filter")):
                    continue
                scored.append(
                    {
                        "id": point_id,
                        "score": _cosine(record["vector"], body["vector"]),
                        "payload": record["payload"],
                    }
                )
            scored.sort(key=lambda item: -item["score"])
            return httpx.Response(
                200, json={"result": scored[: int(body.get("limit", 10))], "status": "completed"}
            )

        if method == "POST" and re.fullmatch(r"/collections/[^/]+/points/delete", path):
            name = path.split("/")[2]
            collection = self.collections[name]
            doomed = [
                point_id
                for point_id, record in collection["points"].items()
                if self._matches(record["payload"], body.get("filter"))
            ]
            for point_id in doomed:
                del collection["points"][point_id]
            return httpx.Response(200, json={"result": {"operation_id": 2, "status": "completed"}})

        if method == "POST" and re.fullmatch(r"/collections/[^/]+/points/scroll", path):
            name = path.split("/")[2]
            collection = self.collections[name]
            matching = sorted(
                point_id
                for point_id, record in collection["points"].items()
                if self._matches(record["payload"], body.get("filter"))
            )
            offset = int(body.get("page_token") or 0)
            limit = int(body.get("limit", 32))
            window = matching[offset : offset + limit]
            result = {
                "points": [
                    self._point_json(point_id, collection["points"][point_id], with_vector=True)
                    for point_id in window
                ]
            }
            if offset + limit < len(matching):
                result["page_token"] = str(offset + limit)
            return httpx.Response(200, json={"result": result, "status": "completed"})

        return pytest.fail(f"unexpected request: {method} {path}")


class RecordingConn:
    """Records SQL for the offline lexical-repository shape test."""

    def __init__(self, rows) -> None:
        self.rows = list(rows)
        self.statements: list[str] = []
        self.params: list[tuple] = []

    def execute(self, sql, params=()):
        self.statements.append(sql)
        self.params.append(tuple(params))
        return self

    def fetchall(self):
        return self.rows


# ---------------------------------------------------------------------------
# QdrantStore — collection lifecycle, frozen dimension, filter indexes
# ---------------------------------------------------------------------------


def test_ensure_collection_creates_frozen_dimension_and_filter_indexes():
    fake = FakeQdrant()
    # no explicit dimension: the store must default to the frozen D-P0-03 value
    store = QdrantStore("http://qdrant.test", transport=fake.transport())
    store.ensure_collection("citterag_chunks")
    config = fake.collections["citterag_chunks"]["config"]
    # D-P0-03: the store default must be the measured, frozen dimension.
    assert config["vectors"]["size"] == NATIVE_EMBED_DIMENSION == 4096
    assert config["vectors"]["distance"] == "Cosine"
    # FR-IDX-2 scoping fields must be indexed for filter validation.
    assert fake.collections["citterag_chunks"]["indexes"] == ["collection_id", "doc_id", "chunk_id"]
    assert ("PUT", "/collections/citterag_chunks") in fake.calls


def test_ensure_collection_is_idempotent_and_rejects_foreign_dimension():
    store, fake = _store(dim=3)
    store.ensure_collection("col")
    puts_before = sum(1 for method, path in fake.calls if method == "PUT" and path == "/collections/col")
    store.ensure_collection("col")  # second call: no recreate
    puts_after = sum(1 for method, path in fake.calls if method == "PUT" and path == "/collections/col")
    assert puts_before == puts_after == 1

    other, _ = _store(dim=3, fake=fake)
    fake.collections["foreign"] = {
        "config": {"vectors": {"size": 768, "distance": "Cosine"}},
        "indexes": [],
        "points": {},
    }
    with pytest.raises(VectorStoreError, match="768"):
        other.ensure_collection("foreign")


def test_ensure_collection_accepts_matching_existing_dimension():
    store, fake = _store(dim=3)
    store.ensure_collection("col")
    store.ensure_collection("col")  # must not raise on the second pass
    assert len(fake.collections["col"]["indexes"]) == 3


# ---------------------------------------------------------------------------
# QdrantStore — upsert payload contract, dimension guard, idempotency
# ---------------------------------------------------------------------------


def test_upsert_sends_required_payload_fields_and_vector_ref_point_ids():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert(
        "col",
        [
            _point(vector_ref="ref-a", vector=[1.0, 0.0, 0.0]),
            _point(vector_ref="ref-b", vector=[0.0, 1.0, 0.0], chunk_id="c2", lang="hi"),
        ],
    )
    stored = fake.collections["col"]["points"]
    assert set(stored) == {"ref-a", "ref-b"}
    assert stored["ref-b"]["payload"] == {
        "chunk_id": "c2",
        "doc_id": 7,
        "collection_id": 3,
        "page_start": 1,
        "page_end": 2,
        "section_path": "Intro",
        "chunk_type": "text",
        "lang": "hi",
    }
    assert set(stored["ref-a"]["payload"]) == set(PAYLOAD_FIELDS)


def test_upsert_rejects_wrong_dimension_before_any_http_call():
    store, fake = _store(dim=3)
    store.ensure_collection("col")
    calls_before = len(fake.calls)
    with pytest.raises(VectorDimensionMismatchError, match="4"):
        store.upsert("col", [_point(vector_ref="ref-x", vector=[0.1, 0.2, 0.3, 0.4])])
    assert len(fake.calls) == calls_before  # nothing sent


def test_upsert_rejects_invalid_payloads_before_any_http_call():
    store, fake = _store()
    store.ensure_collection("col")
    calls_before = len(fake.calls)
    bad_payloads = [
        dict(chunk_id=""),                       # empty natural key
        dict(doc_id=0),                          # non-positive document id
        dict(collection_id=None),                # missing ownership scope
        dict(page_start=5, page_end=2),          # inverted page range
        dict(chunk_type="figure"),               # not a D-F09 chunk type
        dict(lang=""),                           # missing language
    ]
    for overrides in bad_payloads:
        with pytest.raises(ValueError):
            store.upsert("col", [_point(**overrides)])
    assert len(fake.calls) == calls_before


def test_upsert_is_idempotent_by_vector_ref():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert("col", [_point(vector_ref="ref-1", vector=[1.0, 0.0, 0.0])])
    store.upsert("col", [_point(vector_ref="ref-1", vector=[1.0, 0.0, 0.0])])
    assert list(fake.collections["col"]["points"]) == ["ref-1"]


def test_upsert_rejects_duplicate_point_ids_in_one_batch():
    store, _ = _store()
    store.ensure_collection("col")
    with pytest.raises(ValueError, match="ref-1"):
        store.upsert("col", [_point(vector_ref="ref-1"), _point(vector_ref="ref-1", chunk_id="c2")])


# ---------------------------------------------------------------------------
# QdrantStore — scoped search, delete, scroll (ownership discipline)
# ---------------------------------------------------------------------------


def test_search_filters_on_collection_and_document_scope():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert(
        "col",
        [
            _point(vector_ref="r1", vector=[1.0, 0.0, 0.0], chunk_id="a"),
            _point(vector_ref="r2", vector=[0.0, 1.0, 0.0], chunk_id="b", doc_id=8),
            _point(vector_ref="r3", vector=[0.0, 0.0, 1.0], chunk_id="c", collection_id=4),
        ],
    )
    hits = store.search("col", vector=[1.0, 0.0, 0.0], collection_id=3, doc_id=7)
    assert [hit.payload.chunk_id for hit in hits] == ["a"]
    assert isinstance(hits[0], SearchHit) and hits[0].score == pytest.approx(1.0)

    # a different document sees only its own chunks
    other = store.search("col", vector=[0.0, 1.0, 0.0], collection_id=3, doc_id=8)
    assert [hit.payload.chunk_id for hit in other] == ["b"]
    # another collection's scope sees nothing; the collection-4 owner sees only its own
    assert store.search("col", vector=[1.0, 0.0, 0.0], collection_id=5, doc_id=7) == []
    own = store.search("col", vector=[0.0, 0.0, 1.0], collection_id=4, doc_id=7)
    assert [hit.payload.chunk_id for hit in own] == ["c"]


def test_search_records_scoped_filter_on_the_wire():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert("col", [_point(vector_ref="r1", vector=[1.0, 0.0, 0.0])])
    filters = []
    original = fake._matches

    def spy(payload, filt):
        filters.append(filt)
        return original(payload, filt)

    fake._matches = spy  # type: ignore[method-assign]
    store.search("col", vector=[1.0, 0.0, 0.0], collection_id=3, doc_id=7)
    assert {"must": [
        {"key": "collection_id", "match": {"value": 3}},
        {"key": "doc_id", "match": {"value": 7}},
    ]} in filters


def test_search_validates_query_dimension():
    store, fake = _store(dim=3)
    store.ensure_collection("col")
    with pytest.raises(VectorDimensionMismatchError):
        store.search("col", vector=[1.0, 2.0], collection_id=3, doc_id=7)
    assert not any(path.endswith("/search") for _, path in fake.calls)


def test_search_requires_both_scope_keys():
    store, fake = _store()
    store.ensure_collection("col")
    with pytest.raises(TypeError):
        store.search("col", vector=[1.0, 0.0, 0.0], doc_id=7)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        store.search("col", vector=[1.0, 0.0, 0.0], collection_id=3)  # type: ignore[call-arg]


def test_delete_document_removes_only_scoped_points():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert(
        "col",
        [
            _point(vector_ref="r1", vector=[1.0, 0.0, 0.0], chunk_id="keep"),
            _point(vector_ref="r2", vector=[0.0, 1.0, 0.0], chunk_id="drop", doc_id=8),
        ],
    )
    store.delete_document("col", collection_id=3, doc_id=8)
    assert set(fake.collections["col"]["points"]) == {"r1"}


def test_scroll_points_returns_paginated_scoped_points():
    store, fake = _store()
    store.ensure_collection("col")
    points = [
        _point(vector_ref=f"r{i}", vector=[float(i == 0), float(i == 1), 0.0], chunk_id=f"c{i}")
        for i in range(5)
    ]
    store.upsert("col", points)
    store.upsert("col", [_point(vector_ref="x1", vector=[0.0, 0.0, 1.0], chunk_id="other", doc_id=99)])
    scrolled = store.scroll_points("col", collection_id=3, doc_id=7)
    assert [item.id for item in scrolled] == ["r0", "r1", "r2", "r3", "r4"]
    assert all(isinstance(item, StoredVectorPoint) for item in scrolled)
    assert scrolled[0].payload.chunk_id == "c0"
    assert scrolled[0].vector == [1.0, 0.0, 0.0]


# ---------------------------------------------------------------------------
# Reconciliation audit — orphaned vectors, missing vectors, mismatches
# ---------------------------------------------------------------------------


def test_reconcile_detects_missing_orphaned_and_mismatched_points():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert(
        "col",
        [
            _point(vector_ref="ref-1", vector=[1.0, 0.0, 0.0], chunk_id="c1"),   # matches expectation
            _point(vector_ref="ref-2", vector=[0.0, 1.0, 0.0], chunk_id="wrong"),  # payload mismatch
            _point(vector_ref="ref-9", vector=[0.0, 0.0, 1.0], chunk_id="ghost"),  # orphan (no PG row)
        ],
    )
    expected = [
        ExpectedVector(chunk_id="c1", vector_ref="ref-1", vector_dim=3),
        ExpectedVector(chunk_id="c2", vector_ref="ref-2", vector_dim=3),  # present but wrong chunk_id
        ExpectedVector(chunk_id="c3", vector_ref="ref-3", vector_dim=3),  # absent from store
    ]
    report = reconcile_document(
        store, collection="col", collection_id=3, doc_id=7, expected=expected
    )
    assert isinstance(report, IndexAuditReport)
    assert report.missing == ["c3"]
    assert report.orphaned == ["ref-9"]
    assert report.mismatched == ["c2"]


def test_reconcile_flags_dimension_mismatch():
    store, fake = _store(dim=3)
    store.ensure_collection("col")
    store.upsert("col", [_point(vector_ref="ref-1", vector=[1.0, 0.0, 0.0], chunk_id="c1")])
    report = reconcile_document(
        store,
        collection="col",
        collection_id=3,
        doc_id=7,
        expected=[ExpectedVector(chunk_id="c1", vector_ref="ref-1", vector_dim=4)],
    )
    assert report.mismatched == ["c1"]
    assert report.missing == [] and report.orphaned == []


def test_reconcile_clean_state_is_empty_report():
    store, fake = _store()
    store.ensure_collection("col")
    store.upsert("col", [_point(vector_ref="ref-1", vector=[1.0, 0.0, 0.0], chunk_id="c1")])
    report = reconcile_document(
        store,
        collection="col",
        collection_id=3,
        doc_id=7,
        expected=[ExpectedVector(chunk_id="c1", vector_ref="ref-1", vector_dim=3)],
    )
    assert report == IndexAuditReport(missing=[], orphaned=[], mismatched=[])


# ---------------------------------------------------------------------------
# Lexical repository — SQL contract (offline shape test)
# ---------------------------------------------------------------------------


def test_lexical_sql_uses_simple_config_and_document_scope():
    conn = RecordingConn(rows=[("c1", 7, 0.5), ("c2", 7, 0.25)])
    repo = PsycopgLexicalRepository("postgresql://unused", connect=lambda: conn)
    hits = repo.search(document_id=7, query="library quiet room", limit=5)
    assert hits == [LexicalHit(chunk_id="c1", document_id=7, rank=0.5),
                   LexicalHit(chunk_id="c2", document_id=7, rank=0.25)]
    sql = conn.statements[0]
    # FR-IDX-3: the `simple` configuration must be used, not an English stemmer.
    assert "plainto_tsquery('simple'" in sql
    assert "tsv @@" in sql
    assert "document_id = %s" in sql
    assert "ts_rank" in sql
    assert "LIMIT %s" in sql
    assert conn.params[0][-2:] == (7, 5)


def test_lexical_empty_query_never_touches_the_database():
    conn = RecordingConn(rows=[])
    repo = PsycopgLexicalRepository("postgresql://unused", connect=lambda: conn)
    assert repo.search(document_id=7, query="   ") == []
    assert conn.statements == []


# ---------------------------------------------------------------------------
# Migration 0005 DDL contract (offline)
# ---------------------------------------------------------------------------


def test_migration_0005_adds_gin_tsv_index_and_simple_trigger():
    sql = MIGRATION_0005.read_text(encoding="utf-8")
    assert re.search(r"CREATE INDEX chunks_tsv_idx ON chunks USING GIN \(tsv\)", sql)
    assert "BEFORE INSERT OR UPDATE OF text ON chunks" in sql
    assert "to_tsvector('simple'" in sql
    # backfill existing rows (the column exists since 0004 but was never populated)
    assert re.search(r"UPDATE chunks SET tsv = to_tsvector\('simple'", sql)


def test_migration_0005_down_drops_trigger_function_and_index():
    sql = MIGRATION_0005_DOWN.read_text(encoding="utf-8")
    assert re.search(r"DROP TRIGGER IF EXISTS \w+ ON chunks", sql)
    assert re.search(r"DROP FUNCTION IF EXISTS chunks_tsv_set\(\)", sql)
    assert re.search(r"DROP INDEX IF EXISTS chunks_tsv_idx", sql)


# ---------------------------------------------------------------------------
# PostgreSQL-backed integration (only with CITTERAG_PG_DSN)
# ---------------------------------------------------------------------------


def _bootstrap_document(
    conn, email: str, collection: str, filename: str, sha: str, block_count: int = 1
) -> tuple[int, int, list[int]]:
    user_id = conn.execute(
        "INSERT INTO users (email, password_hash) VALUES (%s, 'x') RETURNING id", (email,)
    ).fetchone()[0]
    collection_id = conn.execute(
        "INSERT INTO collections (user_id, name) VALUES (%s, %s) RETURNING id", (user_id, collection)
    ).fetchone()[0]
    document_id = conn.execute(
        "INSERT INTO documents (collection_id, filename, sha256) VALUES (%s, %s, %s) RETURNING id",
        (collection_id, filename, sha),
    ).fetchone()[0]
    page_id = conn.execute(
        "INSERT INTO pages (document_id, page_no, parse_status) VALUES (%s, 1, 'done') RETURNING id",
        (document_id,),
    ).fetchone()[0]
    block_ids = [
        conn.execute(
            "INSERT INTO blocks (page_id, order_idx, class, bbox_norm, bbox_px, bbox_pdf, text) "
            "VALUES (%s, %s, 'Text', '{}', '{}', '{}', %s) RETURNING id",
            (page_id, order, f"block {order}"),
        ).fetchone()[0]
        for order in range(block_count)
    ]
    conn.commit()
    return collection_id, document_id, block_ids


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_tsv_trigger_populates_and_follows_retries_on_postgres():
    import psycopg

    from apps.api.db import migrate
    from apps.api.repositories.chunks import EmbedChunkInput, PsycopgChunkRepository

    migrate.up(PG_DSN)
    repo = PsycopgChunkRepository(PG_DSN)
    try:
        with psycopg.connect(PG_DSN) as conn:
            _, document_id, block_ids = _bootstrap_document(conn, "t07@x.y", "t07", "f.pdf", "ab" * 32, block_count=2)

        items = [
            EmbedChunkInput(
                chunk_id="c1", text="quiet reading room on the second floor",
                embed_text="quiet reading room on the second floor", token_count=8,
                block_ids=[block_ids[0]], page_start=1, page_end=1,
            ),
            EmbedChunkInput(
                chunk_id="c2", text="ferry departs from North Pier at 14:15",
                embed_text="ferry departs from North Pier at 14:15", token_count=7,
                block_ids=[block_ids[1]], page_start=1, page_end=1,
            ),
        ]
        repo.upsert_chunks(document_id=document_id, items=items)
        with psycopg.connect(PG_DSN) as conn:
            populated = conn.execute(
                "SELECT chunk_id, tsv IS NOT NULL FROM chunks WHERE document_id = %s ORDER BY chunk_id",
                (document_id,),
            ).fetchall()
            assert populated == [("c1", True), ("c2", True)]

        # retry semantics: re-upsert resets embed fields and the trigger re-derives tsv
        updated = [
            EmbedChunkInput(
                chunk_id="c1", text="completely different words now",
                embed_text="completely different words now", token_count=4,
                block_ids=[block_ids[0]], page_start=1, page_end=1,
            ),
            items[1],
        ]
        repo.upsert_chunks(document_id=document_id, items=updated)
        with psycopg.connect(PG_DSN) as conn:
            tsv = conn.execute(
                "SELECT tsv::text FROM chunks WHERE document_id = %s AND chunk_id = 'c1'",
                (document_id,),
            ).fetchone()[0]
            assert "words" in tsv and "quiet" not in tsv
            embed_fields = conn.execute(
                "SELECT embed_status, embed_error FROM chunks WHERE document_id = %s AND chunk_id = 'c1'",
                (document_id,),
            ).fetchone()
            assert embed_fields == ("pending", None)
    finally:
        migrate.down(PG_DSN, all=True)


def _pg_like_words(text: str) -> list[str]:
    """Split text like PostgreSQL's word tokenizer: alphanumeric runs plus
    Unicode combining marks (Devanagari matras) stay inside the token, while
    Python's `\\w` would chop them off."""
    import unicodedata

    tokens: list[str] = []
    current: list[str] = []
    for char in text:
        if char.isalnum() or char == "_" or unicodedata.category(char).startswith("M"):
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def _distinctive_query(passage, corpus, language: str, max_tokens: int = 3) -> str:
    """Lexical query from tokens unique to this passage within its language.

    The frozen P0-T05 queries are natural-language semantic queries (question
    words, inflected forms). FR-IDX-3's `simple` configuration deliberately
    does no stemming or stopword removal, so the lexical fixture exercises the
    same frozen corpus with exact content tokens, tokenized like PostgreSQL's
    word parser.
    """
    others = {
        token
        for item in corpus
        if item.language == language and item.passage_id != passage.passage_id
        for token in _pg_like_words(item.text)
    }
    tokens: list[str] = []
    for token in _pg_like_words(passage.text):
        if len(token) >= 3 and token not in others and token not in tokens:
            tokens.append(token)
    assert tokens, f"no distinctive tokens for {passage.passage_id}"
    return " ".join(tokens[:max_tokens])


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_lexical_search_multilingual_fixtures_and_document_scope_on_postgres():
    import psycopg

    from apps.api.db import migrate
    from apps.api.repositories.chunks import EmbedChunkInput, PsycopgChunkRepository
    from apps.api.repositories.lexical import PsycopgLexicalRepository
    from packages.eval.p0_multilingual import load_corpus

    migrate.up(PG_DSN)
    repo = PsycopgChunkRepository(PG_DSN)
    lexical = PsycopgLexicalRepository(PG_DSN)
    corpus = load_corpus(CORPUS)
    try:
        with psycopg.connect(PG_DSN) as conn:
            _, doc_a, blocks_a = _bootstrap_document(
                conn, "t07ml@x.y", "ml-a", "a.pdf", "cd" * 32, block_count=len(corpus)
            )
            _, doc_b, blocks_b = _bootstrap_document(
                conn, "t07ml2@x.y", "ml-b", "b.pdf", "ef" * 32, block_count=1
            )

        items_a = [
            EmbedChunkInput(
                chunk_id=passage.passage_id, text=passage.text, embed_text=passage.text,
                token_count=len(passage.text.split()), block_ids=[block_id],
                page_start=1, page_end=1,
            )
            for passage, block_id in zip(corpus, blocks_a)
        ]
        repo.upsert_chunks(document_id=doc_a, items=items_a)
        repo.upsert_chunks(
            document_id=doc_b,
            items=[
                EmbedChunkInput(
                    chunk_id="b-only", text="the library opens at dawn in Riverton",
                    embed_text="the library opens at dawn in Riverton", token_count=8,
                    block_ids=[blocks_b[0]], page_start=1, page_end=1,
                )
            ],
        )

        # every frozen corpus passage must be retrievable by its own distinctive
        # lexical tokens, in all three languages, inside the document scope
        by_language: dict[str, int] = {}
        for passage in corpus:
            query_text = _distinctive_query(passage, corpus, passage.language)
            hits = lexical.search(document_id=doc_a, query=query_text, limit=20)
            found = [hit.chunk_id for hit in hits]
            assert passage.passage_id in found, (
                f"{passage.language} passage {passage.passage_id} missed its distinctive query "
                f"{query_text!r}"
            )
            assert all(hit.document_id == doc_a for hit in hits)  # document scope
            by_language[passage.language] = by_language.get(passage.language, 0) + 1
        assert by_language == {"en": 6, "hi": 6, "mr": 6}

        # FR-IDX-3: Devanagari tokens survive the `simple` configuration
        with psycopg.connect(PG_DSN) as conn:
            for language in ("hi", "mr"):
                passage = next(item for item in corpus if item.language == language)
                tsv_text = conn.execute(
                    "SELECT tsv::text FROM chunks WHERE document_id = %s AND chunk_id = %s",
                    (doc_a, passage.passage_id),
                ).fetchone()[0]
                devanagari = re.findall(r"[ऀ-ॿ]+", passage.text)
                assert devanagari, f"fixture has no Devanagari tokens for {language}"
                assert any(word in tsv_text for word in devanagari), (
                    f"{language} tokens were dropped by the tsvector configuration"
                )

        # a Riverton query on document B must not leak document A chunks and vice versa
        hits_b = lexical.search(document_id=doc_b, query="library opens Riverton", limit=20)
        assert [hit.chunk_id for hit in hits_b] == ["b-only"]
        hits_a = lexical.search(document_id=doc_a, query="library opens Riverton", limit=20)
        assert all(hit.document_id == doc_a for hit in hits_a)
    finally:
        migrate.down(PG_DSN, all=True)


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_reconcile_pg_rows_against_vector_store_on_postgres():
    import psycopg

    from apps.api.db import migrate
    from apps.api.repositories.chunks import EmbedChunkInput, PsycopgChunkRepository
    from apps.api.repositories.vector_store import ExpectedVector, reconcile_document

    migrate.up(PG_DSN)
    repo = PsycopgChunkRepository(PG_DSN)
    try:
        with psycopg.connect(PG_DSN) as conn:
            _, document_id, block_ids = _bootstrap_document(
                conn, "t07rc@x.y", "rc", "f.pdf", "12" * 32, block_count=4
            )

        items = [
            EmbedChunkInput(
                chunk_id=f"c{i}", text=f"chunk number {i} about ferries and libraries",
                embed_text=f"chunk number {i} about ferries and libraries", token_count=7,
                block_ids=[block_ids[i]], page_start=1, page_end=1,
            )
            for i in range(4)
        ]
        repo.upsert_chunks(document_id=document_id, items=items)
        # simulate the embed step: c0 and c1 recorded as embedded with vector refs
        for index in (0, 1):
            repo.set_chunk_embed_result(
                chunk_pk=repo.list_chunks(document_id=document_id)[index].id,
                status="embedded",
                embed_sha256="ab" * 32,
                embed_model="nvidia/nemotron-3.5-embed-8b",
                vector_dim=3,
                vector_ref=f"ref-{index}",
            )

        store, fake = _store(dim=3)
        store.ensure_collection("col")
        store.upsert(
            "col",
            [
                _point(vector_ref="ref-0", vector=[1.0, 0.0, 0.0], chunk_id="c0", doc_id=document_id),
                _point(vector_ref="ref-1", vector=[0.0, 1.0, 0.0], chunk_id="stale", doc_id=document_id),
                _point(vector_ref="ref-ghost", vector=[0.0, 0.0, 1.0], chunk_id="ghost", doc_id=document_id),
            ],
        )
        rows = [row for row in repo.list_chunks(document_id=document_id) if row.embed_status == "embedded"]
        expected = [
            ExpectedVector(chunk_id=row.chunk_id, vector_ref=row.vector_ref, vector_dim=row.vector_dim)
            for row in rows
        ]
        report = reconcile_document(
            store, collection="col", collection_id=3, doc_id=document_id, expected=expected
        )
        assert report.missing == []  # both embedded rows have points
        assert report.mismatched == ["c1"]  # ref-1 carries a stale chunk_id
        assert report.orphaned == ["ref-ghost"]
    finally:
        migrate.down(PG_DSN, all=True)