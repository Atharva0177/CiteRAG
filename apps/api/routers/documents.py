"""POST /collections/{id}/documents — multipart upload, validation, duplicate reject.

D-P1-03 selection for P1-T02: collection-scoped duplicates are REJECTED with 409
and `existing_document_id` (PRD FR-ING-1 "reject or link"; reject chosen because
linking would hide provenance and double-count storage until a later task adds
share semantics). Status stays open until the P1 gate.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.routers.collections import _dev_user
from apps.api.services.storage import UploadRejected, store_original, validate_upload

router = APIRouter(tags=["documents"])  # default; factories build fresh routers


class DocumentOut(BaseModel):
    document_id: int
    sha256: str
    filename: str
    status: str
    duplicate: bool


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
        return DocumentOut(
            document_id=doc.id, sha256=doc.sha256, filename=doc.filename, status=doc.status, duplicate=False
        )

    return router
