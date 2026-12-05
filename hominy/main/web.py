"""Helpers for exposing the CRUD functions as FastAPI routes."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from hominy.main.api import (
    DuplicateError,
    InvalidReferenceError,
    InvalidValueError,
    NotFoundError,
)
from hominy.main.db import get_session

SessionDep = Annotated[Session, Depends(get_session)]


def crud_router(
    path: str,
    schema_in: type[BaseModel],
    schema_read: type[BaseModel],
    *,
    create: Callable,
    request_one: Callable,
    request_many: Callable,
    update: Callable,
    delete: Callable,
    list_route: bool = True,
) -> APIRouter:
    """List/create/get/patch/delete routes at ``/<path>`` that call the
    given CRUD functions. Pass ``list_route=False`` to write a list route
    with extra filters yourself."""
    SchemaIn = schema_in
    router = APIRouter(prefix=f"/{path}", tags=[path])

    if list_route:

        @router.get("", response_model=list[schema_read])
        def list_items(
            session: SessionDep,
            q: Annotated[
                str | None, Query(description="Substring match on name")
            ] = None,
            limit: Annotated[int, Query(ge=1, le=1000)] = 100,
            offset: Annotated[int, Query(ge=0)] = 0,
        ):
            return request_many(session, q=q, limit=limit, offset=offset)

    @router.post("", response_model=schema_read, status_code=status.HTTP_201_CREATED)
    def create_item(body: SchemaIn, session: SessionDep):  # type: ignore[valid-type]
        return create(session, **body.model_dump(exclude_unset=True))

    @router.get("/{uuid}", response_model=schema_read)
    def get_item(uuid: UUID, session: SessionDep):
        return request_one(session, uuid)

    @router.patch("/{uuid}", response_model=schema_read)
    def update_item(uuid: UUID, body: SchemaIn, session: SessionDep):  # type: ignore[valid-type]
        return update(session, uuid, **body.model_dump(exclude_unset=True))

    @router.delete("/{uuid}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(uuid: UUID, session: SessionDep):
        delete(session, uuid)

    return router


def add_error_handlers(app: FastAPI) -> None:
    """Map CRUD-layer errors to HTTP responses."""

    @app.exception_handler(NotFoundError)
    def _not_found(_request: Request, exc: NotFoundError):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(InvalidReferenceError)
    def _invalid_reference(_request: Request, exc: InvalidReferenceError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(InvalidValueError)
    def _invalid_value(_request: Request, exc: InvalidValueError):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(DuplicateError)
    def _duplicate(_request: Request, exc: DuplicateError):
        return JSONResponse({"detail": str(exc)}, status_code=409)
