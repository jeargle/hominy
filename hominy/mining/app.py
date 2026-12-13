"""Web route for text mining: ``POST /api/mine``.

Send the text as the request body::

    curl --data-binary @article.txt -H "Content-Type: text/plain" \\
        "http://127.0.0.1:8000/api/mine?subject=<uuid>&kind=works_for"
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Query, status

from hominy.main.web import SessionDep
from hominy.mining.document import Document
from hominy.mining.nlp import MiningUnavailable

router = APIRouter(tags=["mining"])


@router.post("/mine")
def mine_text(
    text: Annotated[
        bytes, Body(media_type="text/plain", description="The text to mine (UTF-8)")
    ],
    session: SessionDep,
    subject: Annotated[UUID, Query(description="Element to mine for")],
    kind: Annotated[
        list[str] | None, Query(description="Only these relationship kinds")
    ] = None,
    url: Annotated[str | None, Query(description="Where the text came from")] = None,
    retrieved_at: Annotated[
        datetime | None,
        Query(description="When it was retrieved; the base for relative dates"),
    ] = None,
    datafile: Annotated[UUID | None, Query(description="The data file it is")] = None,
    region: Annotated[
        str, Query(description="Country of phone numbers without +code")
    ] = "US",
) -> dict:
    """Find what a text says about one element: mentions of its names,
    identifiers, entities, dates and candidate relationships, each with a
    confidence, and the claims they add up to. Nothing is saved."""
    from hominy.mining.extract import mine_element

    if retrieved_at is not None and retrieved_at.tzinfo is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "retrieved_at needs a timezone",
        )
    document = Document(
        text.decode("utf-8", errors="replace"),
        url=url,
        retrieved_at=retrieved_at,
        datafile_uuid=datafile,
    )
    try:
        return mine_element(session, subject, document, kind, region=region)
    except MiningUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
