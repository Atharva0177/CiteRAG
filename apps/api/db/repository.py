"""Repository protocol + psycopg implementation (P1-T02 collections/documents; P3-T01 conversations).

Psycopg import is lazy so offline tests never need a driver or a database;
tests inject a fake implementing the same protocol.
"""

from __future__ import annotations

from typing import Any, Protocol

from apps.api.db.models import Block, Collection, Conversation, Document, Message, Page


class Repository(Protocol):
    def dev_user_id(self, *, email: str) -> int: ...

    def create_collection(self, *, user_id: int, name: str, confidential: bool) -> Collection: ...

    def list_collections(self, *, user_id: int) -> list[Collection]: ...

    def get_collection(self, *, collection_id: int, user_id: int) -> Collection | None: ...

    def find_document_by_sha(self, *, collection_id: int, sha256: str) -> Document | None: ...

    def get_document(self, *, document_id: int, user_id: int) -> Document | None: ...

    def get_document_by_id(self, *, document_id: int) -> Document | None: ...

    def create_document(self, *, collection_id: int, filename: str, sha256: str) -> Document: ...

    def delete_document(self, *, document_id: int, user_id: int) -> bool: ...

    def list_documents(self, *, collection_id: int, user_id: int) -> list[Document]: ...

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

    def get_page(self, *, page_id: int) -> Page | None: ...

    def set_page_parse_result(
        self, *, page_id: int, status: str, raw_output: str | None, parse_ms: int | None, error: str | None = None
    ) -> None: ...

    def set_page_error(self, *, page_id: int, error: str | None) -> None: ...

    def add_block(
        self,
        *,
        page_id: int,
        order_idx: int,
        class_: str,
        bbox_norm: Any,
        bbox_px: Any,
        bbox_pdf: Any,
        text: str,
        html: str | None,
    ) -> Block: ...

    def list_pages(self, *, document_id: int) -> list[Page]: ...

    def set_page_count(self, *, document_id: int, page_count: int) -> None: ...

    def set_document_status(self, *, document_id: int, status: str, error: str | None = None) -> None: ...

    def set_document_job(self, *, document_id: int, job_id: str | None, trace_id: str | None) -> None: ...

    def set_pages_done(self, *, document_id: int, pages_done: int) -> None: ...

    def increment_page_retry(self, *, page_id: int) -> int: ...

    def create_conversation(self, *, collection_id: int, user_id: int) -> Conversation | None: ...

    def get_conversation(self, *, conversation_id: int, user_id: int) -> Conversation | None: ...

    def add_message(
        self,
        *,
        conversation_id: int,
        role: str,
        content: str,
        rewritten_query: str | None = None,
        answer_json: Any = None,
        verifier_json: Any = None,
        trace_json: Any = None,
    ) -> Message: ...

    def list_messages(self, *, conversation_id: int) -> list[Message]: ...


def _row_to_conversation(row: Any) -> Conversation:
    return Conversation(id=row[0], collection_id=row[1], created_at=row[2])


def _row_to_message(row: Any) -> Message:
    return Message(
        id=row[0], conversation_id=row[1], role=row[2], content=row[3],
        rewritten_query=row[4], answer_json=row[5], verifier_json=row[6],
        trace_json=row[7], created_at=row[8],
    )


def _row_to_collection(row: Any) -> Collection:
    return Collection(id=row[0], user_id=row[1], name=row[2], confidential=row[3], created_at=row[4])


def _row_to_document(row: Any) -> Document:
    return Document(id=row[0], collection_id=row[1], filename=row[2], sha256=row[3], status=row[4])


def _row_to_document_full(row: Any) -> Document:
    return Document(
        id=row[0], collection_id=row[1], filename=row[2], sha256=row[3], status=row[4],
        page_count=row[5], pages_done=row[6], lang_hint=row[7], job_id=row[8],
        trace_id=row[9], error=row[10], created_at=row[11], updated_at=row[12],
    )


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


