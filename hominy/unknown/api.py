"""CRUD functions for Unknown, and turning an Unknown into a known type.

An Unknown (#88) is a placeholder: something known to exist but not yet
identified, such as the owner of an account found by a username search.
Once enough is known it's either converted to its real type in place
(``convert_unknown``), keeping its ID, UUID, projects, notes, sources and
relationships, or merged into an element that turns out to be the same thing
(``hominy.main.merge.merge_elements``, which converts it first).
"""

from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element
from hominy.unknown import schemas
from hominy.unknown.models import ENTITY_TYPES, Unknown

#
# Unknown
#

UNKNOWN = base.Resource(Unknown, schemas.UnknownIn, schemas.UnknownRead)


def create_unknown(session: Session, **values) -> dict:
    """Create an Unknown; keyword arguments are the fields of ``UnknownIn``
    (name, url and description are all optional)."""
    return base.create(session, UNKNOWN, values)


def request_unknown(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, UNKNOWN, uuid)


def request_unknowns(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Unknown records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, UNKNOWN, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_unknown(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of an Unknown."""
    return base.update(session, UNKNOWN, uuid, values)


def delete_unknown(session: Session, uuid: UUID | str) -> None:
    """Delete an Unknown. Accounts it stood in for lose that owner or
    platform; its relationships, notes and sources go too."""
    base.delete(session, UNKNOWN, uuid)


#
# Converting to a known type
#


def resource_for(type_: str) -> base.Resource:
    """The ``Resource`` of an entity type."""
    from hominy.event.api import EVENT
    from hominy.organization.api import ORGANIZATION
    from hominy.person.api import PERSON
    from hominy.place.api import PLACE
    from hominy.webpage.api import PLATFORM, WEBPAGE

    return {
        "person": PERSON,
        "organization": ORGANIZATION,
        "place": PLACE,
        "event": EVENT,
        "webpage": WEBPAGE,
        "platform": PLATFORM,
    }[type_]


def conversion_problems(session: Session, unknown: Unknown, type_: str) -> list[str]:
    """Why ``unknown`` can't become a ``type_`` (empty if it can): its
    relationships' kinds must allow the new type, an account owner must
    become a person or organization, and an account platform a platform."""
    from hominy.relationship.api import kind_rules
    from hominy.relationship.kinds import kind_error
    from hominy.relationship.models import Relationship

    if type_ not in ENTITY_TYPES:
        return [
            f"an unknown can become a {', '.join(ENTITY_TYPES[:-1])} or "
            f"{ENTITY_TYPES[-1]}, not a {type_}"
        ]
    problems = []
    if unknown.owned_accounts and type_ not in ("person", "organization"):
        problems.append(
            f"it owns {len(unknown.owned_accounts)} account(s), so it must "
            "become a person or an organization"
        )
    if unknown.hosted_accounts and type_ != "platform":
        problems.append(
            f"{len(unknown.hosted_accounts)} account(s) are on it, so it must "
            "become a platform"
        )
    rules = kind_rules(session)
    rels = session.scalars(
        select(Relationship)
        .where(
            (Relationship.from_id == unknown.id) | (Relationship.to_id == unknown.id)
        )
        .order_by(Relationship.id)
    )
    for rel in rels:
        from_type = type_ if rel.from_id == unknown.id else rel.from_element.type
        to_type = type_ if rel.to_id == unknown.id else rel.to_element.type
        error = kind_error(rules.get(rel.kind), rel.kind, from_type, to_type)
        if error:
            problems.append(error)
    return list(dict.fromkeys(problems))


def stage_convert(
    session: Session, unknown: Unknown, type_: str, values: dict | None = None
) -> Element:
    """``convert_unknown`` for an ORM Unknown, without the commit (see
    ``hominy.main.api.stage``). Returns the converted ORM element; the
    ``unknown`` object is no longer usable."""
    from hominy.webpage.models import Account

    problems = conversion_problems(session, unknown, type_)
    if problems:
        raise base.InvalidValueError(
            f"can't make this unknown a {type_}: " + "; ".join(problems)
        )
    resource = resource_for(type_)
    element_id, uuid = unknown.id, unknown.uuid
    owner_column = {"person": "person_id", "organization": "organization_id"}.get(type_)
    session.flush()
    accounts = Account.__table__
    owned = session.scalars(
        select(accounts.c.id).where(accounts.c.unknown_owner_id == element_id)
    ).all()
    hosted = session.scalars(
        select(accounts.c.id).where(accounts.c.unknown_platform_id == element_id)
    ).all()
    session.expunge(unknown)

    # Swap the subclass row; the element row (ID, UUID, name...) stays.
    session.execute(
        update(accounts)
        .where(accounts.c.unknown_owner_id == element_id)
        .values(unknown_owner_id=None)
    )
    session.execute(
        update(accounts)
        .where(accounts.c.unknown_platform_id == element_id)
        .values(unknown_platform_id=None)
    )
    session.execute(
        delete(Unknown.__table__).where(Unknown.__table__.c.id == element_id)
    )
    session.execute(insert(resource.model.__table__).values(id=element_id))
    session.execute(
        update(Element.__table__)
        .where(Element.__table__.c.id == element_id)
        .values(type=type_)
    )
    if owned:
        session.execute(
            update(accounts)
            .where(accounts.c.id.in_(owned))
            .values({owner_column: element_id})
        )
    if hosted:
        session.execute(
            update(accounts)
            .where(accounts.c.id.in_(hosted))
            .values(platform_id=element_id)
        )
    session.expire_all()

    element = base.get_element(session, resource.model, uuid)
    if values:
        base.stage_update(session, resource, element, values)
    else:
        base._check(session, resource, element)
    return element


def convert_unknown(
    session: Session, uuid: UUID | str, type: str, values: dict | None = None
) -> dict:
    """Turn an Unknown into a ``type`` (person, organization, place, event,
    webpage or platform) in place: same ID and UUID, so its projects, notes,
    sources, relationships and saved graph positions stay. Accounts it owned
    get it as their person or organization owner; accounts on it get it as
    their platform. ``values`` are fields of the new type to set at the same
    time. Returns the element as the new type's ``request_*`` gives it.

    Refused (InvalidValueError) if a relationship's kind doesn't allow the
    new type, or the accounts it stands in for need another type."""
    unknown = base.get_element(session, Unknown, uuid)
    try:
        element = stage_convert(session, unknown, type, values)
    except Exception:
        session.rollback()
        raise
    base.commit(session)
    return resource_for(type).as_dict(element)


#
# Filling account gaps with Unknowns
#


def fill_account_gaps(
    session: Session, project_uuid: UUID | str | None = None, dry_run: bool = False
) -> dict:
    """Give accounts with no owner an Unknown owner, and accounts with no
    platform an Unknown platform (#88), so each shows up as something to
    look into. Accounts with the same username identifier share one Unknown
    owner, as an import does; each platform gap gets its own Unknown. An
    Unknown joins every project of the accounts it stands in for.

    With ``project_uuid``, only accounts in that project. With ``dry_run``,
    nothing changes. Returns ``{"owners": n, "platforms": n, "accounts": n}``:
    the Unknowns made (or that would be) and the accounts they fill in."""
    from hominy.project.models import Project
    from hominy.webpage.models import Account

    stmt = select(Account).order_by(Account.id)
    if project_uuid is not None:
        project = base.get_element(session, Project, project_uuid)
        stmt = stmt.where(Account.projects.contains(project))
    accounts = session.scalars(stmt).all()
    ownerless = [
        a
        for a in accounts
        if a.person is None and a.organization is None and a.unknown_owner is None
    ]
    platformless = [
        a for a in accounts if a.platform is None and a.unknown_platform is None
    ]
    groups: dict[object, list[Account]] = {}
    for account in ownerless:
        key = account.identifier_id or ("account", account.id)
        groups.setdefault(key, []).append(account)
    result = {
        "owners": len(groups),
        "platforms": len(platformless),
        "accounts": len({a.id for a in ownerless + platformless}),
    }
    if dry_run:
        return result

    touched = []
    for group in groups.values():
        username = group[0].identifier.value if group[0].identifier else None
        unknown = Unknown(
            description=(
                f"Whoever uses the username {username!r}"
                if username
                else f"Owner of account {group[0].name or group[0].uuid}"
            ),
            projects=_projects_of(group),
        )
        session.add(unknown)
        for account in group:
            account.unknown_owner = unknown
        touched += [unknown, *group]
    for account in platformless:
        unknown = Unknown(
            description=f"Platform of account {account.name or account.uuid}",
            projects=list(account.projects),
        )
        session.add(unknown)
        account.unknown_platform = unknown
        touched += [unknown, account]
    base.save(session, None, *dict.fromkeys(touched))
    return result


def _projects_of(accounts) -> list:
    return list(dict.fromkeys(p for a in accounts for p in a.projects))
