"""FastAPI application.

Run locally with ``uv run uvicorn hominy.main.app:app --reload``; the web UI
is at http://127.0.0.1:8000/ and the JSON API under ``/api``.

Routes are thin wrappers around the CRUD functions in each package's
``api.py``.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, status
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from hominy.datafile.app import router as datafile_router
from hominy.event import api as event_api
from hominy.event import schemas as event_schemas
from hominy.event.app import router as event_router
from hominy.identifier.app import router as identifier_router
from hominy.importer.app import router as importer_router
from hominy.main import api, schemas
from hominy.main.web import SessionDep, add_error_handlers
from hominy.mining.app import router as mining_router
from hominy.organization.app import router as organization_router
from hominy.person.app import router as person_router
from hominy.place.app import router as place_router
from hominy.project.app import router as project_router
from hominy.proposal.app import router as proposal_router
from hominy.relationship.app import router as relationship_router
from hominy.ui.app import STATIC_DIR, ProjectScope
from hominy.ui.app import router as ui_router
from hominy.ui.proposals import router as ui_proposals_router
from hominy.unknown.app import router as unknown_router
from hominy.user.web import add_auth_handlers, public_router, require_user
from hominy.user.web import router as user_router
from hominy.webpage.app import router as webpage_router

#
# Any element, and its notes
#

elements_router = APIRouter(prefix="/elements", tags=["elements"])


@elements_router.get("", response_model=list[schemas.ElementRead])
def search_elements(
    session: SessionDep,
    q: Annotated[str | None, Query(description="Substring match on name")] = None,
    type: Annotated[str | None, Query(description="Element type")] = None,
    project: Annotated[UUID | None, Query(description="Project UUID")] = None,
    identifier: Annotated[
        str | None, Query(description="Substring match on an identifier value")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Search elements of every type. Filters combine with AND."""
    return api.request_elements(
        session,
        q=q,
        type=type,
        project_uuid=project,
        identifier=identifier,
        limit=limit,
        offset=offset,
    )


@elements_router.get("/{uuid}", response_model=schemas.ElementRead)
def get_element(uuid: UUID, session: SessionDep):
    """Get the common fields of any element, whatever its type."""
    return api.request_element(session, uuid)


@elements_router.get("/{uuid}/graph", response_model=schemas.GraphRead)
def get_graph(
    uuid: UUID,
    session: SessionDep,
    depth: Annotated[int, Query(ge=0, le=4)] = 1,
    max_nodes: Annotated[int, Query(ge=1, le=2000)] = 300,
    project: Annotated[
        UUID | None,
        Query(description="Project to stay inside (default: the element's first)"),
    ] = None,
    types: Annotated[
        str | None,
        Query(description="Node types to show, comma-separated (default: all)"),
    ] = None,
    hide_classes: Annotated[
        str,
        Query(
            description="Relationship classes whose edges to hide, comma-separated "
            "('other': kinds in no class; 'account': account edges)"
        ),
    ] = "",
    hide_kinds: Annotated[
        str, Query(description="Edge kinds to hide, comma-separated")
    ] = "",
    raw: Annotated[
        bool,
        Query(description="Every element a node and every link an edge, unfiltered"),
    ] = False,
):
    """Nodes and edges around an element, ``depth`` steps out, inside one
    project. The graph of a project is all of its members. Nodes are
    entities and accounts are edges (owner to platform); see
    ``hominy.main.graph``."""

    def split(value: str | None) -> list[str] | None:
        return None if value is None else [v for v in value.split(",") if v]

    return api.request_graph(
        session,
        uuid,
        depth=depth,
        max_nodes=max_nodes,
        project_uuid=project,
        types=split(types),
        hidden_classes=split(hide_classes),
        hidden_kinds=split(hide_kinds),
        raw=raw,
    )


@elements_router.get("/{uuid}/metadata", response_model=schemas.MetadataRead)
def get_metadata(
    uuid: UUID,
    session: SessionDep,
    project: Annotated[
        UUID | None,
        Query(description="Count same-value identifiers only in this project"),
    ] = None,
):
    """An element's identifiers, accounts and data files: what the graph
    doesn't draw as nodes."""
    from hominy.main.metadata import request_metadata

    return request_metadata(session, uuid, project)


class MergeIn(BaseModel):
    drop_uuid: UUID = Field(description="The element to merge in and delete")


