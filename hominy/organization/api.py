"""Organization endpoints: /api/organizations."""

from hominy.main.api import Resource, make_router
from hominy.organization import schemas
from hominy.organization.models import Organization
from hominy.place.models import Place
from hominy.webpage.models import Webpage

router = make_router(
    Resource(
        Organization,
        "organizations",
        schemas.OrganizationIn,
        schemas.OrganizationRead,
        refs={
            "webpage_uuid": ("webpage", Webpage),
            "user_webpage_uuid": ("user_webpage", Webpage),
        },
        list_refs={"place_uuids": ("places", Place)},
    )
)
