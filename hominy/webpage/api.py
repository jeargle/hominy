"""CRUD functions for Webpage and Account."""

from uuid import UUID

from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.webpage import schemas
from hominy.webpage.models import Account, Webpage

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
    session: Session, q: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict]:
    """List Webpage records; ``q`` filters by a substring of the name."""
    return base.request_many(session, WEBPAGE, q=q, limit=limit, offset=offset)


def update_webpage(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Webpage."""
    return base.update(session, WEBPAGE, uuid, values)


def delete_webpage(session: Session, uuid: UUID | str) -> None:
    base.delete(session, WEBPAGE, uuid)


#
# Account
#

ACCOUNT = base.Resource(
    Account,
    schemas.AccountIn,
    schemas.AccountRead,
    refs={
        "person_uuid": ("person", Person),
        "organization_uuid": ("organization", Organization),
        "webpage_uuid": ("webpage", Webpage),
    },
)


def create_account(session: Session, **values) -> dict:
    """Create a Account; keyword arguments are the fields of ``AccountIn``."""
    return base.create(session, ACCOUNT, values)


def request_account(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, ACCOUNT, uuid)


def request_accounts(
    session: Session, q: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict]:
    """List Account records; ``q`` filters by a substring of the name."""
    return base.request_many(session, ACCOUNT, q=q, limit=limit, offset=offset)


def update_account(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Account."""
    return base.update(session, ACCOUNT, uuid, values)


def delete_account(session: Session, uuid: UUID | str) -> None:
    base.delete(session, ACCOUNT, uuid)
