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
from hominy.mining import crawl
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


class CrawlIn(BaseModel):
    subjects: list[UUID] = Field(
        min_length=1,
        description="Elements to mine for (a project stands for all its "
        "members); their webpages' and accounts' URLs are seeds",
    )
    seeds: list[str] = Field([], description="URLs to start from")
    sites: list[str] = Field(
        [],
        description="A site list: URLs where {} stands for each of the "
        "subjects' usernames, e.g. https://github.com/{}",
    )
    from_graph: bool = Field(
        True, description="Also start from the subjects' webpages and accounts"
    )
    link_depth: int = Field(
        crawl.MAX_DEPTH,
        ge=0,
        le=crawl.DEPTH_LIMIT,
        description="Links to follow from a seed",
    )
    max_pages: int = Field(crawl.MAX_PAGES, ge=1, le=crawl.PAGE_LIMIT)
    domains: list[str] | None = Field(
        None, description="Hosts to stay on (default: the seeds')"
    )
    delay: float = Field(
        crawl.DELAY, ge=0.5, le=60, description="Seconds between requests to a host"
    )
    refresh: bool = Field(False, description="Fetch pages again even if cached")
    save: bool = Field(
        False, description="Keep the pages that say something as data files"
    )
    mode: Literal["build-out", "evidence"] = "build-out"
    depth: int = Field(0, ge=0, le=3, description="Also mine for elements this far")
    kinds: list[str] | None = None
    project: UUID | None = None
    region: str = "US"
    title: str | None = None


@router.post("/crawl", status_code=status.HTTP_201_CREATED)
def propose_crawl(request: Request, session: SessionDep, body: CrawlIn) -> dict:
    """Crawl the web from the seeds (obeying robots.txt, inside the seeds'
    hosts, a request per host every ``delay`` seconds), mine every page for
    the subjects, and store what they say as one proposal to review."""
    from datetime import timedelta

    try:
        return api.propose_crawl(
            session,
            body.subjects,
            seeds=body.seeds,
            sites=body.sites,
            from_graph=body.from_graph,
            link_depth=body.link_depth,
            max_pages=body.max_pages,
            domains=body.domains,
            delay=body.delay,
            cache=crawl.Cache(max_age=timedelta(0)) if body.refresh else None,
            save=body.save,
            mode=body.mode,
            depth=body.depth,
            kinds=body.kinds,
            project_uuid=body.project,
            region=body.region,
            title=body.title,
            created_by=_user(request),
        )
    except ImportError as e:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"{e.name} isn't installed: `uv sync --extra mining`",
        ) from None
    except MiningUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None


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
