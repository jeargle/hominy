"""Python CRUD layer shared by all element types, plus notes.

Each entity package's ``api.py`` builds its ``create_*``/``request_*``/
``update_*``/``delete_*`` functions on the helpers here. Server-side scripts
and the web routes both go through these functions:

    from hominy.main.db import SessionLocal
    from hominy.person.api import create_person, request_people

    with SessionLocal() as session:
        create_person(session, name="jd", fullname="Jane Doe")
        people = request_people(session, q="jd")

Functions take a SQLAlchemy session first, commit their changes, and return
plain dicts (UUIDs as ``uuid.UUID``, timestamps as aware ``datetime``).
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main import schemas
from hominy.main.models import Element, Note


class NotFoundError(LookupError):
    """No record with the given UUID or id."""


class InvalidReferenceError(ValueError):
    """A referenced UUID doesn't exist or points to the wrong type."""


@dataclass
class Resource:
    """How one Element subclass is created, read and updated.

    ``refs`` maps an input field holding one UUID to
    ``(relationship attribute, target model)``; ``list_refs`` does the same for
    fields holding a list of UUIDs.
    """

    model: type[Element]
    schema_in: type[BaseModel]
    schema_read: type[BaseModel]
    refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    list_refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)

    def as_dict(self, obj: Element) -> dict[str, Any]:
        return self.schema_read.model_validate(obj).model_dump()


def get_element[T: Element](session: Session, model: type[T], uuid: UUID | str) -> T:
    """Load an element (as an ORM object) by UUID, or raise NotFoundError."""
    uuid = UUID(str(uuid))
    obj = session.scalar(select(model).where(model.uuid == uuid))
    if obj is None:
        raise NotFoundError(f"{model.__name__} {uuid} not found")
    return obj


def _get_ref[T: Element](session: Session, model: type[T], uuid: UUID) -> T:
    try:
        return get_element(session, model, uuid)
    except NotFoundError as e:
        raise InvalidReferenceError(str(e)) from None


def _apply(session: Session, resource: Resource, obj: Element, values: dict):
    """Validate ``values`` and copy them onto ``obj``, resolving references."""
    data = resource.schema_in.model_validate(values).model_dump(exclude_unset=True)
    with session.no_autoflush:
        for key, value in data.items():
            if key in resource.refs:
                attr, target = resource.refs[key]
                ref = None if value is None else _get_ref(session, target, value)
                setattr(obj, attr, ref)
            elif key in resource.list_refs:
                attr, target = resource.list_refs[key]
                refs = [_get_ref(session, target, v) for v in value or []]
                setattr(obj, attr, refs)
            else:
                setattr(obj, key, value)


def create(session: Session, resource: Resource, values: dict) -> dict:
    obj = resource.model()
    _apply(session, resource, obj, values)
    session.add(obj)
    session.commit()
    return resource.as_dict(obj)


def request_one(session: Session, resource: Resource, uuid: UUID | str) -> dict:
    return resource.as_dict(get_element(session, resource.model, uuid))


def request_many(
    session: Session,
    resource: Resource,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """List elements of one type, optionally filtered by a name substring."""
    model = resource.model
    stmt = select(model).order_by(model.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(model.name.ilike(f"%{q}%"))
    return [resource.as_dict(obj) for obj in session.scalars(stmt)]


def update(
    session: Session, resource: Resource, uuid: UUID | str, values: dict
) -> dict:
    """Partial update: only the keys given in ``values`` are changed."""
    obj = get_element(session, resource.model, uuid)
    _apply(session, resource, obj, values)
    session.commit()
    return resource.as_dict(obj)


def delete(session: Session, resource: Resource, uuid: UUID | str) -> None:
    session.delete(get_element(session, resource.model, uuid))
    session.commit()
    session.expire_all()  # drop cached collections that held the deleted row


#
# Any element
#


def request_element(session: Session, uuid: UUID | str) -> dict:
    """Common fields of any element, whatever its type."""
    obj = get_element(session, Element, uuid)
    return schemas.ElementRead.model_validate(obj).model_dump()


#
# Note
#


def _note_dict(note: Note) -> dict:
    return schemas.NoteRead.model_validate(note).model_dump()


def _get_note(session: Session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise NotFoundError(f"Note {note_id} not found")
    return note


def create_note(session: Session, element_uuid: UUID | str, text: str) -> dict:
    note = get_element(session, Element, element_uuid).add_note(text)
    session.commit()
    return _note_dict(note)


def request_note(session: Session, note_id: int) -> dict:
    return _note_dict(_get_note(session, note_id))


def request_notes(session: Session, element_uuid: UUID | str) -> list[dict]:
    return [_note_dict(n) for n in get_element(session, Element, element_uuid).notes]


def update_note(session: Session, note_id: int, text: str) -> dict:
    note = _get_note(session, note_id)
    note.text = text
    session.commit()
    return _note_dict(note)


def delete_note(session: Session, note_id: int) -> None:
    session.delete(_get_note(session, note_id))
    session.commit()
    session.expire_all()  # drop cached collections that held the deleted row
