"""CRUD functions for Relationship."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element
from hominy.relationship import schemas
from hominy.relationship.models import Relationship


def _clean_kind(kind: str) -> str:
    return kind.strip().lower().replace(" ", "_")


def _prepare(obj: Relationship, data: dict) -> dict:
    if data.get("kind"):
        data["kind"] = _clean_kind(data["kind"])
    start = data.get("start_date", obj.start_date)
    end = data.get("end_date", obj.end_date)
    if start and end and end < start:
        raise base.InvalidValueError("end_date is before start_date")
    return data


RELATIONSHIP = base.Resource(
    Relationship,
    schemas.RelationshipIn,
    schemas.RelationshipRead,
    refs={
        "from_uuid": ("from_element", Element),
        "to_uuid": ("to_element", Element),
    },
    required=("from_uuid", "to_uuid", "kind"),
    prepare=_prepare,
)


def create_relationship(session: Session, **values) -> dict:
    """Link two elements, e.g. ``create_relationship(s, from_uuid=jd,
    to_uuid=acme, kind="works_for", start_date=date(2020, 1, 1))``.

    ``kind`` is lowercased with spaces turned into underscores.
    """
    return base.create(session, RELATIONSHIP, values)


def request_relationship(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, RELATIONSHIP, uuid)


def request_relationships(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    element_uuid: UUID | str | None = None,
    kind: str | None = None,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Relationships. ``element_uuid`` keeps those with that element at
    either end, ``kind`` filters by kind, ``q`` by a substring of the name,
    ``project_uuid`` keeps those between members of that Project."""
    stmt = select(Relationship).order_by(Relationship.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Relationship.name.ilike(f"%{q}%"))
    if kind:
        stmt = stmt.where(Relationship.kind == _clean_kind(kind))
    if element_uuid is not None:
        element = base.get_element(session, Element, element_uuid)
        stmt = stmt.where(
            (Relationship.from_id == element.id) | (Relationship.to_id == element.id)
        )
    if project_uuid is not None:
        stmt = stmt.where(base.in_project(session, Relationship, project_uuid))
    return [RELATIONSHIP.as_dict(obj) for obj in session.scalars(stmt)]


def update_relationship(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Relationship."""
    return base.update(session, RELATIONSHIP, uuid, values)


def delete_relationship(session: Session, uuid: UUID | str) -> None:
    base.delete(session, RELATIONSHIP, uuid)


def request_relationship_kinds(session: Session) -> list[str]:
    """Every relationship kind in use, sorted."""
    return list(
        session.scalars(
            select(Relationship.kind).distinct().order_by(Relationship.kind)
        )
    )