@elements_router.post("/{uuid}/merge", response_model=schemas.ElementRead)
def merge_element(uuid: UUID, body: MergeIn, session: SessionDep):
    """Merge another element of the same type into this one: its
    relationships, notes, sources, data files, projects and references move
    here, empty fields are filled from it, and it is deleted. Its names
    become aliases of a person or organization."""
    from hominy.main.merge import merge_elements

    return merge_elements(session, uuid, body.drop_uuid)


@elements_router.get(
    "/{uuid}/timeline", response_model=list[event_schemas.TimelineEntry]
)
def get_timeline(uuid: UUID, session: SessionDep):
    """The events an element is linked to, oldest first (undated last)."""
    return event_api.request_timeline(session, uuid)


@elements_router.get("/{uuid}/notes", response_model=list[schemas.NoteRead])
def list_notes(uuid: UUID, session: SessionDep):
    return api.request_notes(session, uuid)


@elements_router.post(
    "/{uuid}/notes",
    response_model=schemas.NoteRead,
    status_code=status.HTTP_201_CREATED,
)
def create_note(uuid: UUID, body: schemas.NoteIn, session: SessionDep):
    return api.create_note(session, uuid, body.text)


@elements_router.get("/{uuid}/sources", response_model=list[schemas.SourceRead])
def list_sources(uuid: UUID, session: SessionDep):
    return api.request_sources(session, uuid)


@elements_router.post(
    "/{uuid}/sources",
    response_model=schemas.SourceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_source(uuid: UUID, body: schemas.SourceIn, session: SessionDep):
    return api.create_source(session, uuid, **body.model_dump(exclude_unset=True))


notes_router = APIRouter(prefix="/notes", tags=["notes"])


@notes_router.get("/{note_id}", response_model=schemas.NoteRead)
def get_note(note_id: int, session: SessionDep):
    return api.request_note(session, note_id)


@notes_router.patch("/{note_id}", response_model=schemas.NoteRead)
def update_note(note_id: int, body: schemas.NoteIn, session: SessionDep):
    return api.update_note(session, note_id, body.text)


@notes_router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: int, session: SessionDep):
    api.delete_note(session, note_id)


sources_router = APIRouter(prefix="/sources", tags=["sources"])


@sources_router.get("/{source_id}", response_model=schemas.SourceRead)
def get_source(source_id: int, session: SessionDep):
    return api.request_source(session, source_id)


@sources_router.patch("/{source_id}", response_model=schemas.SourceRead)
def update_source(source_id: int, body: schemas.SourceIn, session: SessionDep):
    return api.update_source(session, source_id, **body.model_dump(exclude_unset=True))


@sources_router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, session: SessionDep):
    api.delete_source(session, source_id)


#
# Application
#

app = FastAPI(
    title="hominy",
    description="Simple OSINT database for people, online accounts, and organizations.",
    version="0.4.0",
    # Served below, behind the login like everything else.
    docs_url=None,
    openapi_url=None,
    redoc_url=None,
)
add_error_handlers(app)
add_auth_handlers(app)

#: Everything but logging in needs a logged-in user (or HTTP Basic auth).
LOGGED_IN = [Depends(require_user)]

app.include_router(public_router)


@app.get("/openapi.json", include_in_schema=False, dependencies=LOGGED_IN)
def openapi():
    return app.openapi()


@app.get("/docs", include_in_schema=False, dependencies=LOGGED_IN)
def docs():
    return get_swagger_ui_html(openapi_url="/openapi.json", title="hominy API")


api_router = APIRouter(prefix="/api")
for router in [
    place_router,
    event_router,
    unknown_router,
    webpage_router,
    organization_router,
    person_router,
    datafile_router,
    identifier_router,
    relationship_router,
    project_router,
    importer_router,
    mining_router,
    proposal_router,
    elements_router,
    notes_router,
    sources_router,
]:
    api_router.include_router(router)
app.include_router(api_router, dependencies=LOGGED_IN)
app.include_router(user_router, dependencies=LOGGED_IN)


# The web UI. Its routes include catch-alls like /{plural}, so it goes last.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(ui_proposals_router, dependencies=LOGGED_IN)
app.include_router(ui_router, dependencies=LOGGED_IN)
app.add_middleware(ProjectScope)
