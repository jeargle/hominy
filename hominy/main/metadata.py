"""What the graph doesn't draw, shown as metadata of an element (#39, #90).

Identifiers, accounts and data files aren't graph nodes; they're listed on
the details page of the element they belong to and in the graph's side
panel instead (``request_metadata``).
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hominy.main.api import get_element
from hominy.main.models import Element


def _ref(element: Element | None) -> dict | None:
    if element is None:
        return None
    return {"uuid": element.uuid, "type": element.type, "name": element.name}


def _same_value_counts(session: Session, identifiers, project_ids) -> dict[int, int]:
    """How many other identifiers of each one's kind and value there are in
    ``project_ids`` (merge candidates, #65)."""
    from hominy.identifier.models import Identifier
    from hominy.project.models import project_element as pe

    counts = {}
    for identifier in identifiers:
        counts[identifier.id] = session.scalar(
            select(func.count())
            .select_from(Identifier)
            .where(
                Identifier.kind == identifier.kind,
                Identifier.value == identifier.value,
                Identifier.id != identifier.id,
                Identifier.id.in_(
                    select(pe.c.element_id).where(pe.c.project_id.in_(project_ids))
                ),
            )
        )
    return counts


def request_metadata(
    session: Session, uuid: UUID | str, project_uuid: UUID | str | None = None
) -> dict:
    """The identifiers, accounts and data files of an element:

    - ``identifiers``: those it's linked to by a relationship (person "uses"
      email...), each ``{"uuid", "kind", "value", "relationship_uuid",
      "relationship_kind", "same_value"}``, where ``same_value`` counts other
      identifiers with the same kind and value in its projects (only
      ``project_uuid``, if given): candidates for merging;
    - ``accounts``: those it owns (``"via": "owner"``) or is linked to by a
      relationship (``"via"``: the kind, with ``relationship_uuid``), each
      with ``uuid``, ``name``, ``username`` and ``platform`` (``{"uuid",
      "type", "name"}`` of a platform or an unknown one, or None);
    - ``datafiles``: the data files about it, ``{"uuid", "name", "path"}``.
    """
    from hominy.identifier.models import Identifier
    from hominy.project.models import Project
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account

    element = get_element(session, Element, uuid)
    if project_uuid is not None:
        project_ids = [get_element(session, Project, project_uuid).id]
    else:
        project_ids = [p.id for p in element.projects]

    rels = session.scalars(
        select(Relationship)
        .where(
            (Relationship.from_id == element.id) | (Relationship.to_id == element.id)
        )
        .order_by(Relationship.id)
    ).all()
    linked = []  # (relationship, the other end)
    for rel in rels:
        other = rel.to_element if rel.from_id == element.id else rel.from_element
        if other.id != element.id:
            linked.append((rel, other))

    identifiers = [(r, o) for r, o in linked if isinstance(o, Identifier)]
    counts = _same_value_counts(session, [o for _r, o in identifiers], project_ids)

    def account_row(account: Account, via: str, rel=None) -> dict:
        return {
            "uuid": account.uuid,
            "name": account.name,
            "username": account.identifier.value if account.identifier else None,
            "platform": _ref(account.platform or account.unknown_platform),
            "via": via,
            "relationship_uuid": rel.uuid if rel is not None else None,
        }

    owned = session.scalars(
        select(Account)
        .where(
            (Account.person_id == element.id)
            | (Account.organization_id == element.id)
            | (Account.unknown_owner_id == element.id)
        )
        .order_by(Account.id)
    ).all()
    accounts = [account_row(a, "owner") for a in owned]
    accounts += [account_row(o, r.kind, r) for r, o in linked if isinstance(o, Account)]

    return {
        "identifiers": [
            {
                "uuid": o.uuid,
                "kind": o.kind,
                "value": o.value,
                "relationship_uuid": r.uuid,
                "relationship_kind": r.kind,
                "same_value": counts[o.id],
            }
            for r, o in identifiers
        ],
        "accounts": accounts,
        "datafiles": [
            {"uuid": d.uuid, "name": d.name, "path": d.path}
            for d in sorted(element.datafiles, key=lambda d: d.id)
        ],
    }
