"""Web routes for Project."""

from uuid import UUID

from fastapi import APIRouter

from hominy.main.web import SessionDep, crud_router
from hominy.project import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "projects",
        schemas.ProjectIn,
        schemas.ProjectRead,
        create=api.create_project,
        request_one=api.request_project,
        request_many=api.request_projects,
        update=api.update_project,
        delete=api.delete_project,
    )
)


@router.put(
    "/projects/{uuid}/elements/{element_uuid}",
    response_model=schemas.ProjectRead,
    tags=["projects"],
)
def add_element(uuid: UUID, element_uuid: UUID, session: SessionDep):
    return api.add_to_project(session, uuid, element_uuid)


@router.delete(
    "/projects/{uuid}/elements/{element_uuid}",
    response_model=schemas.ProjectRead,
    tags=["projects"],
)
def remove_element(uuid: UUID, element_uuid: UUID, session: SessionDep):
    return api.remove_from_project(session, uuid, element_uuid)
