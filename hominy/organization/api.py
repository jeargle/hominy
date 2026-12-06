"""CRUD functions for Organization."""

from uuid import UUID

from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.organization import schemas
from hominy.organization.models import Organization
from hominy.webpage.models import Webpage

#
# Organization
#

ORGANIZATION = base.Resource(
    Organization,
    schemas.OrganizationIn,
    schemas.OrganizationRead,
    refs={
        "webpage_uuid": ("webpage", Webpage),
        "user_webpage_uuid": ("user_webpage", Webpage),
    },
)


def create_organization(session: Session, **values) -> dict:
    """Create a Organization; keyword arguments are the fields of ``OrganizationIn``."""
    return base.create(session, ORGANIZATION, values)


def request_organization(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, ORGANIZATION, uuid)


def request_organizations(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Organization records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session,
        ORGANIZATION,
        q=q,
        limit=limit,
        offset=offset,
        project_uuid=project_uuid,
    )


def update_organization(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Organization."""
    return base.update(session, ORGANIZATION, uuid, values)


def delete_organization(session: Session, uuid: UUID | str) -> None:
    base.delete(session, ORGANIZATION, uuid)
