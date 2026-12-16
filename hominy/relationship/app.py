"""Web routes for Relationship."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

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
    rel_class: Annotated[
        str | None,
        Query(alias="class", description="Relationship class (any of its kinds)"),
    ] = None,
    q: Annotated[str | None, Query(description="Substring match on name")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return api.request_relationships(
        session,
        q=q,
        element_uuid=element,
        kind=kind,
        rel_class=rel_class,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/relationships/kinds",
    response_model=list[schemas.RelationshipKindRead],
    tags=["relationships"],
)
def list_relationship_kinds(session: SessionDep):
    """Every relationship kind, built-in and custom, with the element types
    each one can link."""
    return api.request_relationship_kind_list(session)


@router.post(
    "/relationships/kinds",
    response_model=schemas.RelationshipKindRead,
    status_code=status.HTTP_201_CREATED,
    tags=["relationships"],
)
def create_relationship_kind(session: SessionDep, body: schemas.RelationshipKindIn):
    """Add a custom kind: ``name``, ``from_types``, ``to_types`` (default:
    the same), ``undirected``, ``description``."""
    return api.create_relationship_kind(
        session,
        name=body.name or "",
        from_types=body.from_types or [],
        to_types=body.to_types,
        undirected=bool(body.undirected),
        description=body.description,
    )


@router.get(
    "/relationships/kinds/{name}",
    response_model=schemas.RelationshipKindRead,
    tags=["relationships"],
)
def get_relationship_kind(session: SessionDep, name: str):
    return api.request_relationship_kind(session, name)


@router.patch(
    "/relationships/kinds/{name}",
    response_model=schemas.RelationshipKindRead,
    tags=["relationships"],
)
def update_relationship_kind(
    session: SessionDep, name: str, body: schemas.RelationshipKindIn
):
    """Change a custom kind. Its relationships must still fit."""
    values = body.model_dump(exclude_unset=True, exclude={"name"})
    return api.update_relationship_kind(session, name, **values)


@router.delete(
    "/relationships/kinds/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["relationships"],
)
def delete_relationship_kind(session: SessionDep, name: str):
    """Delete a custom kind no relationship uses."""
    api.delete_relationship_kind(session, name)


@router.get(
    "/relationships/classes",
    response_model=list[schemas.RelationshipClassRead],
    tags=["relationships"],
)
def list_relationship_classes(session: SessionDep):
    """Every relationship class: a named set of kinds, like family or
    employment."""
    return api.request_relationship_class_list(session)


@router.post(
    "/relationships/classes",
    response_model=schemas.RelationshipClassRead,
    status_code=status.HTTP_201_CREATED,
    tags=["relationships"],
)
def create_relationship_class(session: SessionDep, body: schemas.RelationshipClassIn):
    """Add a class: ``name``, ``kinds`` (built-in or custom), ``description``."""
    return api.create_relationship_class(
        session,
        name=body.name or "",
        kinds=body.kinds or [],
        description=body.description,
    )


@router.get(
    "/relationships/classes/{name}",
    response_model=schemas.RelationshipClassRead,
    tags=["relationships"],
)
def get_relationship_class(session: SessionDep, name: str):
    return api.request_relationship_class(session, name)


@router.patch(
    "/relationships/classes/{name}",
    response_model=schemas.RelationshipClassRead,
    tags=["relationships"],
)
def update_relationship_class(
    session: SessionDep, name: str, body: schemas.RelationshipClassIn
):
    """Change a class's kinds (the whole set) or description."""
    values = body.model_dump(exclude_unset=True, exclude={"name"})
    return api.update_relationship_class(session, name, **values)


@router.delete(
    "/relationships/classes/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["relationships"],
)
def delete_relationship_class(session: SessionDep, name: str):
    """Delete a class that isn't built in. Its kinds stay."""
    api.delete_relationship_class(session, name)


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
