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

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select, union
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hominy.main import schemas
from hominy.main.models import Element, Note, Source


class NotFoundError(LookupError):
    """No record with the given UUID or id."""


class InvalidReferenceError(ValueError):
    """A referenced UUID doesn't exist or points to the wrong type."""


class DuplicateError(ValueError):
    """The record would duplicate a unique one (e.g. the same identifier)."""


class InvalidValueError(ValueError):
    """A value is not allowed (e.g. an end date before the start date)."""


class MissingFieldError(InvalidValueError):
    """A field required to create a record wasn't given."""


def commit(session: Session) -> None:
    """Commit, turning unique-constraint violations into DuplicateError."""
    try:
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from None


@dataclass
class Resource:
    """How one Element subclass is created, read and updated.

    ``refs`` maps an input field holding one UUID to
    ``(relationship attribute, target model)``; ``list_refs`` does the same for
    fields holding a list of UUIDs. ``required`` names fields that must be
    given (and not None) on create. ``prepare`` may rewrite validated values
    before they are applied (e.g. to normalize them).
    """

    model: type[Element]
    schema_in: type[BaseModel]
    schema_read: type[BaseModel]
    refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    list_refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    prepare: Callable[[Element, dict], dict] | None = None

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


def _apply(
    session: Session,
    resource: Resource,
    obj: Element,
    values: dict,
    creating: bool = False,
):
    """Validate ``values`` and copy them onto ``obj``, resolving references."""
    data = resource.schema_in.model_validate(values).model_dump(exclude_unset=True)
    if creating:
        missing = [k for k in resource.required if data.get(k) is None]
        if missing:
            raise MissingFieldError(
                f"{resource.model.__name__} needs {', '.join(missing)}"
            )
    else:
        cleared = [k for k in resource.required if k in data and data[k] is None]
        if cleared:
            raise MissingFieldError(f"{', '.join(cleared)} can't be null")
    if resource.prepare:
        data = resource.prepare(obj, data)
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
    _apply(session, resource, obj, values, creating=True)
    session.add(obj)
    commit(session)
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
    commit(session)
    return resource.as_dict(obj)


def delete(session: Session, resource: Resource, uuid: UUID | str) -> None:
    session.delete(get_element(session, resource.model, uuid))
    session.commit()
    session.expire_all()  # drop cached collections that held the deleted row


#
# Any element
#


def _element_dict(obj: Element) -> dict:
    return schemas.ElementRead.model_validate(obj).model_dump()


def request_element(session: Session, uuid: UUID | str) -> dict:
    """Common fields of any element, whatever its type."""
    return _element_dict(get_element(session, Element, uuid))


