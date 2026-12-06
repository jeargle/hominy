"""Web routes for importing tool reports.

Send the report file as the request body, e.g.::

    curl --data-binary @report_jd_simple.json \
        "http://127.0.0.1:8000/api/import/maigret?project=<uuid>"
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Query

from hominy.importer import api, schemas
from hominy.main.web import SessionDep

router = APIRouter(prefix="/import", tags=["import"])

Report = Annotated[
    bytes,
    Body(media_type="application/octet-stream", description="The report file"),
]
ProjectQ = Annotated[
    UUID | None, Query(description="Project for the results (required)")
]
PersonQ = Annotated[UUID | None, Query(description="Owner of the found accounts")]
RetrievedQ = Annotated[
    datetime | None, Query(description="When the search ran (default: now)")
]
ConfidenceQ = Annotated[float | None, Query(ge=0, le=1)]


@router.post("/maigret", response_model=schemas.ImportResult)
def import_maigret(
    report: Report,
    session: SessionDep,
    project: ProjectQ = None,
    person: PersonQ = None,
    retrieved_at: RetrievedQ = None,
    confidence: ConfidenceQ = None,
):
    """Import a Maigret JSON report (``--json simple`` or ``--json ndjson``)."""
    return api.import_maigret(
        session,
        report,
        project_uuid=project,
        person_uuid=person,
        retrieved_at=retrieved_at,
        confidence=confidence,
    )


@router.post("/sherlock", response_model=schemas.ImportResult)
def import_sherlock(
    report: Report,
    session: SessionDep,
    username: Annotated[
        str | None, Query(description="Needed for Sherlock's .txt output")
    ] = None,
    project: ProjectQ = None,
    person: PersonQ = None,
    retrieved_at: RetrievedQ = None,
    confidence: ConfidenceQ = None,
):
    """Import Sherlock CSV (``--csv``) or text output."""
    return api.import_sherlock(
        session,
        report,
        username=username,
        project_uuid=project,
        person_uuid=person,
        retrieved_at=retrieved_at,
        confidence=confidence,
    )
