"""DataFile endpoints: /api/datafiles."""

from uuid import UUID

from hominy.datafile import schemas
from hominy.datafile.models import DataFile
from hominy.main.api import Resource, SessionDep, get_element, make_router
from hominy.main.models import Element

router = make_router(
    Resource(
        DataFile,
        "datafiles",
        schemas.DataFileIn,
        schemas.DataFileRead,
    )
)


# Linking data files to elements.


@router.put("/{uuid}/elements/{element_uuid}", response_model=schemas.DataFileRead)
def link_datafile(uuid: UUID, element_uuid: UUID, session: SessionDep):
    datafile = get_element(session, DataFile, uuid)
    element = get_element(session, Element, element_uuid)
    if element not in datafile.elements:
        datafile.elements.append(element)
    session.commit()
    return datafile


@router.delete("/{uuid}/elements/{element_uuid}", response_model=schemas.DataFileRead)
def unlink_datafile(uuid: UUID, element_uuid: UUID, session: SessionDep):
    datafile = get_element(session, DataFile, uuid)
    element = get_element(session, Element, element_uuid)
    if element in datafile.elements:
        datafile.elements.remove(element)
    session.commit()
    return datafile
