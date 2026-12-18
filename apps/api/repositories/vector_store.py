"""Qdrant dense-vector store behind one protocol (P2-T07, D-P0-03/D-F02).

The selected vector store is Qdrant with the measured, frozen 4096-dimension
embed space (config/models.yaml, proof/P0/t05_run4). This module talks to the
Qdrant REST API over httpx (already a pinned dependency; no extra client
library is needed for the points/collections contract used here) and keeps
every read and write scoped by collection_id AND doc_id so a search can only
ever return chunks the caller is authorized to see (FR-IDX-2).

Point ids are the deterministic `vector_ref` uuid5 values persisted by the
P2-T06 embedding cache, which makes upserts idempotent across retries.

`reconcile_document` audits PostgreSQL chunk rows against the stored points
and reports missing vectors, orphaned vectors, and mismatched payloads —
the failure-reconciliation half of the P2-T07 acceptance criteria.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from apps.api.model_config import load_models

PAYLOAD_FIELDS = (
    "chunk_id",
    "doc_id",
    "collection_id",
    "page_start",
    "page_end",
    "section_path",
    "chunk_type",
    "lang",
)
CHUNK_TYPES = ("text", "table", "chart")
FILTER_INDEX_FIELDS = ("collection_id", "doc_id", "chunk_id")
LANG_PATTERN = re.compile(r"^[a-z]{2}(?:-[A-Za-z0-9]{2,8})*$")


class VectorStoreError(RuntimeError):
    """Base class for vector-store failures (P2-T07)."""


class VectorDimensionMismatchError(VectorStoreError):
    """A vector does not carry the frozen collection dimension."""


@dataclass(frozen=True)
class VectorPayload:
    """FR-IDX-2 payload: every field is required and scope-bearing."""

    chunk_id: str
    doc_id: int
    collection_id: int
    page_start: int
    page_end: int
    section_path: str | None
    chunk_type: str
    lang: str

    def validate(self) -> None:
        if not isinstance(self.chunk_id, str) or not self.chunk_id.strip():
            raise ValueError("payload chunk_id must be a non-empty string")
        for field_name in ("doc_id", "collection_id"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"payload {field_name} must be a positive integer, got {value!r}")
        for field_name in ("page_start", "page_end"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"payload {field_name} must be a non-negative integer, got {value!r}")
        if self.page_end < self.page_start:
            raise ValueError(f"payload page_end {self.page_end} precedes page_start {self.page_start}")
        if self.section_path is not None and not isinstance(self.section_path, str):
            raise ValueError("payload section_path must be a string or None")
        if self.chunk_type not in CHUNK_TYPES:
            raise ValueError(f"payload chunk_type {self.chunk_type!r} not in {CHUNK_TYPES}")
        if not isinstance(self.lang, str) or not LANG_PATTERN.match(self.lang):
            raise ValueError(f"payload lang {self.lang!r} is not a language tag like 'en' or 'hi'")

    def to_mapping(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "collection_id": self.collection_id,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "section_path": self.section_path,
            "chunk_type": self.chunk_type,
            "lang": self.lang,
        }

    @classmethod
    def from_mapping(cls, mapping: dict) -> VectorPayload:
        missing = [field_name for field_name in PAYLOAD_FIELDS if field_name not in mapping]
        if missing:
            raise ValueError(f"payload missing required fields: {missing}")
        payload = cls(
            chunk_id=mapping["chunk_id"],
            doc_id=mapping["doc_id"],
            collection_id=mapping["collection_id"],
            page_start=mapping["page_start"],
            page_end=mapping["page_end"],
            section_path=mapping["section_path"],
            chunk_type=mapping["chunk_type"],
            lang=mapping["lang"],
        )
        payload.validate()
        return payload


@dataclass(frozen=True)
class VectorPoint:
    """One point to upsert; `id` is the deterministic vector_ref."""

    id: str
    vector: list[float]
    payload: VectorPayload


@dataclass(frozen=True)
class StoredVectorPoint:
    id: str
    vector: list[float]
    payload: VectorPayload


@dataclass(frozen=True)
class SearchHit:
    score: float
    payload: VectorPayload


class VectorStore(Protocol):
    """The single store interface P2-T07 mandates (D-F02, D-P0-03)."""

    def ensure_collection(self, collection: str) -> None: ...

    def upsert(self, collection: str, points: Sequence[VectorPoint]) -> None: ...

    def search(
        self,
        collection: str,
        *,
        vector: Sequence[float],
        collection_id: int,
        doc_id: int,
        limit: int = 10,
    ) -> list[SearchHit]: ...

    def search_scoped(
        self,
        collection: str,
        *,
        vector: Sequence[float],
        collection_id: int,
        doc_ids: Sequence[int] | None = None,
        limit: int = 40,
    ) -> list[SearchHit]: ...

    def delete_document(self, collection: str, *, collection_id: int, doc_id: int) -> None: ...

    def scroll_points(
        self, collection: str, *, collection_id: int, doc_id: int
    ) -> list[StoredVectorPoint]: ...


def _scope_filter(collection_id: int, doc_id: int) -> dict:
    """Ownership scope: a query without BOTH keys is refused by construction."""
    return {
        "must": [
            {"key": "collection_id", "match": {"value": collection_id}},
            {"key": "doc_id", "match": {"value": doc_id}},
        ]
    }


def scope_filter(collection_id: int, doc_ids: Sequence[int] | None = None) -> dict:
    """Collection-scoped search filter (P3-T02, FR-RET-2).

    The collection match is mandatory — a filter without it cannot be built.
    An optional ``doc_ids`` subset narrows the search with a mandatory
    doc-id ``match any`` clause; ``None`` means the whole (caller-authorized)
    collection.

    The doc-id restriction is a ``must`` clause: an allow-list is exactly
    "doc_id must be one of these", and Qdrant enforces every ``must``. The
    earlier ``should`` + ``min_should_match`` form was rejected by the live
    Qdrant 1.20 server — ``min_should_match`` is not a Qdrant filter field
    (it is the Elasticsearch name), and Qdrant's ``min_should`` expects a
    struct, not an integer — so a scoped dense search returned HTTP 400.
    """
    must = [{"key": "collection_id", "match": {"value": collection_id}}]
    if doc_ids is None:
        return {"must": must}
    ids = [int(value) for value in doc_ids]
    must.append({"key": "doc_id", "match": {"any": ids}})
    return {"must": must}


class QdrantStore:
    """Qdrant over the REST API (httpx), scoped by collection_id + doc_id."""

    def __init__(
        self,
        base_url: str,
        *,
        dimension: int | None = None,
        transport=None,
        timeout: float = 30.0,
    ) -> None:
        import httpx  # already a pinned dependency

        self._dimension = (
            dimension if dimension is not None else load_models().vector_dimension
        )
        options = {"base_url": base_url.rstrip("/"), "timeout": timeout, "trust_env": False}
        if transport is not None:
            options["transport"] = transport
        self._client = httpx.Client(**options)

    @property
    def dimension(self) -> int:
        return self._dimension

    # -- internals ------------------------------------------------------------
    def _check(self, response, operation: str) -> None:
        if response.status_code >= 400:
            detail = response.text[:200]
            raise VectorStoreError(f"qdrant {operation} failed: HTTP {response.status_code} {detail}")

    def _validate_vector(self, point_id: str, vector: Sequence[float]) -> None:
        if len(vector) != self._dimension:
            raise VectorDimensionMismatchError(
                f"vector for {point_id!r} carries {len(vector)} dimensions; "
                f"the frozen collection dimension is {self._dimension} (D-P0-03)"
            )

    # -- protocol -------------------------------------------------------------
    def ensure_collection(self, collection: str) -> None:
        """Create the collection with the frozen dimension and scope indexes."""
        response = self._client.get(f"/collections/{collection}")
        if response.status_code == 404:
            created = self._client.put(
                f"/collections/{collection}",
                json={"vectors": {"size": self._dimension, "distance": "Cosine"}},
            )
            self._check(created, "create collection")
            for field_name in FILTER_INDEX_FIELDS:
                indexed = self._client.put(
                    f"/collections/{collection}/index",
                    json={"field_name": field_name, "field_schema": "keyword"},
                )
                self._check(indexed, f"create index on {field_name}")
            return
        if response.status_code != 200:
            self._check(response, "inspect collection")
        config = response.json()["result"]["config"]
        vectors = config.get("vectors")
        if not isinstance(vectors, dict):
            vectors = config.get("params", {}).get("vectors")
        size = vectors.get("size") if isinstance(vectors, dict) else None
        if size != self._dimension:
            raise VectorStoreError(
                f"collection {collection!r} exists with dimension {size!r}; "
                f"this deployment requires the frozen {self._dimension} (D-P0-03)"
            )

    def upsert(self, collection: str, points: Sequence[VectorPoint]) -> None:
        """Idempotent upsert keyed by the deterministic vector_ref point id."""
        seen: set[str] = set()
        for point in points:
            if point.id in seen:
                raise ValueError(f"duplicate point id in upsert batch: {point.id!r}")
            seen.add(point.id)
            point.payload.validate()
            self._validate_vector(point.id, point.vector)
        if not points:
            return
        body = {
            "points": [
                {"id": point.id, "vector": list(point.vector), "payload": point.payload.to_mapping()}
                for point in points
            ]
        }
        response = self._client.put(
            f"/collections/{collection}/points", params={"wait": "true"}, json=body
        )
        self._check(response, "upsert points")

    def search(
        self,
        collection: str,
        *,
        vector: Sequence[float],
        collection_id: int,
        doc_id: int,
        limit: int = 10,
    ) -> list[SearchHit]:
        self._validate_vector("<query>", vector)
        response = self._client.post(
            f"/collections/{collection}/points/search",
            json={
                "vector": list(vector),
                "limit": limit,
                "with_payload": True,
                "filter": _scope_filter(collection_id, doc_id),
            },
        )
        self._check(response, "search")
        return [
            SearchHit(score=float(item["score"]), payload=VectorPayload.from_mapping(item["payload"]))
            for item in response.json()["result"]
        ]

    def search_scoped(
        self,
        collection: str,
        *,
        vector: Sequence[float],
        collection_id: int,
        doc_ids: Sequence[int] | None = None,
        limit: int = 40,
    ) -> list[SearchHit]:
        """Collection-scoped search with an optional doc_ids subset (P3-T02)."""

        self._validate_vector("<query>", vector)
        response = self._client.post(
            f"/collections/{collection}/points/search",
            json={
                "vector": list(vector),
                "limit": limit,
                "with_payload": True,
                "filter": scope_filter(collection_id, doc_ids),
            },
        )
        self._check(response, "search")
        return [
            SearchHit(score=float(item["score"]), payload=VectorPayload.from_mapping(item["payload"]))
            for item in response.json()["result"]
        ]

    def delete_document(self, collection: str, *, collection_id: int, doc_id: int) -> None:
        """Delete exactly one document's points; retries stay safe."""
        response = self._client.post(
            f"/collections/{collection}/points/delete",
            params={"wait": "true"},
            json={"filter": _scope_filter(collection_id, doc_id)},
        )
        self._check(response, "delete document")

    def scroll_points(
        self, collection: str, *, collection_id: int, doc_id: int
    ) -> list[StoredVectorPoint]:
        """All stored points for one scoped document, paginated."""
        out: list[StoredVectorPoint] = []
        page_token: str | None = None
        while True:
            body = {
                "filter": _scope_filter(collection_id, doc_id),
                "limit": 64,
                "with_payload": True,
                "with_vector": True,
            }
            if page_token is not None:
                body["page_token"] = page_token
            response = self._client.post(f"/collections/{collection}/points/scroll", json=body)
            self._check(response, "scroll")
            result = response.json()["result"]
            for item in result["points"]:
                out.append(
                    StoredVectorPoint(
                        id=str(item["id"]),
                        vector=[float(value) for value in item.get("vector", [])],
                        payload=VectorPayload.from_mapping(item["payload"]),
                    )
                )
            page_token = result.get("page_token")
            if not page_token:
                return out


