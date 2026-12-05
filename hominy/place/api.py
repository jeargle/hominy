"""Place endpoints: /api/places."""

from hominy.main.api import Resource, make_router
from hominy.place import schemas
from hominy.place.models import Place

router = make_router(
    Resource(
        Place,
        "places",
        schemas.PlaceIn,
        schemas.PlaceRead,
    )
)
