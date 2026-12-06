"""CRUD functions for Place."""

from uuid import UUID

from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.place import schemas
from hominy.place.models import Place

#
# Place
#

PLACE = base.Resource(
    Place,
    schemas.PlaceIn,
    schemas.PlaceRead,
)


def create_place(session: Session, **values) -> dict:
    """Create a Place; keyword arguments are the fields of ``PlaceIn``."""
    return base.create(session, PLACE, values)


def request_place(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, PLACE, uuid)


def request_places(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Place records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, PLACE, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_place(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Place."""
    return base.update(session, PLACE, uuid, values)


def delete_place(session: Session, uuid: UUID | str) -> None:
    base.delete(session, PLACE, uuid)