@dataclass(frozen=True)
class ExpectedVector:
    """One PostgreSQL chunk row that should have a vector point."""

    chunk_id: str
    vector_ref: str
    vector_dim: int


@dataclass(frozen=True)
class IndexAuditReport:
    """missing = rows without points; orphaned = points without rows;
    mismatched = points whose payload/dimension contradict the row."""

    missing: list[str]
    orphaned: list[str]
    mismatched: list[str]


def reconcile_document(
    store: VectorStore,
    *,
    collection: str,
    collection_id: int,
    doc_id: int,
    expected: Sequence[ExpectedVector],
) -> IndexAuditReport:
    """Audit one document's PostgreSQL rows against its stored vectors."""
    expected_by_ref: dict[str, ExpectedVector] = {}
    for item in expected:
        if item.vector_ref in expected_by_ref:
            raise ValueError(f"duplicate vector_ref in expected list: {item.vector_ref!r}")
        expected_by_ref[item.vector_ref] = item
    stored = {
        point.id: point
        for point in store.scroll_points(collection, collection_id=collection_id, doc_id=doc_id)
    }
    missing = sorted(
        item.chunk_id for item in expected if item.vector_ref not in stored
    )
    mismatched = sorted(
        item.chunk_id
        for item in expected
        if item.vector_ref in stored
        and (
            stored[item.vector_ref].payload.chunk_id != item.chunk_id
            or len(stored[item.vector_ref].vector) != item.vector_dim
        )
    )
    orphaned = sorted(point_id for point_id in stored if point_id not in expected_by_ref)
    return IndexAuditReport(missing=missing, orphaned=orphaned, mismatched=mismatched)


__all__ = [
    "CHUNK_TYPES",
    "FILTER_INDEX_FIELDS",
    "IndexAuditReport",
    "PAYLOAD_FIELDS",
    "QdrantStore",
    "ExpectedVector",
    "SearchHit",
    "StoredVectorPoint",
    "VectorDimensionMismatchError",
    "VectorPayload",
    "VectorPoint",
    "VectorStore",
    "VectorStoreError",
    "reconcile_document",
    "scope_filter",
]