"""CRUD functions for Identifier."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.identifier import schemas
from hominy.identifier.models import Identifier, normalize
from hominy.main import api as base

#
# Identifier
#


def _normalize(obj: Identifier, data: dict) -> dict:
    """Normalize kind/value; name defaults to the value."""
    if "kind" in data or "value" in data:
        kind, value = normalize(
            data.get("kind", obj.kind), data.get("value", obj.value)
        )
        if obj.name in (None, obj.value) and "name" not in data:
            data["name"] = value
        data["kind"], data["value"] = kind, value
    return data


def _same_in_project(session: Session, obj: Identifier) -> None:
    """An identifier is stored once per project."""
    from hominy.project.models import project_element as pe

    projects = select(pe.c.project_id).where(pe.c.element_id == obj.id)
    others = select(pe.c.element_id).where(pe.c.project_id.in_(projects))
    dup = session.scalar(
        select(Identifier.id).where(
            Identifier.kind == obj.kind,
            Identifier.value == obj.value,
            Identifier.id != obj.id,
            Identifier.id.in_(others),
        )
    )
    if dup is not None:
        raise base.DuplicateError(
            f"{obj.kind} {obj.value!r} is already in this project"
        )


IDENTIFIER = base.Resource(
    Identifier,
    schemas.IdentifierIn,
    schemas.IdentifierRead,
    required=("kind", "value"),
    prepare=_normalize,
    check=_same_in_project,
)


def create_identifier(session: Session, **values) -> dict:
    """Create an Identifier, e.g. ``create_identifier(s, kind="email",
    value="jd@example.com", project_uuids=[case])``. The value is normalized;
    the same identifier already in one of those projects raises
    ``DuplicateError`` (see ``find_or_create_identifier``).
    """
    return base.create(session, IDENTIFIER, values)


def request_identifier(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, IDENTIFIER, uuid)


def request_identifiers(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    kind: str | None = None,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Identifiers; ``q`` filters by a substring of the value (or name),
    ``kind`` by kind, ``project_uuid`` keeps that Project's."""
    stmt = select(Identifier).order_by(Identifier.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(
            Identifier.value.ilike(f"%{q}%") | Identifier.name.ilike(f"%{q}%")
        )
    if kind:
        stmt = stmt.where(Identifier.kind == kind.strip().lower())
    if project_uuid is not None:
        stmt = stmt.where(base.in_project(session, Identifier, project_uuid))
    return [IDENTIFIER.as_dict(obj) for obj in session.scalars(stmt)]


def update_identifier(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of an Identifier."""
    return base.update(session, IDENTIFIER, uuid, values)


def delete_identifier(session: Session, uuid: UUID | str) -> None:
    base.delete(session, IDENTIFIER, uuid)


def lookup_identifier(
    session: Session, kind: str, value: str, project_uuid: UUID | str | None = None
) -> Identifier | None:
    """The Identifier for ``(kind, value)`` after normalization, or None.
    With ``project_uuid``, only one in that project."""
    from hominy.project.models import Project
    from hominy.project.models import project_element as pe

    kind, value = normalize(kind, value)
    stmt = select(Identifier).where(Identifier.kind == kind, Identifier.value == value)
    if project_uuid is not None:
        project = base.get_element(session, Project, project_uuid)
        stmt = stmt.where(
            Identifier.id.in_(
                select(pe.c.element_id).where(pe.c.project_id == project.id)
            )
        )
    return session.scalars(stmt.order_by(Identifier.id)).first()


def find_or_create_identifier(
    session: Session, kind: str, value: str, projects: list
) -> Identifier:
    """The Identifier for ``(kind, value)`` in the first of ``projects`` (ORM
    Project objects) that has one, or a new one in all of them (added to the
    session and flushed, not committed). Returns the ORM object."""
    for project in projects:
        identifier = lookup_identifier(session, kind, value, project.uuid)
        if identifier is not None:
            return identifier
    kind, value = normalize(kind, value)
    identifier = Identifier(kind=kind, value=value, name=value, projects=list(projects))
    session.add(identifier)
    session.flush()
    return identifier
