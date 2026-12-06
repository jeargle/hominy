"""CRUD functions for Person."""

from uuid import UUID

from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.person import schemas
from hominy.person.models import Person

#
# Person
#

PERSON = base.Resource(
    Person,
    schemas.PersonIn,
    schemas.PersonRead,
)


def create_person(session: Session, **values) -> dict:
    """Create a Person; keyword arguments are the fields of ``PersonIn``."""
    return base.create(session, PERSON, values)


def request_person(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, PERSON, uuid)


def request_people(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Person records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, PERSON, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_person(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Person."""
    return base.update(session, PERSON, uuid, values)


def delete_person(session: Session, uuid: UUID | str) -> None:
    base.delete(session, PERSON, uuid)
