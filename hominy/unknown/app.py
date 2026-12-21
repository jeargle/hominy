"""Web routes for Unknown."""

from uuid import UUID

from fastapi import APIRouter

from hominy.main.schemas import ElementRead
from hominy.main.web import SessionDep, crud_router
from hominy.unknown import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "unknowns",
        schemas.UnknownIn,
        schemas.UnknownRead,
        create=api.create_unknown,
        request_one=api.request_unknown,
        request_many=api.request_unknowns,
        update=api.update_unknown,
        delete=api.delete_unknown,
    )
)


@router.post("/unknowns/{uuid}/convert", response_model=ElementRead, tags=["unknowns"])
def convert_unknown(uuid: UUID, body: schemas.ConvertIn, session: SessionDep):
    """Turn an Unknown into a known type in place (same UUID). Accounts it
    stood in for get it as their owner or platform. Use
    ``GET /api/<type>/<uuid>`` afterwards for the new type's fields."""
    return api.convert_unknown(session, uuid, body.type, body.values)
