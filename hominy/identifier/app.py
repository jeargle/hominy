"""Web routes for Identifier."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from hominy.identifier import api, schemas
from hominy.main.web import SessionDep, crud_router

router = APIRouter()


@router.get(
    "/identifiers", response_model=list[schemas.IdentifierRead], tags=["identifiers"]
)
def list_identifiers(
    session: SessionDep,
    q: Annotated[str | None, Query(description="Substring match on value")] = None,
    kind: Annotated[str | None, Query(description="email, username...")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return api.request_identifiers(session, q=q, kind=kind, limit=limit, offset=offset)


@router.get(
    "/identifiers/{uuid}/same-value",
    response_model=list[schemas.IdentifierRead],
    tags=["identifiers"],
)
def same_value(
    session: SessionDep,
    uuid: UUID,
    project: Annotated[UUID | None, Query(description="Only in this project")] = None,
):
    """Other identifiers with the same kind and value, in a project this one
    is in: candidates for merging."""
    return api.request_same_value(session, uuid, project_uuid=project)


@router.get(
    "/elements/{uuid}/aliases",
    response_model=list[schemas.IdentifierRead],
    tags=["identifiers"],
)
def list_aliases(session: SessionDep, uuid: UUID):
    """The other names (``name`` identifiers) a person or organization uses."""
    return api.request_aliases(session, uuid)


@router.post(
    "/elements/{uuid}/aliases",
    response_model=schemas.IdentifierRead,
    status_code=status.HTTP_201_CREATED,
    tags=["identifiers"],
)
def add_alias(session: SessionDep, uuid: UUID, body: schemas.AliasIn):
    return api.add_alias(session, uuid, body.name)


@router.delete(
    "/elements/{uuid}/aliases/{alias_uuid}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["identifiers"],
)
def remove_alias(session: SessionDep, uuid: UUID, alias_uuid: UUID):
    api.remove_alias(session, uuid, alias_uuid)


@router.get("/elements/{uuid}/names", response_model=list[str], tags=["identifiers"])
def list_names(session: SessionDep, uuid: UUID):
    """Name, full name and aliases of a person or organization."""
    return api.request_name_list(session, uuid)


router.include_router(
    crud_router(
        "identifiers",
        schemas.IdentifierIn,
        schemas.IdentifierRead,
        create=api.create_identifier,
        request_one=api.request_identifier,
        request_many=api.request_identifiers,
        update=api.update_identifier,
        delete=api.delete_identifier,
        list_route=False,
    )
)
