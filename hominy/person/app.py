"""Web routes for Person."""

from fastapi import APIRouter

from hominy.main.web import crud_router
from hominy.person import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "people",
        schemas.PersonIn,
        schemas.PersonRead,
        create=api.create_person,
        request_one=api.request_person,
        request_many=api.request_people,
        update=api.update_person,
        delete=api.delete_person,
    )
)
