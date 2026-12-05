"""Web routes for DataFile."""

from uuid import UUID

from fastapi import APIRouter

from hominy.datafile import api, schemas
from hominy.main.web import SessionDep, crud_router

router = APIRouter()
router.include_router(
    crud_router(
        "datafiles",
        schemas.DataFileIn,
        schemas.DataFileRead,
        create=api.create_datafile,
        request_one=api.request_datafile,
        request_many=api.request_datafiles,
        update=api.update_datafile,
        delete=api.delete_datafile,
    )
)


@router.put(
    "/datafiles/{uuid}/elements/{element_uuid}",
    response_model=schemas.DataFileRead,
    tags=["datafiles"],
)
def link_element(uuid: UUID, element_uuid: UUID, session: SessionDep):
    return api.link_element(session, uuid, element_uuid)


@router.delete(
    "/datafiles/{uuid}/elements/{element_uuid}",
    response_model=schemas.DataFileRead,
    tags=["datafiles"],
)
def unlink_element(uuid: UUID, element_uuid: UUID, session: SessionDep):
    return api.unlink_element(session, uuid, element_uuid)
