"""Repository protocol + psycopg implementation for P1-T02 collections/documents.

Psycopg import is lazy so offline tests never need a driver or a database;
tests inject a fake implementing the same protocol.
"""

from __future__ import annotations

from typing import Any, Protocol

from apps.api.db.models import Collection, Document, Page


class Repository(Protocol):
    def dev_user_id(self, *, email: str) -> int: ...

    def create_collection(self, *, user_id: int, name: str, confidential: bool) -> Collection: ...

    def list_collections(self, *, user_id: int) -> list[Collection]: ...

    def get_collection(self, *, collection_id: int, user_id: int) -> Collection | None: ...

    def find_document_by_sha(self, *, collection_id: int, sha256: str) -> Document | None: ...

    def create_document(self, *, collection_id: int, filename: str, sha256: str) -> Document: ...

    def add_page(
        self,
        *,
        document_id: int,
        page_no: int,
        render_dpi: int,
        render_w: int,
        render_h: int,
        scale_to_pdf: float,
        artifact_path: str,
    ) -> Page: ...


def _row_to_collection(row: Any) -> Collection:
    return Collection(id=row[0], user_id=row[1], name=row[2], confidential=row[3], created_at=row[4])


def _row_to_document(row: Any) -> Document:
    return Document(id=row[0], collection_id=row[1], filename=row[2], sha256=row[3], status=row[4])


def _row_to_page(row: Any) -> Page:
    return Page(
        id=row[0],
        document_id=row[1],
        page_no=row[2],
        render_dpi=row[3],
        render_w=row[4],
        render_h=row[5],
        scale_to_pdf=row[6],
        artifact_path=row[7],
    )


class PsycopgRepository:
    """Production repository over the P1-T01 schema; psycopg imported lazily."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self):
        import psycopg  # lazy: offline tests never import the driver

        return psycopg.connect(self._dsn)

    def dev_user_id(self, *, email: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) "
                "ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email "
                "RETURNING id",
                (email, "development-only-not-a-secret"),
            ).fetchone()
            conn.commit()
            return int(row[0])

    def create_collection(self, *, user_id: int, name: str, confidential: bool) -> Collection:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO collections (user_id, name, confidential) VALUES (%s, %s, %s) "
                "RETURNING id, user_id, name, confidential, created_at",
                (user_id, name, confidential),
            ).fetchone()
            conn.commit()
            return _row_to_collection(row)

    def list_collections(self, *, user_id: int) -> list[Collection]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, name, confidential, created_at FROM collections "
                "WHERE user_id = %s ORDER BY id",
                (user_id,),
            ).fetchall()
            return [_row_to_collection(r) for r in rows]

    def get_collection(self, *, collection_id: int, user_id: int) -> Collection | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, user_id, name, confidential, created_at FROM collections "
                "WHERE id = %s AND user_id = %s",
                (collection_id, user_id),
            ).fetchone()
            return _row_to_collection(row) if row else None

    def find_document_by_sha(self, *, collection_id: int, sha256: str) -> Document | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, collection_id, filename, sha256, status FROM documents "
                "WHERE collection_id = %s AND sha256 = %s",
                (collection_id, sha256),
            ).fetchone()
            return _row_to_document(row) if row else None

    def create_document(self, *, collection_id: int, filename: str, sha256: str) -> Document:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO documents (collection_id, filename, sha256) VALUES (%s, %s, %s) "
                "RETURNING id, collection_id, filename, sha256, status",
                (collection_id, filename, sha256),
            ).fetchone()
            conn.commit()
            return _row_to_document(row)

    def add_page(
        self,
        *,
        document_id: int,
        page_no: int,
        render_dpi: int,
        render_w: int,
        render_h: int,
        scale_to_pdf: float,
        artifact_path: str,
    ) -> Page:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO pages (document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, artifact_path) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "RETURNING id, document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, artifact_path",
                (document_id, page_no, render_dpi, render_w, render_h, scale_to_pdf, artifact_path),
            ).fetchone()
            conn.commit()
            return _row_to_page(row)
