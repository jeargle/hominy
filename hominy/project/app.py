"""Web routes for Project."""

from uuid import UUID

from fastapi import APIRouter, status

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


#
# Saved graph views (#55)
#


@router.get(
    "/projects/{uuid}/views",
    response_model=list[schemas.GraphViewSummary],
    tags=["projects"],
)
def list_graph_views(uuid: UUID, session: SessionDep):
    """The project's saved graph views, by name (without nodes and edges)."""
    return api.request_graph_views(session, uuid)


@router.post(
    "/projects/{uuid}/views",
    response_model=schemas.GraphViewRead,
    status_code=status.HTTP_201_CREATED,
    tags=["projects"],
)
def create_graph_view(uuid: UUID, body: schemas.GraphViewIn, session: SessionDep):
    """Save a graph view. ``name`` is required and unique in the project."""
    return api.create_graph_view(session, uuid, **body.model_dump(exclude_unset=True))


@router.get(
    "/projects/{uuid}/views/{view_uuid}",
    response_model=schemas.GraphViewRead,
    tags=["projects"],
)
def get_graph_view(uuid: UUID, view_uuid: UUID, session: SessionDep):
    return api.request_graph_view(session, uuid, view_uuid)


@router.patch(
    "/projects/{uuid}/views/{view_uuid}",
    response_model=schemas.GraphViewRead,
    tags=["projects"],
)
def update_graph_view(
    uuid: UUID, view_uuid: UUID, body: schemas.GraphViewIn, session: SessionDep
):
    """Rename a view, or save its graph again; only the fields given change."""
    values = body.model_dump(exclude_unset=True)
    return api.update_graph_view(session, uuid, view_uuid, **values)


@router.delete(
    "/projects/{uuid}/views/{view_uuid}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["projects"],
)
def delete_graph_view(uuid: UUID, view_uuid: UUID, session: SessionDep):
    api.delete_graph_view(session, uuid, view_uuid)