def _row_to_block(row: Any) -> Block:
    return Block(
        id=row[0], page_id=row[1], order_idx=row[2], class_=row[3],
        bbox_norm=row[4], bbox_px=row[5], bbox_pdf=row[6], text=row[7], html=row[8],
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

    def get_document(self, *, document_id: int, user_id: int) -> Document | None:
        """Fetch a document only if its collection belongs to user_id (ownership)."""

        with self._connect() as conn:
            row = conn.execute(
                "SELECT d.id, d.collection_id, d.filename, d.sha256, d.status, d.page_count, d.pages_done, "
                "d.lang_hint, d.job_id, d.trace_id, d.error, d.created_at, d.updated_at "
                "FROM documents d JOIN collections c ON c.id = d.collection_id "
                "WHERE d.id = %s AND c.user_id = %s",
                (document_id, user_id),
            ).fetchone()
            return _row_to_document_full(row) if row else None

    def get_document_by_id(self, *, document_id: int) -> Document | None:
        """Worker-side fetch without ownership check (job runs on the doc directly)."""

        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, collection_id, filename, sha256, status, page_count, pages_done, "
                "lang_hint, job_id, trace_id, error, created_at, updated_at "
                "FROM documents WHERE id = %s",
                (document_id,),
            ).fetchone()
            return _row_to_document_full(row) if row else None

    def create_document(self, *, collection_id: int, filename: str, sha256: str) -> Document:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO documents (collection_id, filename, sha256) VALUES (%s, %s, %s) "
                "RETURNING id, collection_id, filename, sha256, status",
                (collection_id, filename, sha256),
            ).fetchone()
            conn.commit()
            return _row_to_document(row)

    def delete_document(self, *, document_id: int, user_id: int) -> bool:
        """Delete one owned document; True when a row was removed.

        Ownership-scoped by joining collections (same rule as get_document).
        The P1-T01 schema cascades: pages -> blocks and embedding-cache
        chunks (0004) hang off documents/pages with ON DELETE CASCADE, so one
        statement removes every PostgreSQL trace of the document.
        """

        with self._connect() as conn:
            row = conn.execute(
                "DELETE FROM documents d USING collections c "
                "WHERE d.collection_id = c.id AND d.id = %s AND c.user_id = %s "
                "RETURNING d.id",
                (document_id, user_id),
            ).fetchone()
            conn.commit()
            return row is not None

    def list_documents(self, *, collection_id: int, user_id: int) -> list[Document]:
        """Owned-collection document summaries, oldest first (library list)."""

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT d.id, d.collection_id, d.filename, d.sha256, d.status, d.page_count, d.pages_done, "
                "d.lang_hint, d.job_id, d.trace_id, d.error, d.created_at, d.updated_at "
                "FROM documents d JOIN collections c ON c.id = d.collection_id "
                "WHERE d.collection_id = %s AND c.user_id = %s ORDER BY d.id",
                (collection_id, user_id),
            ).fetchall()
            return [_row_to_document_full(r) for r in rows]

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

    def get_page(self, *, page_id: int) -> Page | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, document_id, page_no, parse_status, render_dpi, render_w, render_h, "
                "scale_to_pdf, artifact_path, raw_output, parse_ms, retry_count, error FROM pages WHERE id = %s",
                (page_id,),
            ).fetchone()
            if not row:
                return None
            return Page(
                id=row[0], document_id=row[1], page_no=row[2], parse_status=row[3],
                render_dpi=row[4], render_w=row[5], render_h=row[6], scale_to_pdf=row[7],
                artifact_path=row[8], raw_output=row[9], parse_ms=row[10],
                retry_count=row[11], error=row[12],
            )

    def set_page_parse_result(
        self, *, page_id: int, status: str, raw_output: str | None, parse_ms: int | None, error: str | None = None
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE pages SET parse_status = %s, raw_output = %s, parse_ms = %s, error = %s WHERE id = %s",
                (status, raw_output, parse_ms, error, page_id),
            )
            conn.commit()

    def set_page_error(self, *, page_id: int, error: str | None) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE pages SET error = %s WHERE id = %s", (error, page_id))
            conn.commit()

    def add_block(
        self,
        *,
        page_id: int,
        order_idx: int,
        class_: str,
        bbox_norm: Any,
        bbox_px: Any,
        bbox_pdf: Any,
        text: str,
        html: str | None,
    ) -> Block:
        import json

        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO blocks (page_id, order_idx, class, bbox_norm, bbox_px, bbox_pdf, text, html) "
                "VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s) "
                "RETURNING id, page_id, order_idx, class, bbox_norm, bbox_px, bbox_pdf, text, html",
                (
                    page_id, order_idx, class_,
                    json.dumps(bbox_norm), json.dumps(bbox_px), json.dumps(bbox_pdf),
                    text, html,
                ),
            ).fetchone()
            conn.commit()
            return _row_to_block(row)

    def list_pages(self, *, document_id: int) -> list[Page]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, document_id, page_no, parse_status, render_dpi, render_w, render_h, "
                "scale_to_pdf, artifact_path, raw_output, parse_ms, retry_count, error "
                "FROM pages WHERE document_id = %s ORDER BY page_no",
                (document_id,),
            ).fetchall()
            return [
                Page(
                    id=r[0], document_id=r[1], page_no=r[2], parse_status=r[3], render_dpi=r[4],
                    render_w=r[5], render_h=r[6], scale_to_pdf=r[7], artifact_path=r[8],
                    raw_output=r[9], parse_ms=r[10], retry_count=r[11], error=r[12],
                )
                for r in rows
            ]

    def set_page_count(self, *, document_id: int, page_count: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET page_count = %s, updated_at = now() WHERE id = %s",
                (page_count, document_id),
            )
            conn.commit()

    def set_document_status(self, *, document_id: int, status: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET status = %s, error = %s, updated_at = now() WHERE id = %s",
                (status, error, document_id),
            )
            conn.commit()

    def set_document_job(self, *, document_id: int, job_id: str | None, trace_id: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET job_id = %s, trace_id = %s, updated_at = now() WHERE id = %s",
                (job_id, trace_id, document_id),
            )
            conn.commit()

    def set_pages_done(self, *, document_id: int, pages_done: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET pages_done = %s, updated_at = now() WHERE id = %s",
                (pages_done, document_id),
            )
            conn.commit()

    def increment_page_retry(self, *, page_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "UPDATE pages SET retry_count = retry_count + 1 WHERE id = %s RETURNING retry_count",
                (page_id,),
            ).fetchone()
            conn.commit()
            return int(row[0])

    def create_conversation(self, *, collection_id: int, user_id: int) -> Conversation | None:
        """Insert only when the collection belongs to user_id; else None (404-safe)."""

        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO conversations (collection_id) "
                "SELECT c.id FROM collections c WHERE c.id = %s AND c.user_id = %s "
                "RETURNING id, collection_id, created_at",
                (collection_id, user_id),
            ).fetchone()
            if row is None:
                return None
            conn.commit()
            return _row_to_conversation(row)

    def get_conversation(self, *, conversation_id: int, user_id: int) -> Conversation | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT v.id, v.collection_id, v.created_at FROM conversations v "
                "JOIN collections c ON c.id = v.collection_id "
                "WHERE v.id = %s AND c.user_id = %s",
                (conversation_id, user_id),
            ).fetchone()
            return _row_to_conversation(row) if row else None

    def add_message(
        self,
        *,
        conversation_id: int,
        role: str,
        content: str,
        rewritten_query: str | None = None,
        answer_json: Any = None,
        verifier_json: Any = None,
        trace_json: Any = None,
    ) -> Message:
        import json

        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO messages (conversation_id, role, content, rewritten_query, "
                "answer_json, verifier_json, trace_json) "
                "VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb) "
                "RETURNING id, conversation_id, role, content, rewritten_query, "
                "answer_json, verifier_json, trace_json, created_at",
                (
                    conversation_id, role, content, rewritten_query,
                    json.dumps(answer_json) if answer_json is not None else None,
                    json.dumps(verifier_json) if verifier_json is not None else None,
                    json.dumps(trace_json) if trace_json is not None else None,
                ),
            ).fetchone()
            conn.commit()
            return _row_to_message(row)

    def list_messages(self, *, conversation_id: int) -> list[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, conversation_id, role, content, rewritten_query, "
                "answer_json, verifier_json, trace_json, created_at "
                "FROM messages WHERE conversation_id = %s ORDER BY id",
                (conversation_id,),
            ).fetchall()
            return [_row_to_message(r) for r in rows]
