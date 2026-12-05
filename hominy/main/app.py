"""FastAPI application.

Run locally with ``uv run uvicorn hominy.main.app:app --reload``.

Routes are thin wrappers around the CRUD functions in each package's
``api.py``.
"""

from uuid import UUID

from fastapi import APIRouter, FastAPI, status
from fastapi.responses import RedirectResponse

from hominy.datafile.app import router as datafile_router
from hominy.main import api, schemas
from hominy.main.web import SessionDep, add_error_handlers
from hominy.organization.app import router as organization_router
from hominy.person.app import router as person_router
from hominy.place.app import router as place_router
from hominy.webpage.app import router as webpage_router

#
# Any element, and its notes
#

elements_router = APIRouter(prefix="/elements", tags=["elements"])


@elements_router.get("/{uuid}", response_model=schemas.ElementRead)
def get_element(uuid: UUID, session: SessionDep):
    """Get the common fields of any element, whatever its type."""
    return api.request_element(session, uuid)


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


#
# Application
#

app = FastAPI(
    title="hominy",
    description="Simple OSINT database for people, online accounts, and organizations.",
    version="0.2.0",
)
add_error_handlers(app)

api_router = APIRouter(prefix="/api")
for router in [
    place_router,
    webpage_router,
    organization_router,
    person_router,
    datafile_router,
    elements_router,
    notes_router,
]:
    api_router.include_router(router)
app.include_router(api_router)


@app.get("/", include_in_schema=False)
def index():
    # Until the HTML UI exists (phase 3), send visitors to the API docs.
    return RedirectResponse("/docs")
