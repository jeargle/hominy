"""FastAPI application.

Run locally with ``uv run uvicorn hominy.main:app --reload``.
"""

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from hominy.api import router as api_router

app = FastAPI(
    title="hominy",
    description="Simple OSINT database for people, online accounts, and organizations.",
    version="0.2.0",
)
app.include_router(api_router)


@app.get("/", include_in_schema=False)
def index():
    # Until the HTML UI exists (phase 3), send visitors to the API docs.
    return RedirectResponse("/docs")
