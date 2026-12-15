"""Web routes for graph update proposals, under ``/api/proposals``.

Mine a file into a proposal, review it, and commit what you accept::

    curl --data-binary @article.txt -H "Content-Type: text/plain" \\
        "http://127.0.0.1:8000/api/proposals/mine?subject=<uuid>&depth=1"
    curl -X POST -H "Content-Type: application/json" \\
        -d '{"status": "accepted", "min_confidence": 0.5}' \\
        http://127.0.0.1:8000/api/proposals/<uuid>/items
    curl -X POST http://127.0.0.1:8000/api/proposals/<uuid>/commit
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from hominy.main.web import SessionDep
from hominy.mining.app import Body_, DocumentParams, read_document
from hominy.mining.nlp import MiningUnavailable
from hominy.proposal import api

router = APIRouter(prefix="/proposals", tags=["proposals"])

Subjects = Annotated[
    list[UUID] | None,
    Query(
        description="Elements to start from (repeatable); a project stands "
        "for all its members"
    ),
]
Depth = Annotated[
    int, Query(ge=0, le=3, description="Also the elements this many links away")
]


def _user(request: Request) -> str | None:
    user = getattr(request.state, "user", None)
    return user["username"] if user else None


@router.get("")
def list_proposals(
    session: SessionDep,
    project: Annotated[UUID | None, Query(description="Project UUID")] = None,
    status: Annotated[
        Literal["open", "closed"] | None, Query(description="open or closed")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict]:
    """Proposals, newest first, without their items."""
    return api.request_proposals(
        session, project_uuid=project, status=status, limit=limit, offset=offset
    )


@router.post("/mine", status_code=status.HTTP_201_CREATED)
def propose_mining(
    request: Request,
    session: SessionDep,
    subject: Subjects,
    p: Annotated[DocumentParams, Depends()],
    text: Body_ = b"",
    mode: Annotated[
        Literal["build-out", "evidence"],
        Query(
            description="build-out: new elements and relationships around the "
            "subjects, and evidence for existing ones; evidence: only evidence "
            "for relationships between them"
        ),
    ] = "build-out",
    depth: Depth = 0,
    title: Annotated[str | None, Query(description="Name of the proposal")] = None,
) -> dict:
    """Mine a file (sent as for ``POST /api/mine``) for the subjects, and
    store what it finds as a proposal to review. Nothing in the graph
    changes until the proposal is committed."""
    if not subject:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give a subject")
    project = p.project[0] if p.project else None
    document = read_document(request, session, text, p, subject)
    try:
        return api.propose_mining(
            session,
            document,
            subject,
            mode=mode,
            depth=depth,
            kinds=p.kind,
            project_uuid=project,
            nicks=p.nick or (),
            region=p.region,
            title=title,
            created_by=_user(request),
        )
    except MiningUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None


@router.post("/fusion", status_code=status.HTTP_201_CREATED)
def propose_fusion(
    request: Request,
    session: SessionDep,
    subject: Subjects = None,
    project: Annotated[UUID | None, Query(description="Project to look in")] = None,
    depth: Depth = 0,
    threshold: Annotated[
        float | None, Query(ge=0, le=1, description="Lowest confidence proposed")
    ] = None,
) -> dict:
    """Propose merging elements that may be the same: pairs with matching
    identifier values on different nodes, or alike names. Every pair in the
    project, or only those with one of the subjects."""
    return api.propose_fusion(
        session,
        subject or [],
        depth=depth,
        project_uuid=project,
        threshold=threshold,
        created_by=_user(request),
    )


@router.get("/{uuid}")
def get_proposal(uuid: UUID, session: SessionDep) -> dict:
    """A proposal with its items and the findings they cite."""
    return api.request_proposal(session, uuid)


class StatusIn(BaseModel):
    status: Literal["pending", "accepted", "rejected"]
    positions: list[int] | None = Field(
        None, description="Items to change (default: all not yet applied)"
    )
    min_confidence: float | None = Field(None, ge=0, le=1)
    max_confidence: float | None = Field(None, ge=0, le=1)
    where_status: Literal["pending", "accepted", "rejected"] | None = Field(
        None, description="Only items now in this status"
    )


class ItemStatusIn(BaseModel):
    status: Literal["pending", "accepted", "rejected"]


@router.post("/{uuid}/items")
def set_items(uuid: UUID, body: StatusIn, session: SessionDep) -> dict:
    """Accept, reject or reset items in bulk. Accepting an item accepts the
    new elements it needs; rejecting a new element rejects what needs it."""
    return api.set_item_status(
        session,
        uuid,
        body.status,
        positions=body.positions,
        min_confidence=body.min_confidence,
        max_confidence=body.max_confidence,
        where_status=body.where_status,
    )


@router.patch("/{uuid}/items/{position}")
def set_item(uuid: UUID, position: int, body: ItemStatusIn, session: SessionDep):
    """Accept, reject or reset one item."""
    return api.set_item_status(session, uuid, body.status, positions=[position])


@router.post("/{uuid}/commit")
def commit_proposal(uuid: UUID, session: SessionDep) -> dict:
    """Apply the accepted items in one transaction (all or none)."""
    return api.commit_proposal(session, uuid)


@router.delete("/{uuid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_proposal(uuid: UUID, session: SessionDep) -> None:
    api.delete_proposal(session, uuid)
