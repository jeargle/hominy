"""CRUD functions for Webpage, Platform and Account."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hominy.identifier.api import find_or_create_identifier
from hominy.identifier.models import Identifier
from hominy.main import api as base
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.unknown.models import Unknown
from hominy.webpage import schemas
from hominy.webpage.models import Account, Platform, Webpage

#
# Webpage
#

WEBPAGE = base.Resource(
    Webpage,
    schemas.WebpageIn,
    schemas.WebpageRead,
)


def create_webpage(session: Session, **values) -> dict:
    """Create a Webpage; keyword arguments are the fields of ``WebpageIn``."""
    return base.create(session, WEBPAGE, values)


def request_webpage(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, WEBPAGE, uuid)


def request_webpages(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Webpage records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, WEBPAGE, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_webpage(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Webpage."""
    return base.update(session, WEBPAGE, uuid, values)


def delete_webpage(session: Session, uuid: UUID | str) -> None:
    base.delete(session, WEBPAGE, uuid)


#
# Platform
#

PLATFORM = base.Resource(
    Platform,
    schemas.PlatformIn,
    schemas.PlatformRead,
    refs={
        "organization_uuid": ("organization", Organization),
    },
)


def create_platform(session: Session, **values) -> dict:
    """Create a Platform; keyword arguments are the fields of ``PlatformIn``."""
    return base.create(session, PLATFORM, values)


def request_platform(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, PLATFORM, uuid)


def request_platforms(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Platform records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, PLATFORM, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_platform(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Platform."""
    return base.update(session, PLATFORM, uuid, values)


def delete_platform(session: Session, uuid: UUID | str) -> None:
    base.delete(session, PLATFORM, uuid)


def find_or_create_platform(session: Session, name: str, project, **values) -> Platform:
    """Platform with this name (case-insensitive) in ``project`` (an ORM
    Project), created there if missing.

    Returns the ORM object and doesn't commit; used by importers. ``values``
    only fill in fields that are still empty.
    """
    from hominy.project.models import project_element as pe

    members = select(pe.c.element_id).where(pe.c.project_id == project.id)
    platform = session.scalar(
        select(Platform)
        .where(func.lower(Platform.name) == name.lower(), Platform.id.in_(members))
        .order_by(Platform.id)
    )
    if platform is None:
        platform = Platform(name=name, projects=[project])
        session.add(platform)
    for key, value in values.items():
        if value and not getattr(platform, key):
            setattr(platform, key, value)
    return platform


#
# Account
#

ACCOUNT = base.Resource(
    Account,
    schemas.AccountIn,
    schemas.AccountRead,
    refs={
        "platform_uuid": ("platform", Platform),
        "identifier_uuid": ("identifier", Identifier),
        "person_uuid": ("person", Person),
        "organization_uuid": ("organization", Organization),
        "unknown_owner_uuid": ("unknown_owner", Unknown),
        "unknown_platform_uuid": ("unknown_platform", Unknown),
    },
    check=lambda session, account: _check_account(account),
)


def _check_account(account: Account) -> None:
    """An unknown owner stands in for a person or organization owner, and an
    unknown platform for a platform, so neither goes with a known one."""
    if account.unknown_owner is not None and (
        account.person is not None or account.organization is not None
    ):
        raise base.InvalidValueError(
            "an account's owner is either known (a person or organization) "
            "or an unknown, not both"
        )
    if account.platform is not None and account.unknown_platform is not None:
        raise base.InvalidValueError(
            "an account is on one platform: a known one or an unknown one, not both"
        )


def _account_owner(
    session: Session, values: dict, account: Account | None
) -> Person | Organization | Unknown | None:
    """The owner the account will have once ``values`` are applied."""
    keys = (
        ("person_uuid", Person, "person"),
        ("organization_uuid", Organization, "organization"),
        ("unknown_owner_uuid", Unknown, "unknown_owner"),
    )
    for key, model, _attr in keys:
        if values.get(key) is not None:
            return base.get_element(session, model, values[key])
    if account is None:
        return None
    for key, _model, attr in keys:
        if key not in values and getattr(account, attr) is not None:
            return getattr(account, attr)
    return account if account.id else None


def _account_values(
    session: Session, values: dict, account: Account | None = None
) -> dict:
    """Turn the ``username`` shortcut into ``identifier_uuid``: the username
    identifier the account's owner (person or organization) already has in
    the account's project, or a new one. Owners never share one by accident;
    give ``identifier_uuid`` to use a shared one."""
    from hominy.project.models import Project

    values = dict(values)
    username = values.pop("username", None)
    if username:
        if values.get("project_uuids"):
            projects = [
                base.get_element(session, Project, u) for u in values["project_uuids"]
            ]
        else:
            projects = list(account.projects) if account is not None else []
        if not projects:
            raise base.ProjectRuleError("Account needs at least one project")
        owner = _account_owner(session, values, account)
        identifier = find_or_create_identifier(
            session, "username", username, projects, owner=owner
        )
        values["identifier_uuid"] = identifier.uuid
        values.setdefault("name", identifier.value)
    return values


def _fill_url(account: Account) -> None:
    if not account.url and account.platform and account.identifier:
        account.url = account.platform.profile_url_for(account.identifier.value)


def create_account(session: Session, **values) -> dict:
    """Create an Account; keyword arguments are the fields of ``AccountIn``.

    ``username="jd"`` finds or creates the username Identifier. If the
    platform has a ``profile_url`` template, the account's url is filled in.
    """
    account = base.get_element(
        session,
        Account,
        base.create(session, ACCOUNT, _account_values(session, values))["uuid"],
    )
    _fill_url(account)
    session.commit()
    return ACCOUNT.as_dict(account)


def request_account(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, ACCOUNT, uuid)


def request_accounts(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Account records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, ACCOUNT, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_account(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of an Account."""
    account = base.get_element(session, Account, uuid)
    return base.update(
        session, ACCOUNT, uuid, _account_values(session, values, account)
    )


def delete_account(session: Session, uuid: UUID | str) -> None:
    base.delete(session, ACCOUNT, uuid)
