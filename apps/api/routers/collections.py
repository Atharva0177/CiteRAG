"""GET/POST /collections — dev-identity scoped (D-F09: not multi-user auth)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.identity import get_development_identity

router = APIRouter(prefix="/collections", tags=["collections"])  # default; factories build fresh routers


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    confidential: bool = False


class CollectionOut(BaseModel):
    id: int
    name: str
    confidential: bool


def _dev_user(repo: Repository, settings: Settings) -> int:
    identity = get_development_identity(settings)  # raises outside development/test
    return repo.dev_user_id(email=f"{identity.user_id}@dev.local")


def create_router(settings: Settings, repo: Repository) -> APIRouter:
    router = APIRouter(prefix="/collections", tags=["collections"])

    @router.get("")
    def list_collections() -> list[CollectionOut]:
        user_id = _dev_user(repo, settings)
        cols = repo.list_collections(user_id=user_id)
        return [CollectionOut(id=c.id, name=c.name, confidential=c.confidential) for c in cols]

    @router.post("", status_code=201)
    def create_collection(body: CollectionCreate) -> CollectionOut:
        user_id = _dev_user(repo, settings)
        try:
            c = repo.create_collection(user_id=user_id, name=body.name.strip(), confidential=body.confidential)
        except Exception as exc:
            if "collections_user_name_unique" in str(exc):
                raise HTTPException(status_code=409, detail=f"collection name {body.name!r} already exists") from exc
            raise
        return CollectionOut(id=c.id, name=c.name, confidential=c.confidential)

    return router
