"""Web routes for Place."""

from fastapi import APIRouter

from hominy.main.web import crud_router
from hominy.place import api, schemas

router = APIRouter()
router.include_router(
    crud_router(
        "places",
        schemas.PlaceIn,
        schemas.PlaceRead,
        create=api.create_place,
        request_one=api.request_place,
        request_many=api.request_places,
        update=api.update_place,
        delete=api.delete_place,
    )
)
