"""POST /collections/{id}/documents + GET /documents/{id} (P1-T02 upload, P1-T06 status).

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

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.routers.collections import _dev_user
from apps.api.schemas.documents import DocumentStatusOut, PageStatusOut
from apps.api.services.storage import UploadRejected, store_original, validate_upload
from apps.worker.observability import new_trace_id

router = APIRouter(tags=["documents"])  # default; factories build fresh routers


class DocumentOut(BaseModel):
    document_id: int
    sha256: str
    filename: str
    status: str
    duplicate: bool
    trace_id: str


def create_router(settings: Settings, repo: Repository, *, storage_root: Path) -> APIRouter:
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

    return router
