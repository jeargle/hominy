"""Generic CRUD router for Element subclasses."""

from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.db import get_session
from hominy.models import Element

SessionDep = Annotated[Session, Depends(get_session)]


@dataclass
class Resource:
    """Describes how one Element subclass is exposed over the API.

    ``refs`` maps an input field holding one UUID to
    ``(relationship attribute, target model)``; ``list_refs`` does the same for
    fields holding a list of UUIDs.
    """

    model: type[Element]
    path: str
    schema_in: type[BaseModel]
    schema_read: type[BaseModel]
    refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    list_refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)


def get_element[T: Element](
    session: Session, model: type[T], uuid: UUID, *, status_code: int = 404
) -> T:
    """Load an element by UUID, raising an HTTP error if it is missing."""
    obj = session.scalar(select(model).where(model.uuid == uuid))
    if obj is None:
        raise HTTPException(status_code, f"{model.__name__} {uuid} not found")
    return obj


def apply_input(session: Session, resource: Resource, obj: Element, data: dict):
    """Copy validated input onto ``obj``, resolving UUID references."""
    with session.no_autoflush:
        _apply_input(session, resource, obj, data)


def _apply_input(session: Session, resource: Resource, obj: Element, data: dict):
    for key, value in data.items():
        if key in resource.refs:
            attr, target = resource.refs[key]
            ref = None
            if value is not None:
                ref = get_element(session, target, value, status_code=422)
            setattr(obj, attr, ref)
        elif key in resource.list_refs:
            attr, target = resource.list_refs[key]
            refs = [
                get_element(session, target, v, status_code=422) for v in value or []
            ]
            setattr(obj, attr, refs)
        else:
            setattr(obj, key, value)


def make_router(resource: Resource) -> APIRouter:
    model = resource.model
    SchemaIn = resource.schema_in
    SchemaRead = resource.schema_read
    name = model.__name__

    router = APIRouter(prefix=f"/{resource.path}", tags=[resource.path])

    @router.get("", response_model=list[SchemaRead], summary=f"List {name} records")
    def list_items(
        session: SessionDep,
        q: Annotated[str | None, Query(description="Substring match on name")] = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        stmt = select(model).order_by(model.id).limit(limit).offset(offset)
        if q:
            stmt = stmt.where(model.name.ilike(f"%{q}%"))
        return session.scalars(stmt).all()

    @router.post(
        "",
        response_model=SchemaRead,
        status_code=status.HTTP_201_CREATED,
        summary=f"Create a {name}",
    )
    def create_item(body: SchemaIn, session: SessionDep):  # type: ignore[valid-type]
        obj = model()
        apply_input(session, resource, obj, body.model_dump(exclude_unset=True))
        session.add(obj)
        session.commit()
        return obj

    @router.get("/{uuid}", response_model=SchemaRead, summary=f"Get a {name}")
    def get_item(uuid: UUID, session: SessionDep):
        return get_element(session, model, uuid)

    @router.patch("/{uuid}", response_model=SchemaRead, summary=f"Update a {name}")
    def update_item(uuid: UUID, body: SchemaIn, session: SessionDep):  # type: ignore[valid-type]
        obj = get_element(session, model, uuid)
        apply_input(session, resource, obj, body.model_dump(exclude_unset=True))
        session.commit()
        return obj

    @router.delete(
        "/{uuid}",
        status_code=status.HTTP_204_NO_CONTENT,
        summary=f"Delete a {name}",
    )
    def delete_item(uuid: UUID, session: SessionDep):
        session.delete(get_element(session, model, uuid))
        session.commit()

    return router
