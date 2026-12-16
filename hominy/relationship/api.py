"""CRUD functions for Relationship, custom relationship kinds and
relationship classes."""

from dataclasses import replace
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from hominy.main import api as base
from hominy.main.models import Element
from hominy.relationship import schemas
from hominy.relationship.kinds import (
    KINDS,
    Kind,
    check_types,
    clean_kind,
    kind_error,
)
from hominy.relationship.models import (
    Relationship,
    RelationshipClass,
    RelationshipClassKind,
    RelationshipKind,
)


def _prepare(obj: Relationship, data: dict) -> dict:
    if data.get("kind"):
        data["kind"] = clean_kind(data["kind"])
    start = data.get("start_date", obj.start_date)
    end = data.get("end_date", obj.end_date)
    if start and end and end < start:
        raise base.InvalidValueError("end_date is before start_date")
    return data


def _check(session: Session, obj: Relationship) -> None:
    """Its kind must exist (built-in or custom) and allow the types at its
    two ends."""
    rule = request_kind_rule(session, obj.kind)
    error = kind_error(rule, obj.kind, obj.from_element.type, obj.to_element.type)
    if error:
        raise base.InvalidValueError(error)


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
    check=_check,
)
_UNCHECKED = replace(RELATIONSHIP, check=None)


def create_relationship(session: Session, **values) -> dict:
    """Link two elements, e.g. ``create_relationship(s, from_uuid=jd,
    to_uuid=acme, kind="works_for", start_date=date(2020, 1, 1))``.

    ``kind`` is lowercased with spaces turned into underscores. It must be
    a built-in kind (``hominy.relationship.kinds.KINDS``) or a custom one
    (``create_relationship_kind``) that allows the types of the two ends;
    otherwise InvalidValueError.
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
    rel_class: str | None = None,
) -> list[dict]:
    """List Relationships. ``element_uuid`` keeps those with that element at
    either end, ``kind`` filters by kind, ``rel_class`` by relationship class
    (any of its kinds), ``q`` by a substring of the name, ``project_uuid``
    keeps those between members of that Project."""
    stmt = select(Relationship).order_by(Relationship.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(Relationship.name.ilike(f"%{q}%"))
    if kind:
        stmt = stmt.where(Relationship.kind == clean_kind(kind))
    if rel_class:
        stmt = stmt.where(Relationship.kind.in_(class_kinds(session, rel_class)))
    if element_uuid is not None:
        element = base.get_element(session, Element, element_uuid)
        stmt = stmt.where(
            (Relationship.from_id == element.id) | (Relationship.to_id == element.id)
        )
    if project_uuid is not None:
        stmt = stmt.where(base.in_project(session, Relationship, project_uuid))
    return [RELATIONSHIP.as_dict(obj) for obj in session.scalars(stmt)]


def update_relationship(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Relationship. Changing its kind or
    an end checks the kind against the end types, as on create; other
    changes (dates, name...) don't, so older relationships stay editable."""
    if values.keys() & {"kind", "from_uuid", "to_uuid"}:
        return base.update(session, RELATIONSHIP, uuid, values)
    return base.update(session, _UNCHECKED, uuid, values)


def delete_relationship(session: Session, uuid: UUID | str) -> None:
    base.delete(session, RELATIONSHIP, uuid)


def request_relationship_kinds(session: Session) -> list[str]:
    """Every relationship kind in use, sorted."""
    return list(
        session.scalars(
            select(Relationship.kind).distinct().order_by(Relationship.kind)
        )
    )


#
# Relationship kinds
#


def _to_kind(row: RelationshipKind) -> Kind:
    return Kind(
        row.name,
        frozenset(row.from_types.split(",")),
        frozenset(row.to_types.split(",")),
        undirected=row.undirected,
        builtin=False,
        description=row.description,
    )


def kind_rules(session: Session) -> dict[str, Kind]:
    """Every kind, built-in and custom, by name."""
    rules = dict(KINDS)
    for row in session.scalars(select(RelationshipKind)):
        rules.setdefault(row.name, _to_kind(row))
    return rules


def request_kind_rule(session: Session, name: str | None) -> Kind | None:
    """The built-in or custom kind with this name, or None."""
    if not name:
        return None
    name = clean_kind(name)
    if name in KINDS:
        return KINDS[name]
    row = session.scalar(select(RelationshipKind).where(RelationshipKind.name == name))
    return _to_kind(row) if row else None


def _kind_dict(rule: Kind, count: int, classes: list[str]) -> dict:
    return {
        "name": rule.name,
        "from_types": sorted(rule.from_types),
        "to_types": sorted(rule.to_types),
        "undirected": rule.undirected,
        "builtin": rule.builtin,
        "description": rule.description,
        "count": count,
        "classes": classes,
    }


