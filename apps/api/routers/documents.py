"""Document routes: upload, status, and the P4-T06 viewer surface.

POST /collections/{id}/documents + GET /documents/{id} (P1-T02 upload,
P1-T06 status), plus GET /documents/{id}/pages/{n}/blocks (blocks with
bboxes) and GET /documents/{id}/file (original for the PDF viewer).

D-P1-03 selection for P1-T02: collection-scoped duplicates are REJECTED with 409
and `existing_document_id` (PRD FR-ING-1 "reject or link"; reject chosen because
linking would hide provenance and double-count storage until a later task adds
share semantics). Status stays open until the P1 gate.

P1-T06 (FR-ING-7): GET /documents/{id} exposes one of the seven document states
plus processed/total/failed page counts and page-level state/errors. Every
upload is stamped with a trace ID that the ingestion worker propagates through
its structured logs. Page errors are sanitized messages, never stack traces.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.repositories.vector_store import VectorStore, VectorStoreError
from apps.api.routers.collections import _dev_user
from apps.api.schemas.citations import CitationBlockOut, PageBlocksOut
from apps.api.schemas.documents import DocumentStatusOut, PageStatusOut
from apps.api.services.retrieval.service import DEFAULT_QDRANT_COLLECTION
from apps.api.services.storage import UploadRejected, store_original, validate_upload
from apps.worker.observability import new_trace_id

router = APIRouter(tags=["documents"])  # default; factories build fresh routers

# P4-T06 viewer endpoints: extension -> media type for the stored original.
_FILE_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class DocumentOut(BaseModel):
    document_id: int
    sha256: str
    filename: str
    status: str
    duplicate: bool
    trace_id: str


class DocumentSummaryOut(BaseModel):
    """P6-T02 library row: one document's headline state (no page details)."""

    document_id: int
    sha256: str
    filename: str
    status: str
    page_count: int
    pages_done: int
    pages_failed: int
    created_at: str | None
    updated_at: str | None