def request_elements(
    session: Session,
    q: str | None = None,
    type: str | None = None,
    project_uuid: UUID | str | None = None,
    identifier: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """Search all elements; every filter given must match.

    - ``q``: substring of the name
    - ``type``: element type, e.g. ``"person"`` or ``"account"``
    - ``project_uuid``: only members of this Project
    - ``identifier``: substring of an identifier's value. Matches the
      identifiers themselves, accounts using them, the people and
      organizations owning those accounts, and anything linked to a matching
      identifier by a Relationship.
    """
    # Imported here: these packages build on hominy.main.
    from hominy.identifier.models import Identifier
    from hominy.project.models import Project, project_element
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account

    stmt = select(Element).order_by(Element.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Element.name.ilike(f"%{q}%"))
    if type:
        stmt = stmt.where(Element.type == type)
    if project_uuid is not None:
        project = get_element(session, Project, project_uuid)
        members = select(project_element.c.element_id).where(
            project_element.c.project_id == project.id
        )
        stmt = stmt.where(Element.id.in_(members))
    if identifier:
        matches = select(Identifier.id).where(Identifier.value.ilike(f"%{identifier}%"))
        accounts = Account.__table__
        rel = Relationship.__table__
        ids = union(
            matches,
            select(accounts.c.id).where(accounts.c.identifier_id.in_(matches)),
            select(accounts.c.person_id).where(accounts.c.identifier_id.in_(matches)),
            select(accounts.c.organization_id).where(
                accounts.c.identifier_id.in_(matches)
            ),
            select(rel.c.from_id).where(rel.c.to_id.in_(matches)),
            select(rel.c.to_id).where(rel.c.from_id.in_(matches)),
        )
        stmt = stmt.where(Element.id.in_(select(ids.subquery())))
    return [_element_dict(obj) for obj in session.scalars(stmt)]


def request_elements_by_uuid(
    session: Session, uuids: Iterable[UUID | str]
) -> dict[UUID, dict]:
    """Common fields of several elements at once, keyed by UUID. Unknown
    UUIDs are left out."""
    wanted = {UUID(str(u)) for u in uuids if u}
    if not wanted:
        return {}
    stmt = select(Element).where(Element.uuid.in_(wanted))
    return {obj.uuid: _element_dict(obj) for obj in session.scalars(stmt)}


def count_elements(session: Session) -> dict[str, int]:
    """Number of elements of each type, e.g. ``{"person": 3, "place": 1}``."""
    stmt = select(Element.type, func.count()).group_by(Element.type)
    return dict(session.execute(stmt).all())


def request_graph(
    session: Session,
    uuid: UUID | str,
    depth: int = 1,
    max_nodes: int = 300,
) -> dict:
    """The neighbourhood of an element, as nodes and edges.

    Follows relationships and the direct links between elements (account to
    platform, identifier, person and organization; platform to organization;
    organization to its webpages; project to members; data file to elements)
    out to ``depth`` steps. Relationships are edges, never nodes; asking for
    the graph of a relationship centers it on its ``from`` element.

    Returns ``{"center": uuid, "nodes": [...], "edges": [...],
    "truncated": bool}``. Each node has ``uuid``, ``type``, ``name`` and
    ``depth`` (steps from the center); each edge has ``source`` and
    ``target`` (UUIDs), ``kind``, and ``uuid`` (the Relationship's, or None
    for a direct link). Expansion stops once ``max_nodes`` is reached.
    """
    from hominy.datafile.models import datafile_element
    from hominy.organization.models import Organization
    from hominy.project.models import project_element
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account, Platform

    center = get_element(session, Element, uuid)
    if isinstance(center, Relationship):
        center = center.from_element

    rel = Relationship.__table__
    acc = Account.__table__
    plat = Platform.__table__
    org = Organization.__table__
    proj = project_element
    df = datafile_element
    relationship_ids = select(rel.c.id)

    # (from column, to column, kind) for each direct link
    links = [
        (acc.c.person_id, acc.c.id, "has_account"),
        (acc.c.organization_id, acc.c.id, "has_account"),
        (acc.c.id, acc.c.platform_id, "on"),
        (acc.c.id, acc.c.identifier_id, "username"),
        (plat.c.id, plat.c.organization_id, "run_by"),
        (org.c.id, org.c.webpage_id, "website"),
        (org.c.id, org.c.user_webpage_id, "user_pages"),
        (proj.c.project_id, proj.c.element_id, "includes"),
        (df.c.datafile_id, df.c.element_id, "about"),
    ]

    depths = {center.id: 0}
    edges: dict[tuple, tuple] = {}
    frontier = {center.id}
    truncated = False
    for step in range(1, max(depth, 0) + 1):
        if not frontier:
            break
        found: list[tuple] = []
        for row in session.execute(
            select(rel.c.from_id, rel.c.to_id, rel.c.kind, rel.c.id).where(
                rel.c.from_id.in_(frontier) | rel.c.to_id.in_(frontier)
            )
        ):
            found.append(tuple(row))
        for src, dst, kind in links:
            stmt = select(src, dst).where(
                src.is_not(None),
                dst.is_not(None),
                src.in_(frontier) | dst.in_(frontier),
                src.not_in(relationship_ids),
                dst.not_in(relationship_ids),
            )
            for a, b in session.execute(stmt):
                found.append((a, b, kind, None))
        next_frontier = set()
        for a, b, kind, rel_id in found:
            for node in (a, b):
                if node not in depths:
                    if len(depths) >= max_nodes:
                        truncated = True
                        break
                    depths[node] = step
                    next_frontier.add(node)
            if a in depths and b in depths:
                edges[(a, b, kind, rel_id)] = (a, b, kind, rel_id)
        frontier = next_frontier
        if truncated:
            break

    objs = {
        obj.id: obj
        for obj in session.scalars(select(Element).where(Element.id.in_(depths)))
    }
    rel_uuids = dict(
        session.execute(
            select(Element.id, Element.uuid).where(
                Element.id.in_([e[3] for e in edges.values() if e[3] is not None])
            )
        ).all()
    )
    nodes = [
        {
            "uuid": objs[i].uuid,
            "type": objs[i].type,
            "name": objs[i].name,
            "depth": d,
        }
        for i, d in sorted(depths.items(), key=lambda item: (item[1], item[0]))
    ]
    return {
        "center": center.uuid,
        "nodes": nodes,
        "edges": [
            {
                "source": objs[a].uuid,
                "target": objs[b].uuid,
                "kind": kind,
                "uuid": rel_uuids.get(rel_id),
            }
            for a, b, kind, rel_id in edges.values()
        ],
        "truncated": truncated,
    }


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


#
# Source (provenance)
#


def _source_dict(source: Source) -> dict:
    return schemas.SourceRead.model_validate(source).model_dump()


def _get_source(session: Session, source_id: int) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise NotFoundError(f"Source {source_id} not found")
    return source


def _apply_source(session: Session, source: Source, values: dict) -> None:
    from hominy.datafile.models import DataFile

    data = schemas.SourceIn.model_validate(values).model_dump(exclude_unset=True)
    if "datafile_uuid" in data:
        uuid = data.pop("datafile_uuid")
        source.datafile = None if uuid is None else _get_ref(session, DataFile, uuid)
    for key, value in data.items():
        setattr(source, key, value)


def create_source(session: Session, element_uuid: UUID | str, **values) -> dict:
    """Record where a fact about an element (or relationship) came from.

    Keyword arguments are the fields of ``SourceIn``: ``url``,
    ``retrieved_at`` (aware datetime), ``confidence`` (0 to 1),
    ``datafile_uuid`` and ``description``.
    """
    element = get_element(session, Element, element_uuid)
    source = Source()
    _apply_source(session, source, values)
    element.sources.append(source)
    session.commit()
    return _source_dict(source)


def request_source(session: Session, source_id: int) -> dict:
    return _source_dict(_get_source(session, source_id))


def request_sources(session: Session, element_uuid: UUID | str) -> list[dict]:
    element = get_element(session, Element, element_uuid)
    return [_source_dict(s) for s in element.sources]


def update_source(session: Session, source_id: int, **values) -> dict:
    source = _get_source(session, source_id)
    _apply_source(session, source, values)
    session.commit()
    return _source_dict(source)


def delete_source(session: Session, source_id: int) -> None:
    session.delete(_get_source(session, source_id))
    session.commit()
    session.expire_all()  # drop cached collections that held the deleted row