def _kind_classes(session: Session) -> dict[str, list[str]]:
    """The classes each kind is in, by kind."""
    found: dict[str, list[str]] = {}
    rows = session.execute(
        select(RelationshipClassKind.kind, RelationshipClass.name)
        .join(RelationshipClass)
        .order_by(RelationshipClass.name)
    )
    for kind, name in rows:
        found.setdefault(kind, []).append(name)
    return found


def _counts(session: Session) -> dict[str, int]:
    return dict(
        session.execute(
            select(Relationship.kind, func.count()).group_by(Relationship.kind)
        ).all()
    )


def request_relationship_kind(session: Session, name: str) -> dict:
    """One kind (built-in or custom) as a dict: ``name``, ``from_types``,
    ``to_types``, ``undirected``, ``builtin``, ``description``, ``count``
    (relationships of that kind) and ``classes`` (relationship classes it's
    in)."""
    rule = request_kind_rule(session, name)
    if rule is None:
        raise base.NotFoundError(f"relationship kind {name!r} not found")
    return _kind_dict(
        rule,
        _counts(session).get(rule.name, 0),
        _kind_classes(session).get(rule.name, []),
    )


def request_relationship_kind_list(session: Session) -> list[dict]:
    """Every kind, built-in and custom, sorted by name (see
    ``request_relationship_kind``)."""
    counts = _counts(session)
    classes = _kind_classes(session)
    return [
        _kind_dict(rule, counts.get(name, 0), classes.get(name, []))
        for name, rule in sorted(kind_rules(session).items())
    ]


def _kind_values(
    from_types, to_types, undirected: bool
) -> tuple[frozenset[str], frozenset[str]]:
    try:
        from_set = check_types(from_types or [])
        to_set = check_types(to_types or []) if to_types else from_set
    except ValueError as e:
        raise base.InvalidValueError(str(e)) from None
    if undirected and from_set != to_set:
        raise base.InvalidValueError(
            "an undirected kind links the same types at both ends"
        )
    return from_set, to_set


def _custom_row(session: Session, name: str) -> RelationshipKind:
    name = clean_kind(name)
    if name in KINDS:
        raise base.InvalidValueError(f"{name} is a built-in kind and can't change")
    row = session.scalar(select(RelationshipKind).where(RelationshipKind.name == name))
    if row is None:
        raise base.NotFoundError(f"relationship kind {name!r} not found")
    return row


def _misfits(session: Session, rule: Kind) -> int:
    """How many relationships of this kind its types wouldn't allow."""
    From, To = aliased(Element), aliased(Element)
    rows = session.execute(
        select(From.type, To.type)
        .select_from(Relationship)
        .join(From, Relationship.from_id == From.id)
        .join(To, Relationship.to_id == To.id)
        .where(Relationship.kind == rule.name)
    ).all()
    return sum(not rule.allows(a, b) for a, b in rows)


def create_relationship_kind(
    session: Session,
    name: str,
    from_types: list[str],
    to_types: list[str] | None = None,
    undirected: bool = False,
    description: str | None = None,
) -> dict:
    """Add a custom kind, e.g. ``create_relationship_kind(s, "mentors",
    ["person"], ["person"])``. ``to_types`` defaults to ``from_types``; an
    undirected kind must have the same types at both ends. The name is
    cleaned like a relationship's kind and can't be a built-in one."""
    name = clean_kind(name or "")
    if not name:
        raise base.MissingFieldError("a relationship kind needs a name")
    if len(name) > 64:
        raise base.InvalidValueError("a kind name is at most 64 characters")
    if request_kind_rule(session, name) is not None:
        raise base.DuplicateError(f"relationship kind {name!r} already exists")
    from_set, to_set = _kind_values(from_types, to_types, undirected)
    row = RelationshipKind(
        name=name,
        from_types=",".join(sorted(from_set)),
        to_types=",".join(sorted(to_set)),
        undirected=undirected,
        description=description or None,
    )
    session.add(row)
    # Relationships might already use the name (from before it was a kind).
    misfits = _misfits(session, _to_kind(row))
    if misfits:
        session.rollback()
        raise base.InvalidValueError(
            f"{misfits} existing {name} relationship(s) link other types"
        )
    base.commit(session)
    return request_relationship_kind(session, name)


def update_relationship_kind(session: Session, name: str, **values) -> dict:
    """Change a custom kind's ``from_types``, ``to_types``, ``undirected``
    or ``description``. Existing relationships of the kind must still fit."""
    row = _custom_row(session, name)
    current = _to_kind(row)
    undirected = values.get("undirected", row.undirected)
    if undirected is None:
        undirected = False
    from_types = values.get("from_types") or sorted(current.from_types)
    # Undirected: both ends take the same types.
    to_types = values.get("to_types") or (
        from_types if undirected else sorted(current.to_types)
    )
    from_set, to_set = _kind_values(from_types, to_types, undirected)
    row.from_types = ",".join(sorted(from_set))
    row.to_types = ",".join(sorted(to_set))
    row.undirected = undirected
    if "description" in values:
        row.description = values["description"] or None
    misfits = _misfits(session, _to_kind(row))
    if misfits:
        session.rollback()
        raise base.InvalidValueError(
            f"{misfits} existing {row.name} relationship(s) wouldn't fit; "
            "change or delete them first"
        )
    base.commit(session)
    return request_relationship_kind(session, row.name)