def create_router(
    settings: Settings,
    repo: Repository,
    *,
    storage_root: Path,
    vector_store: VectorStore | None = None,
    qdrant_collection: str = DEFAULT_QDRANT_COLLECTION,
) -> APIRouter:
    router = APIRouter(tags=["documents"])

    @router.post("/collections/{collection_id}/documents", status_code=201)
    async def upload_document(collection_id: int, file: UploadFile = File(...)) -> DocumentOut:
        user_id = _dev_user(repo, settings)
        collection = repo.get_collection(collection_id=collection_id, user_id=user_id)
        if collection is None:
            raise HTTPException(status_code=404, detail="collection not found")

        try:
            upload = validate_upload(file.filename or "upload", file.file, max_bytes=settings.upload_max_bytes)
        except UploadRejected as exc:
            raise HTTPException(status_code=exc.status, detail=exc.reason) from exc

        existing = repo.find_document_by_sha(collection_id=collection_id, sha256=upload.sha256)
        if existing is not None:
            # D-P1-03: reject, do not link.
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "duplicate sha256 in this collection (D-P1-03: reject, not link)",
                    "existing_document_id": existing.id,
                },
            )

        store_original(storage_root, upload)
        doc = repo.create_document(collection_id=collection_id, filename=upload.filename, sha256=upload.sha256)
        trace_id = new_trace_id()  # propagated to the ingestion job (P1-T06)
        repo.set_document_job(document_id=doc.id, job_id=None, trace_id=trace_id)
        return DocumentOut(
            document_id=doc.id, sha256=doc.sha256, filename=doc.filename,
            status=doc.status, duplicate=False, trace_id=trace_id,
        )

    @router.get("/collections/{collection_id}/documents", response_model=list[DocumentSummaryOut])
    def list_collection_documents(collection_id: int) -> list[DocumentSummaryOut]:
        """P6-T02: library listing for one owned collection, oldest first."""
        user_id = _dev_user(repo, settings)
        collection = repo.get_collection(collection_id=collection_id, user_id=user_id)
        if collection is None:
            raise HTTPException(status_code=404, detail="collection not found")
        docs = repo.list_documents(collection_id=collection_id, user_id=user_id)
        rows = []
        for d in docs:
            # dev-scale N+1 is fine; pages_failed powers the partial-failure badge
            pages = repo.list_pages(document_id=d.id)
            rows.append(
                DocumentSummaryOut(
                    document_id=d.id,
                    sha256=d.sha256,
                    filename=d.filename,
                    status=d.status,
                    page_count=d.page_count,
                    pages_done=d.pages_done,
                    pages_failed=sum(1 for p in pages if p.parse_status == "failed"),
                    created_at=d.created_at.isoformat() if d.created_at else None,
                    updated_at=d.updated_at.isoformat() if d.updated_at else None,
                )
            )
        return rows

    @router.get("/documents/{document_id}", response_model=DocumentStatusOut)
    def get_document_status(document_id: int) -> DocumentStatusOut:
        user_id = _dev_user(repo, settings)
        doc = repo.get_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="document not found")
        pages = repo.list_pages(document_id=document_id)
        return DocumentStatusOut(
            document_id=doc.id,
            filename=doc.filename,
            sha256=doc.sha256,
            status=doc.status,
            page_count=doc.page_count,
            pages_done=doc.pages_done,
            pages_failed=sum(1 for p in pages if p.parse_status == "failed"),
            job_id=doc.job_id,
            trace_id=doc.trace_id,
            error=doc.error,
            created_at=doc.created_at.isoformat() if doc.created_at else None,
            updated_at=doc.updated_at.isoformat() if doc.updated_at else None,
            pages=[
                PageStatusOut(
                    page_no=p.page_no, parse_status=p.parse_status, retry_count=p.retry_count,
                    parse_ms=p.parse_ms, render_dpi=p.render_dpi, render_w=p.render_w,
                    render_h=p.render_h, error=p.error,
                )
                for p in pages
            ],
        )

    @router.get("/documents/{document_id}/pages/{page_no}/blocks", response_model=PageBlocksOut)
    def get_page_blocks(document_id: int, page_no: int) -> PageBlocksOut:
        """P4-T06 (FR-CHK-8): the page's parse blocks with bboxes, in order.

        Scope-checked like every document route (dev identity -> collection
        ownership). Rows come from ``list_document_blocks`` whose tuple shape
        is (block_id, page_id, page_no, order_idx, class, text, html,
        bbox_norm, bbox_px, bbox_pdf).
        """
        user_id = _dev_user(repo, settings)
        doc = repo.get_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="document not found")
        pages = repo.list_pages(document_id=document_id)
        if not any(p.page_no == page_no for p in pages):
            raise HTTPException(status_code=404, detail="page not found")
        blocks = [
            CitationBlockOut(
                block_id=row[0], page_no=row[2], order_idx=row[3], **{"class": row[4]},
                text=row[5], html=row[6], bbox_norm=row[7], bbox_px=row[8], bbox_pdf=row[9],
            )
            for row in repo.list_document_blocks(document_id=document_id)
            if row[2] == page_no
        ]
        blocks.sort(key=lambda b: b.order_idx)
        return PageBlocksOut(document_id=document_id, page_no=page_no, blocks=blocks)

    @router.get("/documents/{document_id}/file")
    def get_document_file(document_id: int) -> FileResponse:
        """P4-T06: the stored original file for the PDF viewer.

        Scope-checked; served from the non-web-public storage root
        (``uploads/<sha[:2]>/<sha><ext>``). Content disposition is
        ``attachment`` with the sanitized upload filename — the viewer fetches
        bytes and renders them from a blob URL, so the browser never navigates
        to (or auto-executes plugin content from) a stored upload.
        """
        user_id = _dev_user(repo, settings)
        doc = repo.get_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="document not found")
        directory = storage_root / "uploads" / doc.sha256[:2]
        candidates = sorted(directory.glob(f"{doc.sha256}.*")) if directory.is_dir() else []
        if not candidates:
            raise HTTPException(status_code=404, detail="original file not found in storage")
        path = candidates[0]  # deterministic: sha-prefixed names, sorted
        media_type = _FILE_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(
            path,
            media_type=media_type,
            filename=doc.filename,
            content_disposition_type="attachment",
        )

    @router.delete("/documents/{document_id}", status_code=204)
    def delete_document(document_id: int) -> Response:
        """P6-T02: remove one owned document — index points, DB row, stored original.

        Deletion order is deliberate: Qdrant points first (scoped and
        idempotent), then the DB row (FK cascade removes pages/blocks/chunks),
        then the stored original. Any failure before the DB write leaves a
        fully retryable state — a 502 from an unreachable index store never
        half-deletes the document. Deleting a queued document that was never
        indexed is fine: the scoped filter simply matches zero points.
        """
        user_id = _dev_user(repo, settings)
        doc = repo.get_document(document_id=document_id, user_id=user_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="document not found")

        if vector_store is not None:
            try:
                vector_store.delete_document(
                    qdrant_collection, collection_id=doc.collection_id, doc_id=doc.id
                )
            except VectorStoreError as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"index delete failed; document not deleted, retry is safe: {exc}",
                ) from exc

        if not repo.delete_document(document_id=document_id, user_id=user_id):
            raise HTTPException(status_code=404, detail="document not found")

        directory = storage_root / "uploads" / doc.sha256[:2]
        for path in sorted(directory.glob(f"{doc.sha256}.*")) if directory.is_dir() else []:
            path.unlink(missing_ok=True)  # already-gone originals stay idempotent

        return Response(status_code=204)

    return router
