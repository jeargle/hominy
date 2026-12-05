"""Web routes for Relationship."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from hominy.main.web import SessionDep, crud_router
from hominy.relationship import api, schemas

router = APIRouter()


@router.get(
    "/relationships",
    response_model=list[schemas.RelationshipRead],
    tags=["relationships"],
)
def list_relationships(
    session: SessionDep,
    element: Annotated[
        UUID | None, Query(description="Element UUID at either end")
    ] = None,
    kind: Annotated[str | None, Query(description="Relationship kind")] = None,
    q: Annotated[str | None, Query(description="Substring match on name")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return api.request_relationships(
        session, q=q, element_uuid=element, kind=kind, limit=limit, offset=offset
    )


router.include_router(
    crud_router(
        "relationships",
        schemas.RelationshipIn,
        schemas.RelationshipRead,
        create=api.create_relationship,
        request_one=api.request_relationship,
        request_many=api.request_relationships,
        update=api.update_relationship,
        delete=api.delete_relationship,
        list_route=False,
    )
)
