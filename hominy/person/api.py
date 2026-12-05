"""Person endpoints: /api/people."""

from hominy.main.api import Resource, make_router
from hominy.person import schemas
from hominy.person.models import Person
from hominy.place.models import Place

router = make_router(
    Resource(
        Person,
        "people",
        schemas.PersonIn,
        schemas.PersonRead,
        list_refs={"place_uuids": ("places", Place)},
    )
)
