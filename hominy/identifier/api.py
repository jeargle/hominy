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
        owners += [
            o
            for o in (account.person, account.organization, account.unknown_owner)
            if o
        ]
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


#
# Aliases: "name" identifiers a person or organization uses
#

ALIAS_HOLDERS = ("person", "organization")


def _holder(session: Session, uuid: UUID | str) -> Element:
    element = base.get_element(session, Element, uuid)
    if element.type not in ALIAS_HOLDERS:
        raise base.InvalidValueError(
            f"only a person or organization has aliases, not a {element.type}"
        )
    return element


def _alias_links(session: Session, holder: Element):
    from hominy.relationship.models import Relationship

    return session.scalars(
        select(Relationship)
        .where(
            Relationship.from_id == holder.id,
            Relationship.kind == "uses",
            Relationship.to_id.in_(
                select(Identifier.id).where(Identifier.kind == "name")
            ),
        )
        .order_by(Relationship.id)
    ).all()


def request_aliases(session: Session, uuid: UUID | str) -> list[dict]:
    """The ``name`` Identifiers a person or organization ``uses``."""
    holder = _holder(session, uuid)
    aliases = dict.fromkeys(rel.to_element for rel in _alias_links(session, holder))
    return [IDENTIFIER.as_dict(alias) for alias in aliases]


def add_alias(session: Session, uuid: UUID | str, name: str) -> dict:
    """Give a person or organization another name: a ``name`` Identifier in
    its projects, linked to it with ``uses``. Adding a name it already has
    changes nothing. Returns the Identifier."""
    holder = _holder(session, uuid)
    try:
        alias = stage_alias(session, holder, name)
    except Exception:
        session.rollback()
        raise
    base.commit(session)
    return IDENTIFIER.as_dict(alias)


def stage_alias(session: Session, holder: Element, name: str) -> Identifier:
    """``add_alias`` for an ORM person or organization, without the commit
    (see ``hominy.main.api.stage``)."""
    from hominy.relationship.models import Relationship

    if holder.type not in ALIAS_HOLDERS:
        raise base.InvalidValueError(
            f"only a person or organization has aliases, not a {holder.type}"
        )
    if not name or not normalize("name", name)[1]:
        raise base.MissingFieldError("an alias needs a name")
    alias = find_or_create_identifier(
        session, "name", name, list(holder.projects), owner=holder
    )
    if alias not in {rel.to_element for rel in _alias_links(session, holder)}:
        session.add(Relationship(from_element=holder, to_element=alias, kind="uses"))
    base._check(session, None, alias)
    return alias


def remove_alias(session: Session, uuid: UUID | str, alias_uuid: UUID | str) -> None:
    """Stop a person or organization using a name. The ``name`` Identifier is
    deleted too unless something else still holds it."""
    holder = _holder(session, uuid)
    alias = base.get_element(session, Identifier, alias_uuid)
    links = [rel for rel in _alias_links(session, holder) if rel.to_id == alias.id]
    if not links:
        raise base.NotFoundError(f"{alias.value!r} isn't an alias of {holder.name!r}")
    for rel in links:
        session.delete(rel)
    session.flush()
    session.expire(alias)
    if not owners_of(session, alias) and not alias.accounts:
        session.delete(alias)
    session.commit()
    session.expire_all()


def request_name_list(session: Session, uuid: UUID | str) -> list[str]:
    """Every name of a person or organization: its name, full name (people)
    and aliases, without repeats. Text mining looks for these."""
    holder = _holder(session, uuid)
    names = [holder.name, getattr(holder, "fullname", None)]
    names += [alias["value"] for alias in request_aliases(session, uuid)]
    return list(dict.fromkeys(n for n in names if n))
