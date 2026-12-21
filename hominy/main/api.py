"""Python CRUD layer shared by all element types, plus notes.

Each entity package's ``api.py`` builds its ``create_*``/``request_*``/
``update_*``/``delete_*`` functions on the helpers here. Server-side scripts
and the web routes both go through these functions:

    from hominy.main.db import SessionLocal
    from hominy.person.api import create_person, request_people
    from hominy.project.api import create_project

    with SessionLocal() as session:
        case = create_project(session, name="case")
        create_person(session, name="jd", project_uuids=[case["uuid"]])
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


class ProjectRuleError(InvalidValueError):
    """The change would break a project rule: every element (other than
    projects and relationships) belongs to at least one project, and linked
    elements share a project."""


#: Element types that are never project members: projects contain elements,
#: and relationships belong to the projects their two ends share.
NOT_MEMBERS = ("project", "relationship")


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

    Every type except Project and Relationship also takes ``project_uuids``:
    the projects the element belongs to. At least one is required on create.
    """

    model: type[Element]
    schema_in: type[BaseModel]
    schema_read: type[BaseModel]
    refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    list_refs: dict[str, tuple[str, type[Element]]] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    prepare: Callable[[Element, dict], dict] | None = None
    #: Extra checks once the change is flushed, before commit (e.g. no
    #: duplicate identifier in the same project). Raise to roll back.
    check: Callable[[Session, Element], None] | None = None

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
            if key == "project_uuids":
                _set_projects(session, obj, value)
            elif key in resource.refs:
                attr, target = resource.refs[key]
                ref = None if value is None else _get_ref(session, target, value)
                setattr(obj, attr, ref)
            elif key in resource.list_refs:
                attr, target = resource.list_refs[key]
                refs = [_get_ref(session, target, v) for v in value or []]
                setattr(obj, attr, refs)
            else:
                setattr(obj, key, value)


def _set_projects(session: Session, obj: Element, uuids) -> None:
    from hominy.project.models import Project

    if type(obj).__mapper__.polymorphic_identity in NOT_MEMBERS:
        if uuids:
            raise ProjectRuleError(
                f"a {type(obj).__name__.lower()} can't be a project member"
            )
        return
    obj.projects = [_get_ref(session, Project, u) for u in dict.fromkeys(uuids or [])]


def _members_of(obj: Element) -> list[Element]:
    return list(getattr(obj, "elements", [])) if obj.type == "project" else []


def _check(session: Session, resource: Resource | None, *elements: Element) -> None:
    """Flush, then check the project rules (and ``resource.check``) for the
    given elements."""
    session.flush()
    check_project_rules(session, elements)
    if resource is not None and resource.check is not None:
        for element in elements:
            resource.check(session, element)


def save(session: Session, resource: Resource | None, *elements: Element) -> None:
    """Flush, check the project rules (and ``resource.check``) for the
    given elements, then commit. Any failure rolls the change back."""
    try:
        _check(session, resource, *elements)
    except Exception:
        session.rollback()
        raise
    commit(session)


def stage(session: Session, resource: Resource, values: dict) -> Element:
    """``create`` without the commit: the new element is validated, added,
    flushed and checked, so several changes can be committed (or rolled
    back) together. On an error the caller rolls back."""
    obj = resource.model()
    _apply(session, resource, obj, values, creating=True)
    session.add(obj)
    _check(session, resource, obj, *_members_of(obj))
    return obj


def stage_update(
    session: Session, resource: Resource, obj: Element, values: dict
) -> Element:
    """``update`` of an ORM element without the commit (see ``stage``)."""
    before = _members_of(obj)
    _apply(session, resource, obj, values)
    _check(session, resource, obj, *before, *_members_of(obj))
    return obj


def create(session: Session, resource: Resource, values: dict) -> dict:
    obj = resource.model()
    try:
        _apply(session, resource, obj, values, creating=True)
    except Exception:
        session.rollback()
        raise
    session.add(obj)
    save(session, resource, obj, *_members_of(obj))
    return resource.as_dict(obj)


def request_one(session: Session, resource: Resource, uuid: UUID | str) -> dict:
    return resource.as_dict(get_element(session, resource.model, uuid))


def in_project(session: Session, model, project_uuid: UUID | str):
    """A where-clause keeping elements of ``model`` that are in the Project:
    its members, or for relationships, those with both ends members."""
    from hominy.project.models import Project, project_element
    from hominy.relationship.models import Relationship

    project = get_element(session, Project, project_uuid)
    members = select(project_element.c.element_id).where(
        project_element.c.project_id == project.id
    )
    if model is Relationship:
        return Relationship.from_id.in_(members) & Relationship.to_id.in_(members)
    return model.id.in_(members)


