"""CRUD functions for DataFile."""

from uuid import UUID

from sqlalchemy.orm import Session

from hominy.datafile import schemas
from hominy.datafile.models import DataFile
from hominy.main import api as base
from hominy.main.models import Element

#
# DataFile
#

DATAFILE = base.Resource(
    DataFile,
    schemas.DataFileIn,
    schemas.DataFileRead,
)


def create_datafile(session: Session, **values) -> dict:
    """Create a DataFile; keyword arguments are the fields of ``DataFileIn``."""
    return base.create(session, DATAFILE, values)


def request_datafile(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, DATAFILE, uuid)


def request_datafiles(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List DataFile records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, DATAFILE, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_datafile(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a DataFile."""
    return base.update(session, DATAFILE, uuid, values)


def delete_datafile(session: Session, uuid: UUID | str) -> None:
    base.delete(session, DATAFILE, uuid)


def link_element(
    session: Session, datafile_uuid: UUID | str, element_uuid: UUID | str
) -> dict:
    """Attach a DataFile to any element (no-op if already linked)."""
    datafile = base.get_element(session, DataFile, datafile_uuid)
    element = base.get_element(session, Element, element_uuid)
    if element not in datafile.elements:
        datafile.elements.append(element)
    base.save(session, None, datafile)
    return DATAFILE.as_dict(datafile)


def unlink_element(
    session: Session, datafile_uuid: UUID | str, element_uuid: UUID | str
) -> dict:
    """Detach a DataFile from an element (no-op if not linked)."""
    datafile = base.get_element(session, DataFile, datafile_uuid)
    element = base.get_element(session, Element, element_uuid)
    if element in datafile.elements:
        datafile.elements.remove(element)
    session.commit()
    return DATAFILE.as_dict(datafile)
