"""Merging two elements that turn out to be the same thing.

``merge_elements(session, keep, drop)`` moves everything attached to
``drop`` onto ``keep`` and deletes ``drop``:

- relationships (either end), with links between the two dropped and
  relationships that become duplicates (same kind and ends) folded into one,
  their notes and sources kept;
- notes, sources, data file links and project membership;
- direct references, such as an account's owner, platform or username, or
  an organization's website;
- fields ``keep`` leaves empty are filled from ``drop``;
- for people and organizations, ``drop``'s names that ``keep`` doesn't have
  become aliases of ``keep``, and identifiers of the same value that only
  ``keep`` now holds are merged too.

Both must be of the same type; projects and relationships can't be merged.
The exception is an Unknown (#88): merged with an element of a known type,
it's first converted to that type (``hominy.unknown.api.stage_convert``),
so an Unknown can be resolved into whatever it turned out to be.
"""

from uuid import UUID

from sqlalchemy import and_, delete, insert, inspect, or_, select, update
from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element, Note, Source

#: Columns never copied from the dropped element.
_KEEP_COLUMNS = {"id", "uuid", "type", "created_at", "updated_at"}


def merge_elements(session: Session, keep_uuid: UUID | str, drop_uuid: UUID | str):
    """Merge ``drop`` into ``keep`` (see the module) and commit. Returns
    ``keep`` as ``request_element`` gives it."""
    keep = base.get_element(session, Element, keep_uuid)
    drop = base.get_element(session, Element, drop_uuid)
    try:
        stage_merge(session, keep, drop)
    except Exception:
        session.rollback()
        raise
    base.commit(session)
    session.expire_all()
    return base.request_element(session, keep.uuid)


def stage_merge(session: Session, keep: Element, drop: Element) -> None:
    """``merge_elements`` for ORM elements, without the commit (see
    ``hominy.main.api.stage``)."""
    from hominy.identifier.api import ALIAS_HOLDERS, request_name_list

    if keep.id == drop.id:
        raise base.InvalidValueError("can't merge an element with itself")
    if keep.type != drop.type and "unknown" in (keep.type, drop.type):
        keep, drop = _resolve_unknown(session, keep, drop)
    if keep.type != drop.type:
        raise base.InvalidValueError(
            f"can't merge a {drop.type} into a {keep.type}: they must be the same type"
        )
    if keep.type in base.NOT_MEMBERS:
        raise base.InvalidValueError(f"a {keep.type} can't be merged")

    session.flush()
    names = []
    if keep.type in ALIAS_HOLDERS:
        names = request_name_list(session, drop.uuid)
    _fill_fields(keep, drop)
    session.flush()
    _repoint(session, keep.id, drop.id)
    _fold_relationships(session, keep.id)
    session.expire_all()

    drop = session.get(Element, drop.id)
    keep = session.get(Element, keep.id)
    session.delete(drop)
    session.flush()
    session.expire_all()
    keep = session.get(Element, keep.id)
    if names:
        _add_names(session, keep, names)
        _merge_identifiers(session, keep)
    base._check(session, None, keep)


def _resolve_unknown(
    session: Session, keep: Element, drop: Element
) -> tuple[Element, Element]:
    """Convert whichever of the two is an Unknown to the other's type, and
    return both, reloaded."""
    from hominy.unknown.api import stage_convert

    keep_uuid, drop_uuid = keep.uuid, drop.uuid
    unknown, known = (keep, drop) if keep.type == "unknown" else (drop, keep)
    stage_convert(session, unknown, known.type)
    return (
        base.get_element(session, Element, keep_uuid),
        base.get_element(session, Element, drop_uuid),
    )


def _fill_fields(keep: Element, drop: Element) -> None:
    """Copy into ``keep`` the column values it leaves empty (None or "")."""
    for attr in inspect(type(keep)).column_attrs:
        if attr.key in _KEEP_COLUMNS:
            continue
        mine, theirs = getattr(keep, attr.key), getattr(drop, attr.key)
        if mine in (None, "") and theirs not in (None, ""):
            setattr(keep, attr.key, theirs)


