"""FastAPI application.

Run locally with ``uv run uvicorn hominy.main.app:app --reload``.
"""

from fastapi import APIRouter, FastAPI
from fastapi.responses import RedirectResponse

from hominy.datafile.api import router as datafile_router
from hominy.main.api import elements_router, notes_router
from hominy.organization.api import router as organization_router
from hominy.person.api import router as person_router
from hominy.place.api import router as place_router
from hominy.webpage.api import router as webpage_router

app = FastAPI(
    title="hominy",
    description="Simple OSINT database for people, online accounts, and organizations.",
    version="0.2.0",
)

api = APIRouter(prefix="/api")
for router in [
    place_router,
    webpage_router,
    organization_router,
    person_router,
    datafile_router,
    elements_router,
    notes_router,
]:
    api.include_router(router)
app.include_router(api)


@app.get("/", include_in_schema=False)
def index():
    # Until the HTML UI exists (phase 3), send visitors to the API docs.
    return RedirectResponse("/docs")