def delete_relationship_kind(session: Session, name: str) -> None:
    """Delete a custom kind that no relationship uses. It leaves every
    relationship class it was in."""
    row = _custom_row(session, name)
    count = _counts(session).get(row.name, 0)
    if count:
        raise base.InvalidValueError(
            f"{count} relationship(s) use {row.name}; change or delete them first"
        )
    for member in session.scalars(
        select(RelationshipClassKind).where(RelationshipClassKind.kind == row.name)
    ):
        member.rel_class.members.remove(member)
    session.delete(row)
    base.commit(session)


#
# Relationship classes
#


def _class_row(session: Session, name: str) -> RelationshipClass:
    row = session.scalar(
        select(RelationshipClass).where(RelationshipClass.name == clean_kind(name))
    )
    if row is None:
        raise base.NotFoundError(f"relationship class {name!r} not found")
    return row


def _class_dict(row: RelationshipClass, counts: dict[str, int]) -> dict:
    kinds = row.kinds
    return {
        "name": row.name,
        "kinds": kinds,
        "builtin": row.builtin,
        "description": row.description,
        "count": sum(counts.get(k, 0) for k in kinds),
    }


def _check_kinds(session: Session, kinds) -> list[str]:
    """Clean a class's kinds: each must be a built-in or custom kind."""
    cleaned = sorted({clean_kind(k) for k in kinds or [] if k and k.strip()})
    if not cleaned:
        raise base.InvalidValueError("choose at least one kind for the class")
    rules = kind_rules(session)
    unknown = [k for k in cleaned if k not in rules]
    if unknown:
        raise base.InvalidValueError(
            f"unknown relationship kind(s): {', '.join(unknown)}"
        )
    return cleaned


def class_kinds(session: Session, name: str) -> frozenset[str]:
    """The kinds in the relationship class with this name."""
    return frozenset(_class_row(session, name).kinds)


def request_relationship_class(session: Session, name: str) -> dict:
    """One relationship class as a dict: ``name``, ``kinds`` (sorted),
    ``builtin``, ``description`` and ``count`` (relationships of any of its
    kinds)."""
    return _class_dict(_class_row(session, name), _counts(session))


def request_relationship_class_list(session: Session) -> list[dict]:
    """Every relationship class, sorted by name (see
    ``request_relationship_class``)."""
    counts = _counts(session)
    rows = session.scalars(select(RelationshipClass).order_by(RelationshipClass.name))
    return [_class_dict(row, counts) for row in rows]


def create_relationship_class(
    session: Session,
    name: str,
    kinds: list[str],
    description: str | None = None,
) -> dict:
    """Add a relationship class, e.g. ``create_relationship_class(s,
    "education", ["studied_at"])``. The name is cleaned like a kind's; every
    kind must exist (built-in or custom). Classes can overlap."""
    name = clean_kind(name or "")
    if not name:
        raise base.MissingFieldError("a relationship class needs a name")
    if len(name) > 64:
        raise base.InvalidValueError("a class name is at most 64 characters")
    exists = session.scalar(
        select(RelationshipClass.id).where(RelationshipClass.name == name)
    )
    if exists is not None:
        raise base.DuplicateError(f"relationship class {name!r} already exists")
    row = RelationshipClass(
        name=name,
        description=description or None,
        members=[RelationshipClassKind(kind=k) for k in _check_kinds(session, kinds)],
    )
    session.add(row)
    base.commit(session)
    return request_relationship_class(session, name)


def update_relationship_class(session: Session, name: str, **values) -> dict:
    """Change a class's ``kinds`` (the whole set) or ``description``.
    Built-in classes can change too."""
    row = _class_row(session, name)
    if values.get("kinds") is not None:
        wanted = set(_check_kinds(session, values["kinds"]))
        row.members = [m for m in row.members if m.kind in wanted]
        have = {m.kind for m in row.members}
        row.members.extend(RelationshipClassKind(kind=k) for k in sorted(wanted - have))
    if "description" in values:
        row.description = values["description"] or None
    base.commit(session)
    return request_relationship_class(session, row.name)


def delete_relationship_class(session: Session, name: str) -> None:
    """Delete a class (not its kinds or relationships). Built-in classes
    can't be deleted."""
    row = _class_row(session, name)
    if row.builtin:
        raise base.InvalidValueError(
            f"{row.name} is a built-in class and can't be deleted"
        )
    session.delete(row)
    base.commit(session)
