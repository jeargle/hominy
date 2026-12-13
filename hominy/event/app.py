"""Web routes for Event."""

from fastapi import APIRouter

from hominy.event import api, schemas
from hominy.main.web import crud_router

router = APIRouter()
router.include_router(
    crud_router(
        "events",
        schemas.EventIn,
        schemas.EventRead,
        create=api.create_event,
        request_one=api.request_event,
        request_many=api.request_events,
        update=api.update_event,
        delete=api.delete_event,
    )
)
