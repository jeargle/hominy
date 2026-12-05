"""Shared API pieces: generic CRUD router, plus element and note endpoints."""

from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main import schemas
from hominy.main.db import get_session
from hominy.main.models import Element, Note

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


# Any element, and the notes attached to it.

elements_router = APIRouter(prefix="/elements", tags=["elements"])


@elements_router.get("/{uuid}", response_model=schemas.ElementRead)
def get_any_element(uuid: UUID, session: SessionDep):
    """Get the common fields of any element, whatever its type."""
    return get_element(session, Element, uuid)


@elements_router.get("/{uuid}/notes", response_model=list[schemas.NoteRead])
def list_notes(uuid: UUID, session: SessionDep):
    return get_element(session, Element, uuid).notes


@elements_router.post(
    "/{uuid}/notes",
    response_model=schemas.NoteRead,
    status_code=status.HTTP_201_CREATED,
)
def create_note(uuid: UUID, body: schemas.NoteIn, session: SessionDep):
    note = get_element(session, Element, uuid).add_note(body.text)
    session.commit()
    return note


notes_router = APIRouter(prefix="/notes", tags=["notes"])


def _get_note(session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise HTTPException(404, f"Note {note_id} not found")
    return note


@notes_router.patch("/{note_id}", response_model=schemas.NoteRead)
def update_note(note_id: int, body: schemas.NoteIn, session: SessionDep):
    note = _get_note(session, note_id)
    note.text = body.text
    session.commit()
    return note


@notes_router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: int, session: SessionDep):
    session.delete(_get_note(session, note_id))
    session.commit()