def request_many(
    session: Session,
    resource: Resource,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List elements of one type, optionally filtered by a name substring
    and to one Project."""
    model = resource.model
    stmt = select(model).order_by(model.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(model.name.ilike(f"%{q}%"))
    if project_uuid is not None:
        stmt = stmt.where(in_project(session, model, project_uuid))
    return [resource.as_dict(obj) for obj in session.scalars(stmt)]


def update(
    session: Session, resource: Resource, uuid: UUID | str, values: dict
) -> dict:
    """Partial update: only the keys given in ``values`` are changed."""
    obj = get_element(session, resource.model, uuid)
    before = _members_of(obj)
    try:
        _apply(session, resource, obj, values)
    except Exception:
        session.rollback()
        raise
    save(session, resource, obj, *before, *_members_of(obj))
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


def count_elements(
    session: Session, project_uuid: UUID | str | None = None
) -> dict[str, int]:
    """Number of elements of each type, e.g. ``{"person": 3, "place": 1}``.
    With ``project_uuid``, those in that Project (and the relationships
    between them)."""
    from hominy.relationship.models import Relationship

    stmt = select(Element.type, func.count()).group_by(Element.type)
    if project_uuid is None:
        return dict(session.execute(stmt).all())
    counts = dict(
        session.execute(stmt.where(in_project(session, Element, project_uuid))).all()
    )
    relationships = session.scalar(
        select(func.count())
        .select_from(Relationship)
        .where(in_project(session, Relationship, project_uuid))
    )
    if relationships:
        counts["relationship"] = relationships
    return counts


def link_rows(session: Session, ids: Iterable[int] | None = None) -> list[tuple]:
    """Links between elements, as ``(from_id, to_id, kind, relationship_id)``
    rows: every Relationship (``relationship_id`` set), plus the direct links
    (account to its platform, username and owner, where the platform and
    owner may be Unknowns; platform to organization; organization to its
    webpages; data file to elements), which have ``relationship_id`` None.
    With ``ids``, only links touching those element ids. Project membership
    isn't a link."""
    from hominy.datafile.models import datafile_element
    from hominy.organization.models import Organization
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account, Platform

    rel = Relationship.__table__
    acc = Account.__table__
    plat = Platform.__table__
    org = Organization.__table__
    df = datafile_element
    ids = None if ids is None else list(ids)

    def touching(a, b):
        return [] if ids is None else [a.in_(ids) | b.in_(ids)]

    rows = [
        tuple(row)
        for row in session.execute(
            select(rel.c.from_id, rel.c.to_id, rel.c.kind, rel.c.id).where(
                *touching(rel.c.from_id, rel.c.to_id)
            )
        )
    ]
    relationship_ids = select(rel.c.id)
    # (from column, to column, kind) for each direct link
    direct = [
        (acc.c.person_id, acc.c.id, "has_account"),
        (acc.c.organization_id, acc.c.id, "has_account"),
        (acc.c.unknown_owner_id, acc.c.id, "has_account"),
        (acc.c.id, acc.c.platform_id, "on"),
        (acc.c.id, acc.c.unknown_platform_id, "on"),
        (acc.c.id, acc.c.identifier_id, "username"),
        (plat.c.id, plat.c.organization_id, "run_by"),
        (org.c.id, org.c.webpage_id, "website"),
        (org.c.id, org.c.user_webpage_id, "user_pages"),
        (df.c.datafile_id, df.c.element_id, "about"),
    ]
    for src, dst, kind in direct:
        stmt = select(src, dst).where(
            src.is_not(None),
            dst.is_not(None),
            src.not_in(relationship_ids),
            dst.not_in(relationship_ids),
            *touching(src, dst),
        )
        rows += [(a, b, kind, None) for a, b in session.execute(stmt)]
    return rows


def _project_ids(session: Session, ids: Iterable[int]) -> dict[int, set[int]]:
    from hominy.project.models import project_element as pe

    found: dict[int, set[int]] = {i: set() for i in ids}
    stmt = select(pe.c.element_id, pe.c.project_id).where(
        pe.c.element_id.in_(list(found))
    )
    for element_id, project_id in session.execute(stmt):
        found[element_id].add(project_id)
    return found


def _rule_violations(session: Session, ids: list[int] | None) -> list[str]:
    """Readable descriptions of broken project rules for those element ids
    (all elements if None)."""
    from hominy.relationship.models import Relationship

    stmt = select(Element.id, Element.type, Element.name)
    if ids is not None:
        stmt = stmt.where(Element.id.in_(ids))
    info = {i: (t, n) for i, t, n in session.execute(stmt)}

    def label(i):
        t, n = (
            info.get(i)
            or session.execute(
                select(Element.type, Element.name).where(Element.id == i)
            ).one()
        )
        return f"{t} {n!r}" if n else f"{t} #{i}"

    problems = []
    members = [i for i, (t, _n) in info.items() if t not in NOT_MEMBERS]
    rows = link_rows(session, None if ids is None else list(info))
    # The ends of relationships being checked count too.
    rel_ids = [i for i, (t, _n) in info.items() if t == "relationship"]
    if rel_ids:
        rel = Relationship.__table__
        rows += [
            tuple(r)
            for r in session.execute(
                select(rel.c.from_id, rel.c.to_id, rel.c.kind, rel.c.id).where(
                    rel.c.id.in_(rel_ids)
                )
            )
        ]
    involved = set(members) | {x for a, b, _k, _r in rows for x in (a, b)}
    projects = _project_ids(session, involved)
    for i in members:
        if not projects[i]:
            problems.append(f"{label(i)} isn't in any project")
    seen = set()
    for a, b, kind, rel_id in rows:
        key = (a, b, kind, rel_id)
        if key in seen:
            continue
        seen.add(key)
        if projects.get(a) and projects.get(b) and not projects[a] & projects[b]:
            problems.append(
                f"{label(a)} and {label(b)} are linked ({kind}) but share no project"
            )
    return problems


def check_project_rules(session: Session, elements: Iterable[Element]) -> None:
    """Raise ProjectRuleError if any of these (flushed) elements breaks a
    project rule: a non-project, non-relationship element must be in a
    project, and anything linked to it must share one of its projects."""
    ids = list(dict.fromkeys(e.id for e in elements if e is not None))
    if not ids:
        return
    problems = _rule_violations(session, ids)
    if problems:
        raise ProjectRuleError("; ".join(problems))


def find_project_rule_violations(session: Session) -> list[str]:
    """Every broken project rule in the database, as readable text (empty if
    all is well). Useful after upgrading an old database."""
    return _rule_violations(session, None)


def request_graph(
    session: Session,
    uuid: UUID | str,
    depth: int = 1,
    max_nodes: int = 300,
    project_uuid: UUID | str | None = None,
) -> dict:
    """The neighbourhood of an element, as nodes and edges.

    Follows relationships and the direct links between elements (see
    ``link_rows``) out to ``depth`` steps. Relationships are edges and
    projects are containers, so neither is ever a node: the graph of a
    relationship is centered on its ``from`` element, and the graph of a
    project is all of its members and the links between them.

    A graph stays inside one project (only its members are shown):
    ``project_uuid``, which the center must belong to, or by default the
    center's first project. The graph of a project is that project.

    Returns ``{"center": uuid, "project": uuid or None, "nodes": [...],
    "edges": [...], "truncated": bool}``. Each node has ``uuid``, ``type``,
    ``name`` and ``depth`` (steps from the center; 0 for every member of a
    project graph); each edge has ``source`` and ``target`` (UUIDs),
    ``undirected`` (a relationship whose kind has no direction),
    ``kind``, and ``uuid`` (the Relationship's, or None for a direct link).
    Expansion stops once ``max_nodes`` is reached.
    """
    from hominy.project.models import Project, project_element
    from hominy.relationship.models import Relationship, undirected_kinds

    center = get_element(session, Element, uuid)
    if isinstance(center, Relationship):
        center = center.from_element
    if isinstance(center, Project):
        project = center
    elif project_uuid is not None:
        project = get_element(session, Project, project_uuid)
        if project not in center.projects:
            raise InvalidValueError(
                f"{center.type} {center.name!r} isn't in project {project.name!r}"
            )
    else:
        project = center.projects[0] if center.projects else None

    allowed = None
    if project is not None:
        allowed = set(
            session.scalars(
                select(project_element.c.element_id).where(
                    project_element.c.project_id == project.id
                )
            )
        )

    if isinstance(center, Project):
        start = sorted(allowed)[:max_nodes]
        depths = dict.fromkeys(start, 0)
        truncated = len(allowed) > max_nodes
        depth = 1  # just collect the links between members
    else:
        depths = {center.id: 0}
        truncated = False
    frontier = set(depths)
    edges: dict[tuple, tuple] = {}
    for step in range(1, max(depth, 0) + 1):
        if not frontier:
            break
        next_frontier = set()
        for row in link_rows(session, frontier):
            a, b = row[0], row[1]
            if allowed is not None and not (a in allowed and b in allowed):
                continue
            for node in (a, b):
                if node not in depths:
                    if len(depths) >= max_nodes or isinstance(center, Project):
                        truncated = truncated or not isinstance(center, Project)
                        continue
                    depths[node] = step
                    next_frontier.add(node)
            if a in depths and b in depths:
                edges[row] = row
        frontier = next_frontier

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
    undirected = undirected_kinds(session)
    return {
        "center": center.uuid,
        "project": project.uuid if project is not None else None,
        "nodes": nodes,
        "edges": [
            {
                "source": objs[a].uuid,
                "target": objs[b].uuid,
                "kind": kind,
                "uuid": rel_uuids.get(rel_id),
                "undirected": rel_id is not None and kind in undirected,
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


def stage_source(session: Session, element: Element, values: dict) -> Source:
    """Add a Source (``SourceIn`` fields) to an ORM element and flush, without
    committing (see ``stage``)."""
    source = Source()
    _apply_source(session, source, values)
    element.sources.append(source)
    session.flush()
    return source


def create_source(session: Session, element_uuid: UUID | str, **values) -> dict:
    """Record where a fact about an element (or relationship) came from.

    Keyword arguments are the fields of ``SourceIn``: ``url``,
    ``retrieved_at`` (aware datetime), ``confidence`` (0 to 1),
    ``datafile_uuid``, ``description``, ``quote`` (the exact supporting
    text) and ``method`` (how it was obtained, e.g. ``manual``).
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