def _element_tables() -> set[str]:
    """The tables whose ``id`` is an element's: ``element`` and those of its
    subclasses."""
    return {
        table.name
        for mapper in inspect(Element).self_and_descendants
        for table in mapper.tables
    }


def _repoint(session: Session, keep_id: int, drop_id: int) -> None:
    """Every column that refers to ``drop_id`` refers to ``keep_id`` instead.
    In link tables (project and data file membership), rows ``keep`` already
    has are left alone and ``drop``'s are deleted."""
    from hominy.main.registry import Base

    element_tables = _element_tables()
    for table in Base.metadata.sorted_tables:
        for fk in table.foreign_keys:
            column = fk.parent
            if fk.column.table.name not in element_tables or fk.column.name != "id":
                continue
            if not column.primary_key:
                session.execute(
                    update(table).where(column == drop_id).values({column: keep_id})
                )
                continue
            others = [c for c in table.primary_key.columns if c is not column]
            if len(others) != 1:
                continue  # a subclass table's own id
            (other,) = others
            have = set(session.scalars(select(other).where(column == keep_id)))
            move = [
                v
                for v in session.scalars(select(other).where(column == drop_id))
                if v not in have
            ]
            if move:
                session.execute(
                    insert(table), [{column.name: keep_id, other.name: v} for v in move]
                )
            session.execute(delete(table).where(column == drop_id))


def _fold_relationships(session: Session, keep_id: int) -> None:
    """After repointing: delete relationships from ``keep`` to itself (they
    linked the two merged elements), and fold duplicates (same kind and
    ends; either way round for undirected kinds) into the oldest one, moving
    their notes and sources and filling its empty dates."""
    from hominy.relationship.models import Relationship, undirected_kinds

    rel = Relationship.__table__
    loops = session.scalars(
        select(rel.c.id).where(rel.c.from_id == keep_id, rel.c.to_id == keep_id)
    ).all()
    for rel_id in loops:
        session.delete(session.get(Relationship, rel_id))
    session.flush()

    undirected = undirected_kinds(session)
    rows = session.execute(
        select(rel.c.id, rel.c.kind, rel.c.from_id, rel.c.to_id)
        .where(or_(rel.c.from_id == keep_id, rel.c.to_id == keep_id))
        .order_by(rel.c.id)
    ).all()
    first: dict[tuple, int] = {}
    for rel_id, kind, a, b in rows:
        key = (kind, *sorted((a, b))) if kind in undirected else (kind, a, b)
        if key not in first:
            first[key] = rel_id
            continue
        survivor = session.get(Relationship, first[key])
        duplicate = session.get(Relationship, rel_id)
        _fill_fields(survivor, duplicate)
        session.execute(
            update(Note).where(Note.element_id == rel_id).values(element_id=survivor.id)
        )
        session.execute(
            update(Source)
            .where(Source.element_id == rel_id)
            .values(element_id=survivor.id)
        )
        session.flush()
        session.expire(duplicate)
        session.delete(duplicate)
        session.flush()


def _add_names(session: Session, keep: Element, names: list[str]) -> None:
    """``names`` that ``keep`` doesn't already have become its aliases."""
    from hominy.identifier.api import request_name_list, stage_alias

    have = {n.casefold() for n in request_name_list(session, keep.uuid)}
    for name in names:
        if name.casefold() not in have:
            stage_alias(session, keep, name)
            have.add(name.casefold())


def _merge_identifiers(session: Session, keep: Element) -> None:
    """Identifiers ``keep`` uses that have the same kind and value, and that
    nothing else holds, are one identifier: merge them into the oldest."""
    from hominy.identifier.api import owners_of
    from hominy.identifier.models import Identifier
    from hominy.relationship.models import Relationship

    rel = Relationship.__table__
    used = session.scalars(
        select(Identifier)
        .join(rel, and_(rel.c.to_id == Identifier.id, rel.c.from_id == keep.id))
        .where(rel.c.kind == "uses")
        .order_by(Identifier.id)
    ).all()
    first: dict[tuple, Identifier] = {}
    for identifier in dict.fromkeys(used):
        key = (identifier.kind, identifier.value)
        if key not in first:
            first[key] = identifier
            continue
        if set(owners_of(session, identifier)) <= {keep} and not identifier.accounts:
            stage_merge(session, first[key], identifier)
