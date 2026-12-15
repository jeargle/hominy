"""Web route for text mining: ``POST /api/mine``.

Send the file as the request body: plain text, an IRC log, an HTML page, a
PDF or an EPUB (the format is detected, or give ``format``)::

    curl --data-binary @article.txt -H "Content-Type: text/plain" \\
        "http://127.0.0.1:8000/api/mine?subject=<uuid>&kind=works_for"
    curl --data-binary @report.pdf -H "Content-Type: application/pdf" \\
        "http://127.0.0.1:8000/api/mine?subject=<uuid>&save=true"

Or have the server fetch a page: an empty body with ``url`` and
``fetch=true``.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status

from hominy.main.web import SessionDep
from hominy.mining.adapters import FORMATS
from hominy.mining.nlp import MiningUnavailable

router = APIRouter(tags=["mining"])


class DocumentParams:
    """Query parameters saying how to read the document to mine (shared by
    ``POST /api/mine`` and ``POST /api/proposals/mine``)."""

    def __init__(
        self,
        kind: Annotated[
            list[str] | None, Query(description="Only these relationship kinds")
        ] = None,
        format: Annotated[
            str | None,
            Query(
                description=f"How to read the body: {', '.join(FORMATS)} "
                "(default: detected)"
            ),
        ] = None,
        filename: Annotated[
            str | None,
            Query(
                description="The file's name (helps detect the format, and an "
                "IRC log's channel and date)"
            ),
        ] = None,
        url: Annotated[
            str | None, Query(description="Where the text came from")
        ] = None,
        fetch: Annotated[
            bool, Query(description="Fetch url and mine it instead of the body")
        ] = False,
        retrieved_at: Annotated[
            datetime | None,
            Query(description="When it was retrieved; the base for relative dates"),
        ] = None,
        datafile: Annotated[
            UUID | None, Query(description="The data file it is")
        ] = None,
        save: Annotated[
            bool,
            Query(
                description="Keep the file as a DataFile in the subject's "
                "projects (or project), linked to the subject"
            ),
        ] = False,
        project: Annotated[
            list[UUID] | None, Query(description="Projects for save")
        ] = None,
        nick: Annotated[
            list[str] | None,
            Query(description="IRC nicks that are the subject, besides its usernames"),
        ] = None,
        channel: Annotated[str | None, Query(description="IRC channel")] = None,
        network: Annotated[str | None, Query(description="IRC network")] = None,
        date: Annotated[
            str | None, Query(description="Day of an IRC log whose lines don't say")
        ] = None,
        region: Annotated[
            str, Query(description="Country of phone numbers without +code")
        ] = "US",
    ):
        self.kind = kind
        self.format = format
        self.filename = filename
        self.url = url
        self.fetch = fetch
        self.retrieved_at = retrieved_at
        self.datafile = datafile
        self.save = save
        self.project = project
        self.nick = nick
        self.channel = channel
        self.network = network
        self.date = date
        self.region = region


Body_ = Annotated[
    bytes,
    Body(
        media_type="application/octet-stream",
        description="The file to mine: text (UTF-8), an IRC log, HTML, "
        "PDF or EPUB. Empty with fetch=true.",
    ),
]


def read_document(
    request: Request,
    session,
    data: bytes,
    p: DocumentParams,
    subjects: list[UUID],
):
    """The Document the request sends (or asks to fetch), kept as a
    DataFile linked to ``subjects`` with ``save``. Errors are HTTP errors."""
    from hominy.mining.adapters import fetch_document, load_document

    if p.retrieved_at is not None and p.retrieved_at.tzinfo is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "retrieved_at needs a timezone",
        )
    if p.save and p.datafile is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "save makes the data file; leave out datafile",
        )
    if p.format is not None and p.format not in FORMATS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"format must be one of {', '.join(FORMATS)}",
        )
    options = {
        "channel": p.channel,
        "network": p.network,
        "date": p.date,
        "datafile_uuid": p.datafile,
    }
    filename = p.filename
    try:
        if p.fetch:
            if not p.url:
                raise ValueError("fetch needs url")
            document, fetched = fetch_document(p.url, p.format, **options)
            data, filename = fetched.content, filename or fetched.filename
        else:
            document = load_document(
                data,
                p.format,
                filename=filename,
                content_type=request.headers.get("content-type"),
                url=p.url,
                retrieved_at=p.retrieved_at,
                **options,
            )
    except ImportError as e:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"{e.name} isn't installed: `uv sync --extra mining`",
        ) from None
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    if p.save:
        document.datafile_uuid = save_document(
            session, subjects, p.project, data, filename, document
        )
    return document


@router.post("/mine")
def mine_text(
    request: Request,
    session: SessionDep,
    subject: Annotated[UUID, Query(description="Element to mine for")],
    p: Annotated[DocumentParams, Depends()],
    text: Body_ = b"",
) -> dict:
    """Find what a file says about one element: mentions of its names,
    identifiers, entities, dates and candidate relationships, each with a
    confidence, and the claims they add up to. Nothing is saved, unless
    ``save`` keeps the file as a DataFile."""
    from hominy.mining.extract import mine_element

    document = read_document(request, session, text, p, [subject])
    try:
        return mine_element(
            session, subject, document, p.kind, nicks=p.nick or (), region=p.region
        )
    except MiningUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None


def save_document(session, subjects, projects, data, filename, document) -> str:
    """Keep the mined file as a DataFile in ``projects`` (default: the first
    subject's, or the subject if it's a project), linked to the subjects;
    returns its UUID."""
    from hominy.main.api import get_element
    from hominy.main.models import Element
    from hominy.mining.store import save_datafile

    elements = [get_element(session, Element, s) for s in subjects]
    first = elements[0]
    if not projects:
        projects = (
            [first.uuid]
            if first.type == "project"
            else [p.uuid for p in first.projects]
        )
    datafile = save_datafile(
        session,
        data,
        filename or f"upload.{document.format}",
        project_uuids=projects,
        element_uuids=[e.uuid for e in elements if e.type != "project"],
        url=document.url,
        description=document.title,
    )
    return datafile["uuid"]
