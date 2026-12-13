"""CRUD functions for Identifier."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.identifier import schemas
from hominy.identifier.models import Identifier, normalize
from hominy.main import api as base
from hominy.main.models import Element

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


IDENTIFIER = base.Resource(
    Identifier,
    schemas.IdentifierIn,
    schemas.IdentifierRead,
    required=("kind", "value"),
    prepare=_normalize,
)


def create_identifier(session: Session, **values) -> dict:
    """Create an Identifier, e.g. ``create_identifier(s, kind="email",
    value="jd@example.com", project_uuids=[case])``. The value is normalized.

    This always makes a new node, even if another one has the same value:
    different people don't share an identifier node unless there's evidence
    they share it on purpose. ``request_same_value`` lists the others, as
    candidates for merging; ``find_or_create_identifier`` reuses the node an
    owner already has.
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


def request_same_value(
    session: Session, uuid: UUID | str, project_uuid: UUID | str | None = None
) -> list[dict]:
    """Other Identifiers with the same kind and normalized value as this one,
    in a project it's in (or only in ``project_uuid``): candidates for
    merging, since the same email or username often means the same person.
    """
    from hominy.project.models import Project
    from hominy.project.models import project_element as pe

    identifier = base.get_element(session, Identifier, uuid)
    if project_uuid is not None:
        project_ids = [base.get_element(session, Project, project_uuid).id]
    else:
        project_ids = [p.id for p in identifier.projects]
    stmt = (
        select(Identifier)
        .where(
            Identifier.kind == identifier.kind,
            Identifier.value == identifier.value,
            Identifier.id != identifier.id,
            Identifier.id.in_(
                select(pe.c.element_id).where(pe.c.project_id.in_(project_ids))
            ),
        )
        .order_by(Identifier.id)
    )
    return [IDENTIFIER.as_dict(obj) for obj in session.scalars(stmt)]


def owners_of(session: Session, identifier: Identifier) -> list[Element]:
    """The elements that hold ``identifier``: those linked to it by a
    Relationship (person "uses" email...) and its accounts' owners."""
    from hominy.relationship.models import Relationship

    rels = session.scalars(
        select(Relationship).where(
            (Relationship.from_id == identifier.id)
            | (Relationship.to_id == identifier.id)
        )
    )
    owners = [
        rel.to_element if rel.from_id == identifier.id else rel.from_element
        for rel in rels
    ]
    for account in identifier.accounts:
        owners += [o for o in (account.person, account.organization) if o]
    return list(dict.fromkeys(owners))


def request_holders(session: Session, uuid: UUID | str) -> list[UUID]:
    """UUIDs of the elements holding an Identifier (see ``owners_of``)."""
    identifier = base.get_element(session, Identifier, uuid)
    return [owner.uuid for owner in owners_of(session, identifier)]


def _held_by(session: Session, identifier: Identifier, owner: Element) -> bool:
    """Whether ``owner`` (a person, organization or account) already holds
    ``identifier``."""
    return owner in owners_of(session, identifier) or owner in identifier.accounts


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
    session: Session,
    kind: str,
    value: str,
    projects: list,
    owner: Element | None = None,
    shared: bool = False,
) -> Identifier:
    """The Identifier for ``(kind, value)`` to use for ``owner`` (an ORM
    person, organization or account), or a new one in all of ``projects``
    (ORM Project objects; added to the session and flushed, not committed).
    Returns the ORM object.

    An existing node in one of ``projects`` is reused only if ``owner``
    already holds it, or with ``shared=True`` (when there's evidence several
    owners share the identifier, e.g. people running one Twitter account).
    Otherwise people with the same email or username get separate nodes;
    ``request_same_value`` finds them.
    """
    from hominy.project.models import project_element as pe

    norm_kind, norm_value = normalize(kind, value)
    if shared or (owner is not None and owner.id is not None):
        candidates = session.scalars(
            select(Identifier)
            .where(
                Identifier.kind == norm_kind,
                Identifier.value == norm_value,
                Identifier.id.in_(
                    select(pe.c.element_id).where(
                        pe.c.project_id.in_([p.id for p in projects])
                    )
                ),
            )
            .order_by(Identifier.id)
        ).all()
        for identifier in candidates:
            if shared or _held_by(session, identifier, owner):
                return identifier
    identifier = Identifier(
        kind=norm_kind, value=norm_value, name=norm_value, projects=list(projects)
    )
    session.add(identifier)
    session.flush()
    return identifier
